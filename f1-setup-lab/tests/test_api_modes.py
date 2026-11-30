"""Task 13.5: API tests and property tests for the Simulation_Source mode.

Speed Dreams is the only production simulation source: ``synthetic`` and every other value is rejected
before any write. Property 15: an unknown Simulation_Source is always rejected before any write.
Property 16: ``mode`` is immutable after creation.

**Validates: Requirements 1.2, 1.3, 1.7, 1.8, 1.9, 1.10**
"""
from __future__ import annotations

import os
import sqlite3

import pytest
from fastapi.testclient import TestClient
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from test_speed_dreams_adapter_contract import AI, CAR, TRACK, make_datadir

from f1lab.adapters.speed_dreams.runner import FakeRunner
from f1lab.api.app import create_app
from f1lab.services.lab import Conflict, LabService, mode_of

SD = {"mode": "speed_dreams", "car": CAR, "track": TRACK, "ai_driver": AI, "session_type": "practice", "laps": 3,
      "name": "sd", "design": {"method": "full_factorial", "replicates": 1, "center_points": 0, "run_budget": 10}}  # fmt: skip


def _exe(path):
    path.write_text('#!/bin/sh\necho "Speed Dreams v2.4.2"\n')
    os.chmod(path, 0o755)
    return str(path)


def _row_counts(db_path) -> dict[str, int]:
    con = sqlite3.connect(db_path)
    try:
        tables = [r[0] for r in con.execute("select name from sqlite_master where type='table' and name not like 'sqlite_%'")]
        return {t: con.execute(f'select count(*) from "{t}"').fetchone()[0] for t in tables}
    finally:
        con.close()


@pytest.fixture
def available(tmp_path, db_path, monkeypatch):
    monkeypatch.delenv("SPEED_DREAMS_BIN", raising=False)
    lab = LabService(db_path, data_dir=str(tmp_path), speed_dreams_runner=FakeRunner(), speed_dreams_datadir=make_datadir(tmp_path),
                     speed_dreams_executable=_exe(tmp_path / "sd"))  # fmt: skip
    with TestClient(create_app(db_path, lab_factory=lambda: lab)) as c:
        c.lab = lab
        yield c


@pytest.fixture
def unavailable(tmp_path, db_path, monkeypatch):
    monkeypatch.delenv("SPEED_DREAMS_BIN", raising=False)
    lab = LabService(db_path, data_dir=str(tmp_path), speed_dreams_executable=str(tmp_path / "missing"))
    with TestClient(create_app(db_path, lab_factory=lambda: lab)) as c:
        c.lab = lab
        yield c


# ------------------------------------------------------------------ examples


def test_create_with_speed_dreams_stores_mode_and_adapter(available):
    sd = available.post("/api/experiments", json={**SD, "experiment_id": "sd-1"})
    assert sd.status_code == 201, sd.text
    assert sd.json()["mode"] == "speed_dreams"
    spec = available.lab._result("sd-1").spec
    assert mode_of(spec) == "speed_dreams"
    assert spec.adapter_name == "f1-sim/sd-1"
    assert available.get("/api/experiments/sd-1").json()["mode"] == "speed_dreams"


def test_synthetic_mode_is_rejected_before_any_write(available, db_path):
    before = _row_counts(db_path)
    for body in ({"name": "syn", "mode": "synthetic", "experiment_id": "syn-1"},
                 {"name": "syn", "mode": "synthetic"},
                 {"name": "plain"}):  # omitted mode defaults to speed_dreams and still needs the session options
        r = available.post("/api/experiments", json=body)
        assert r.status_code == 422, r.text
    assert _row_counts(db_path) == before and available.get("/api/experiments").json() == []


def test_omitted_mode_defaults_to_speed_dreams_and_requires_session_options(available):
    r = available.post("/api/experiments", json={**{k: v for k, v in SD.items() if k != "mode"}, "experiment_id": "sd-default"})
    assert r.status_code == 201, r.text
    assert r.json()["mode"] == "speed_dreams"


def test_provenance_label_is_speed_dreams(available):
    import csv
    import io

    from f1lab.provenance import NOTICES

    assert available.post("/api/experiments", json={**SD, "experiment_id": "sd-lab"}).status_code == 201
    d = available.get("/api/experiments/sd-lab").json()
    assert d["source_label"] == "SIMULATION" and d["notice"] == NOTICES["speed_dreams"]
    assert d["source_counts"] == {"speed_dreams": 0}
    assert {r["source_label"] for r in d["runs"]} == {"SIMULATION"}
    rows = list(csv.DictReader(io.StringIO(available.get("/api/experiments/sd-lab/export/runs.csv").text)))
    assert {r["source"] for r in rows} == {"SIMULATION"}


def test_speed_dreams_spec_metadata_stores_mode(available):
    assert available.post("/api/experiments", json={**SD, "experiment_id": "sd-md"}).status_code == 201
    assert available.lab._result("sd-md").spec.metadata["mode"] == "speed_dreams"


def test_synthetic_spec_metadata_is_never_written(available):
    assert available.post("/api/experiments", json={"name": "s", "mode": "synthetic", "experiment_id": "syn-md"}).status_code == 422
    assert available.get("/api/experiments/syn-md").status_code == 404


@pytest.mark.parametrize("budget", [1, 3, 201, 1000])
def test_run_budget_outside_4_to_200_is_accepted_within_the_sd_limit(available, budget):
    """The synthetic 4..200 bound is gone; the Speed Dreams bound is 1..max_run_budget(laps)."""
    design = {**SD["design"], "method": "random", "n_runs": 3, "run_budget": budget}
    r = available.post("/api/experiments", json={**SD, "experiment_id": f"sd-b{budget}", "design": design})
    assert r.status_code == 201, r.text
    assert r.json()["run_budget"] == budget


def test_run_budget_above_the_sd_max_names_the_range(available):
    body = {**SD, "experiment_id": "sd-over", "design": {**SD["design"], "run_budget": 5000}}
    r = available.post("/api/experiments", json=body)
    assert r.status_code == 422 and "from 1 to 1200" in r.text


def test_default_preselection_is_speed_dreams(available, unavailable):
    modes = {m["id"]: m for m in available.get("/api/meta").json()["modes"]}
    assert list(modes) == ["speed_dreams"] and modes["speed_dreams"]["available"] is True
    assert modes["speed_dreams"]["reason"] is None  # the form preselects speed_dreams
    modes = {m["id"]: m for m in unavailable.get("/api/meta").json()["modes"]}
    reason = modes["speed_dreams"]["reason"]
    assert modes["speed_dreams"]["available"] is False and 1 <= len(reason) <= 200  # form disables it, shows reason


def test_speed_dreams_rejected_while_unavailable_creates_nothing(unavailable, db_path):
    before = _row_counts(db_path)
    r = unavailable.post("/api/experiments", json=SD)
    assert r.status_code == 422 and "executable missing" in r.text
    assert _row_counts(db_path) == before and unavailable.get("/api/experiments").json() == []


@pytest.mark.parametrize("bad", ["imported", "csv", "", "Speed_Dreams", "speed dreams", "synthetic", "synthetic "])
def test_unknown_mode_names_the_only_accepted_value(available, db_path, bad):
    before = _row_counts(db_path)
    r = available.post("/api/experiments", json={**SD, "mode": bad})
    assert r.status_code == 422 and "speed_dreams" in r.text
    assert _row_counts(db_path) == before


def test_mode_change_is_refused_with_conflict(available):
    assert available.post("/api/experiments", json={**SD, "experiment_id": "sd-fixed"}).status_code == 201
    with pytest.raises(Conflict, match="cannot be changed"):
        available.lab.update_mode("sd-fixed", "synthetic")
    # no HTTP route changes an experiment's mode either
    for method in ("put", "patch"):
        r = getattr(available, method)("/api/experiments/sd-fixed", json={"mode": "synthetic"})
        assert r.status_code in (404, 405)
    assert available.get("/api/experiments/sd-fixed").json()["mode"] == "speed_dreams"


# ------------------------------------------------------------------ properties


@settings(max_examples=40, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture])
@given(bad=st.text(max_size=30).filter(lambda s: s != "speed_dreams"),
       with_session_options=st.booleans())  # fmt: skip
def test_property_15_unknown_source_rejected_before_any_write(available, db_path, bad, with_session_options):
    """**Validates: Requirements 1.8**"""
    body = {**SD, "mode": bad} if with_session_options else {"name": "x", "mode": bad}
    before = _row_counts(db_path)
    r = available.post("/api/experiments", json=body)
    assert r.status_code == 422
    assert "speed_dreams" in r.text
    assert _row_counts(db_path) == before
    assert available.get("/api/experiments").json() == []
    assert not any(n.startswith("f1-sim/") for n in getattr(available.lab.registry, "_adapters", {}))


@settings(max_examples=30, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture])
@given(attempt=st.text(max_size=20))
def test_property_16_mode_is_immutable_after_creation(available, db_path, attempt):
    """**Validates: Requirements 1.10**"""
    exp_id = "imm-sd"
    if available.get(f"/api/experiments/{exp_id}").status_code == 404:
        assert available.post("/api/experiments", json={**SD, "experiment_id": exp_id}).status_code == 201
    before = _row_counts(db_path)
    with pytest.raises(Conflict):
        available.lab.update_mode(exp_id, attempt)
    assert mode_of(available.lab._result(exp_id).spec) == "speed_dreams"
    assert available.get(f"/api/experiments/{exp_id}").json()["mode"] == "speed_dreams"
    assert _row_counts(db_path) == before
