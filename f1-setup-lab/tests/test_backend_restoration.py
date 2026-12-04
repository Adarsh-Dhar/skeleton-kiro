"""Backend restoration checks (requirements 1.1-1.4, 4.1-4.9, 5.1, 5.2, 5.5, 5.6, 6.5).

AST checks, pyproject parsing, retained routes against a stub lab, Lab_Factory isolation, and /api/meta and
/api/health shapes.
"""
from __future__ import annotations

import ast
import json
import re
import time
import tomllib
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from db import create_db_engine, migrate
from f1lab.api.app import create_app

APP_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = APP_DIR.parent
BACKEND = APP_DIR / "backend" / "f1lab"


# ----------------------------------------------------------------------------- AST checks (4.5, 4.6, 4.7)
def class_names(path: Path) -> list[str]:
    return [n.name for n in ast.walk(ast.parse(path.read_text())) if isinstance(n, ast.ClassDef)]


def test_schema_class_names_are_unique_in_api_schemas():
    api = class_names(BACKEND / "api" / "schemas.py")
    assert api
    dupes = sorted({n for n in api if api.count(n) > 1})
    assert not dupes, f"class names defined more than once: {dupes}"
    assert "ExperimentRequest" in api
    assert not {"TelemetryRequest", "SetupLinkRequest"} & set(api) and not [n for n in api if n.startswith("Csv")]


def test_no_fastf1_import_anywhere_in_f1lab():
    offenders = []
    files = sorted(BACKEND.rglob("*.py"))
    assert files
    for p in files:
        for node in ast.walk(ast.parse(p.read_text(), filename=str(p))):
            mods = []
            if isinstance(node, ast.Import):
                mods = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom):
                mods = [node.module or ""]
            if any(m.split(".")[0].lower() == "fastf1" for m in mods):
                offenders.append(f"{p.relative_to(APP_DIR)}:{node.lineno}")
    assert not offenders, offenders


EXPECTED_SYNTHETIC = (
    "SYNTHETIC DATA: the vehicle model is an invented response surface. This is not real Formula 1 telemetry, "
    "and synthetic experiments use no car or timing data."
)


def _literal_assignments(path: Path) -> dict:
    """Module-level NAME = <expression of string literals / dict of names>, evaluated from the AST only."""
    env: dict = {}
    for node in ast.parse(path.read_text()).body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            try:
                env[node.targets[0].id] = eval(compile(ast.Expression(node.value), "<ast>", "eval"), {}, dict(env))  # noqa: S307
            except Exception:  # not a pure literal expression
                pass
    return env


def test_notices_equal_expected_values_from_the_ast():
    env = _literal_assignments(BACKEND / "provenance.py")
    assert env["SYNTHETIC_NOTICE"] == EXPECTED_SYNTHETIC
    assert "SIM_RECORDED_NOTICE" not in env
    env = _literal_assignments(BACKEND / "__init__.py")
    assert env["__version__"] == "3.0.0"


def test_notices_exported_at_runtime_equal_expected_values():
    from f1lab import provenance as f1lab

    assert f1lab.SYNTHETIC_NOTICE == EXPECTED_SYNTHETIC
    assert f1lab.NOTICES["synthetic"] == EXPECTED_SYNTHETIC
    assert set(f1lab.NOTICES) == {"synthetic", "speed_dreams"}


# ----------------------------------------------------------------------------- pyproject (1.1-1.4)
PYPROJECT = tomllib.loads((APP_DIR / "pyproject.toml").read_text())


def _all_dependency_strings() -> list[str]:
    proj = PYPROJECT["project"]
    deps = list(proj.get("dependencies", []))
    for group in proj.get("optional-dependencies", {}).values():
        deps += group
    for group in PYPROJECT.get("dependency-groups", {}).values():
        deps += [d for d in group if isinstance(d, str)]
    deps += PYPROJECT.get("build-system", {}).get("requires", [])
    return deps


def test_pyproject_declares_exactly_one_trialforge_core_dependency_with_the_range():
    deps = [d for d in _all_dependency_strings() if re.match(r"\s*trialforge[-_.]core\b", d, re.I)]
    assert len(deps) == 1, deps
    assert re.sub(r"\s", "", deps[0].split("#")[0]) == "trialforge-core>=0.2.2,<0.3"


def test_pyproject_version_and_description():
    proj = PYPROJECT["project"]
    assert proj["version"] == "3.0.0"
    desc = proj["description"]
    assert 1 <= len(desc) < 200
    assert "Setup Engineering" in desc and "Historical" not in desc


def test_pyproject_does_not_declare_fastf1_anywhere():
    assert not [d for d in _all_dependency_strings() if "fastf1" in d.lower()]
    assert "fastf1" not in json.dumps(PYPROJECT["project"]).lower()


def test_pyproject_ruff_has_no_e702_exemptions_left():
    ruff = PYPROJECT["tool"]["ruff"]
    lint = ruff.get("lint", {})
    for key in ("ignore", "extend-ignore"):
        assert "E702" not in lint.get(key, []) and "E702" not in ruff.get(key, [])
    for table in (lint.get("per-file-ignores", {}), ruff.get("per-file-ignores", {}), lint.get("extend-per-file-ignores", {})):
        assert not {pat for pat, rules in table.items() if "E702" in rules}
# ----------------------------------------------------------------------------- restored routes with a stub lab (5.1, 5.2)
ASYNC_METHODS = {"startup", "shutdown", "cancel", "analyse", "recommendation", "delete",
                 "optimise_suggest", "optimise_apply", "report", "report_html",
                 "run_extra_start", "run_extra_status", "run_extra_cancel",
                 "response_surface_start"}
TEXT_METHODS = {"csv_export", "csv_notice", "report_html"}


class StubLab:
    """Answers every LabService method the restored routes call; records the calls."""

    def __init__(self, db_engine):
        self.repo = SimpleNamespace(db_engine=db_engine)
        self.calls: list[str] = []

    def __getattr__(self, name):
        if name.startswith("_"):
            raise AttributeError(name)
        value = [] if name == "startup" else ("text" if name in TEXT_METHODS else {"ok": True, "stub": name})
        if name in ASYNC_METHODS:
            async def acall(*a, **k):
                self.calls.append(name)
                return value
            return acall

        def call(*a, **k):
            self.calls.append(name)
            return value
        return call


RESTORED_PREFIXES = ("/api/experiments",)
EXP = "/api/experiments/e1"
RUN = f"{EXP}/runs/r1"
REQUESTS = {  # (method, route template) -> (concrete url, json body)
    ("GET", "/api/experiments"): ("/api/experiments", None),
    ("POST", "/api/experiments"): ("/api/experiments", {"name": "stub experiment", "mode": "speed_dreams",
                                                      "car": "c", "track": "t", "ai_driver": "a",
                                                      "session_type": "practice", "laps": 3}),
    ("GET", "/api/experiments/{exp_id}"): (EXP, None),
    ("DELETE", "/api/experiments/{exp_id}"): (EXP, None),
    ("GET", "/api/experiments/{exp_id}/runs"): (f"{EXP}/runs", None),
    ("GET", "/api/experiments/{exp_id}/runs/{run_id}/diagnostics"): (f"{RUN}/diagnostics", None),
    ("POST", "/api/experiments/{exp_id}/execute"): (f"{EXP}/execute", None),
    ("POST", "/api/experiments/{exp_id}/cancel"): (f"{EXP}/cancel", None),
    ("POST", "/api/experiments/{exp_id}/retry"): (f"{EXP}/retry", None),
    ("POST", "/api/experiments/{exp_id}/analysis"): (f"{EXP}/analysis", None),
    ("GET", "/api/experiments/{exp_id}/recommendation"): (f"{EXP}/recommendation", None),
    ("POST", "/api/experiments/{exp_id}/optimise/suggest"): (f"{EXP}/optimise/suggest", None),
    ("POST", "/api/experiments/{exp_id}/optimise/apply"): (f"{EXP}/optimise/apply", None),
    ("POST", "/api/experiments/{exp_id}/run-extra"): (f"{EXP}/run-extra", None),
    ("GET", "/api/experiments/{exp_id}/run-extra/status"): (f"{EXP}/run-extra/status", None),
    ("POST", "/api/experiments/{exp_id}/run-extra/cancel"): (f"{EXP}/run-extra/cancel", None),
    ("POST", "/api/experiments/{exp_id}/response-surface"): (f"{EXP}/response-surface", None),
    ("GET", "/api/experiments/{exp_id}/response-surface/status"): (f"{EXP}/response-surface/status", None),
    ("POST", "/api/experiments/{exp_id}/response-surface/cancel"): (f"{EXP}/response-surface/cancel", None),
    ("GET", "/api/experiments/{exp_id}/optimise/history"): (f"{EXP}/optimise/history", None),
    ("GET", "/api/experiments/{exp_id}/report"): (f"{EXP}/report", None),
    ("GET", "/api/experiments/{exp_id}/report.json"): (f"{EXP}/report.json", None),
    ("GET", "/api/experiments/{exp_id}/report.html"): (f"{EXP}/report.html", None),
    ("GET", "/api/experiments/{exp_id}/export/{kind}.csv"): (f"{EXP}/export/runs.csv", None),
}


def restored_routes(app) -> set[tuple[str, str]]:
    out = set()
    for r in app.routes:
        path = getattr(r, "path", "")
        if path.startswith(RESTORED_PREFIXES):
            out |= {(m, path) for m in r.methods if m not in ("HEAD", "OPTIONS")}
    return out


@pytest.fixture
def stub_app(tmp_path, monkeypatch):
    """create_app on a temp database with a StubLab; the default database is redirected to a path that must stay absent."""
    default_db = tmp_path / "default" / "default.db"
    monkeypatch.setenv("TRIALFORGE_DB", str(default_db))
    db = tmp_path / "work" / "trialforge.db"
    db.parent.mkdir()
    engine = create_db_engine(f"sqlite:///{db}")
    migrate(engine)
    stub = StubLab(engine)

    def boom(*a, **k):
        raise AssertionError("LabService was built although a lab_factory was supplied")

    monkeypatch.setattr("f1lab.api.app.LabService", boom)
    app = create_app(str(db), lab_factory=lambda: stub)
    yield app, stub, default_db
    engine.dispose()


def test_request_table_covers_every_restored_route(stub_app):
    app, _, _ = stub_app
    routes = restored_routes(app)
    assert len(routes) >= 16
    assert routes == set(REQUESTS), f"uncovered: {sorted(routes - set(REQUESTS))}; stale: {sorted(set(REQUESTS) - routes)}"


def test_every_restored_route_returns_2xx_within_2_seconds_and_uses_the_stub_lab(stub_app):
    app, stub, default_db = stub_app
    slow, bad = [], []
    with TestClient(app) as client:
        for (method, template), (url, body) in sorted(REQUESTS.items()):
            t0 = time.perf_counter()
            r = client.request(method, url, json=body)
            dt = time.perf_counter() - t0
            if not 200 <= r.status_code < 300:
                bad.append((method, template, r.status_code, r.text[:120]))
            if dt > 2.0:
                slow.append((method, template, round(dt, 2)))
    assert not bad, bad
    assert not slow, slow
    assert len(stub.calls) >= len(REQUESTS) - 5  # routes served by the stub, not by a real LabService
    assert not default_db.exists(), "the default database was created although a lab_factory was supplied"
    assert not default_db.parent.exists()


# ----------------------------------------------------------------------------- /api/meta and /api/health (5.5, 5.6)
def test_meta_has_the_setup_keys_and_no_removed_ones(client):
    meta = client.get("/api/meta").json()
    # keys with their types
    expected = {"notice": str, "notices": dict, "modes": list, "version": str, "trialforge_version": str,
                "factor_labels": dict, "methods": list, "optimisers": list,
                "session_options": dict, "simulator_status": dict}
    for key, typ in expected.items():
        assert key in meta, key
        assert isinstance(meta[key], typ), (key, type(meta[key]))
    assert set(meta) == set(expected) and [m["id"] for m in meta["modes"]] == ["speed_dreams"]


def test_health_has_sdk_fields_and_keeps_existing_fields_and_types(client):
    h = client.get("/api/health").json()
    existing = {"status": str, "app": str, "version": str}
    for key, typ in existing.items():
        assert key in h, key
        assert isinstance(h[key], typ), (key, type(h[key]))
    assert (h["status"], h["app"], h["version"]) == ("ok", "f1-setup-lab", "3.0.0")
    import trialforge

    for key in ("trialforge", "trialforge_path"):
        assert isinstance(h[key], str) and h[key], key
    assert h["trialforge"] == trialforge.__version__
    assert Path(h["trialforge_path"]).exists()


# ----------------------------------------------------------------------------- the recorded-stint feature is gone
def test_removed_routes_are_not_served_and_the_old_experiment_mode_is_rejected(client):
    for method, url in (("GET", "/api/live/status"), ("POST", "/api/live/connect"), ("GET", "/api/game/verification"),
                        ("POST", "/api/experiments/e1/runs/r1/stint/start"), ("GET", "/api/experiments/e1/runs/r1/evidence"),
                        ("GET", "/api/experiments/e1/telemetry/series-index")):
        assert client.request(method, url).status_code in (404, 405), (method, url)
    r = client.post("/api/experiments", json={"name": "x", "mode": "live"})
    assert r.status_code == 422 and any(i["field"] == "mode" for i in r.json()["detail"])
