"""Curvature analysis: quadratic response-surface augmentation of an existing experiment.

FakeRunner only: no installation, no display, no network.
"""

from __future__ import annotations

import time

import numpy as np
import pytest
from conftest import SD_SESSION, make_sd_lab, wait_done
from fastapi.testclient import TestClient
from sd_fake import ResponsiveFakeRunner
from trialforge import ExperimentDesigner
from trialforge.analysis.design_matrix import quadratic_columns
from trialforge.analysis.engine import AnalysisEngine, calculate_lack_of_fit
from trialforge.models.core import Factor, Run

from f1lab.api.app import create_app
from f1lab.services import sufficiency

K5 = {"extra_parameters": ["brake_balance", "front_ride_height", "rear_ride_height"]}  # 2 mapped + 3 discovered = 5 factors
FF16 = {"method": "random", "n_runs": 16, "run_budget": 48, "seed": 1}


@pytest.fixture
def make_client(tmp_path, db_path, monkeypatch):
    monkeypatch.delenv("SPEED_DREAMS_BIN", raising=False)
    clients = []

    def _make(runner=None):
        lab = make_sd_lab(tmp_path, db_path, runner=runner)
        c = TestClient(create_app(db_path, lab_factory=lambda: lab))
        c.__enter__()
        c.lab = lab
        clients.append(c)
        return c

    yield _make
    for c in clients:
        c.__exit__(None, None, None)


def create_and_run(client, exp_id="rs-1", budget=48, design=None):
    body = {**SD_SESSION, "name": "rs", "experiment_id": exp_id, **K5, "simulator": {"max_retries": 0},
            "design": {**(design or FF16), "run_budget": budget}}
    r = client.post("/api/experiments", json=body)
    assert r.status_code == 201, r.text
    assert client.post(f"/api/experiments/{exp_id}/execute").status_code == 202
    return wait_done(client, exp_id)


def wait_surface(client, exp_id, timeout=180):
    end = time.time() + timeout
    while time.time() < end:
        s = client.get(f"/api/experiments/{exp_id}/response-surface/status").json()
        if s["status"] != "running":
            return s
        time.sleep(0.1)
    raise AssertionError("response-surface job did not finish")


# ------------------------------------------------------------------ sufficiency
def test_quadratic_requirements():
    r = sufficiency.quadratic_requirements(5)
    assert r["model_parameters"] == 21 and r["target_observations"] == 31 and r["minimum_runs"] == 31
    assert sufficiency.quadratic_requirements(3)["model_parameters"] == 10


def qmi(rank=21, npar=21, n=31, rdf=10, pe=5, lof=True, quad=5, inter=10, cond=7.0, expected=21, missing=()):
    return {"n_observations": n, "actual_rank": rank, "rank": rank, "n_parameters": npar, "expected_parameters": expected,
            "residual_df": rdf, "pure_error_df": pe, "lack_of_fit_estimable": lof,
            "quadratic_terms_count": quad, "interaction_terms_count": inter, "missing_terms": list(missing),
            "lack_of_fit": {"reason": None if lof else "zero pure error"}}  # fmt: skip


def test_assess_quadratic_rules():
    assert sufficiency.assess_quadratic(qmi(), {"condition_number": 7.0}, 5)["sufficient"]
    rank_def = sufficiency.assess_quadratic(qmi(rank=20), {"condition_number": 7.0}, 5)
    assert not rank_def["sufficient"] and any("rank-deficient" in m for m in rank_def["missing"])
    no_sq = sufficiency.assess_quadratic(qmi(quad=0), {"condition_number": 7.0}, 5)
    assert not no_sq["sufficient"] and any("squared" in m for m in no_sq["missing"])
    no_int = sufficiency.assess_quadratic(qmi(inter=0), {"condition_number": 7.0}, 5)
    assert not no_int["sufficient"] and any("interaction" in m for m in no_int["missing"])
    ill = sufficiency.assess_quadratic(qmi(), {"condition_number": 80.0}, 5)
    assert not ill["sufficient"] and any("ill-conditioned" in m for m in ill["missing"])
    low_pe = sufficiency.assess_quadratic(qmi(pe=1), {"condition_number": 7.0}, 5)
    assert not low_pe["sufficient"] and any("pure-error" in m for m in low_pe["missing"])
    det = sufficiency.assess_quadratic(qmi(lof=False, pe=0), {"condition_number": 7.0}, 5, require_pure_error=False)
    assert det["sufficient"]  # deterministic simulator: pure error not required
    assert not sufficiency.assess_quadratic(None, None, 5)["sufficient"]


# ------------------------------------------------------------------ design matrix parity
def _spec_with_factors():
    from trialforge.models.core import ExperimentSpec, MeasurementDefinition, Objective

    fs = [Factor(name=f"f{i}", factor_type="continuous", lower=0.0, upper=10.0) for i in range(3)]
    return ExperimentSpec(experiment_id="parity", name="p", factors=fs,
                          objectives=[Objective(metric="lap_time", direction="minimize")],
                          measurement_definitions=[MeasurementDefinition(metric="lap_time", unit="s")],
                          run_budget=100, random_seed=1)


def test_quadratic_columns_parity_with_term_blocks():
    import itertools

    from trialforge.models.core import RunStatus

    spec = _spec_with_factors()
    rng = np.random.default_rng(0)
    pts = [list(t) for t in itertools.product([0.0, 5.0, 10.0], repeat=3)][:12]
    pts += [list(rng.uniform(0, 10, 3)) for _ in range(10)]
    configs = [{"f0": float(p[0]), "f1": float(p[1]), "f2": float(p[2])} for p in pts]
    X, names = quadratic_columns(spec, configs)
    assert names[0] == "Intercept" and names[-3:] == ["f0^2", "f1^2", "f2^2"]
    # same matrix as the analysis engine's term blocks (interactions + quadratic, no blocks)
    eng = AnalysisEngine()
    obs = [(Run(experiment_id="parity", run_id=f"r{i}", order=i, configuration=c, status=RunStatus.COMPLETED), 1.0)
           for i, c in enumerate(configs)]
    terms, colnames, _ = eng._term_blocks(spec, obs, dummy_discrete=False, interactions=True, quadratic=True)
    Xref = np.column_stack([np.ones(len(configs))] + [terms[t] for t in terms])
    assert X.shape == Xref.shape and np.allclose(X, Xref)


# ------------------------------------------------------------------ lack of fit
def test_calculate_lack_of_fit():
    from trialforge.models.core import RunStatus

    cfgs = [{"f0": 0.0, "f1": 0.0, "f2": 0.0}] * 3 + [{"f0": 10.0, "f1": 10.0, "f2": 10.0}] * 3
    runs = [(Run(experiment_id="parity", run_id=f"r{i}", order=i, configuration=c, status=RunStatus.COMPLETED), float(i % 2))
            for i, c in enumerate(cfgs)]
    lof = calculate_lack_of_fit(runs, rss=1.0, rank=2)
    assert lof["df_pure_error"] == 4 and lof["df_lack_of_fit"] == 0 and not lof["estimable"]
    # 3 replicated configurations, rank 2 -> df_LOF = 1; identical values -> zero pure error
    cfgs3 = [{"f0": float(v), "f1": 0.0, "f2": 0.0} for v in (0.0, 5.0, 10.0) for _ in range(2)]
    det_runs = [(Run(experiment_id="parity", run_id=f"d{i}", order=i, configuration=c, status=RunStatus.COMPLETED), 1.0)
                for i, c in enumerate(cfgs3)]
    det = calculate_lack_of_fit(det_runs, rss=1.0, rank=2)
    assert not det["estimable"] and "zero pure error" in det["reason"]


# ------------------------------------------------------------------ designer augmentation
def test_response_surface_augmentation_deterministic(make_client):
    c = make_client()
    d = create_and_run(c, "rs-d", design={"method": "random", "n_runs": 16, "run_budget": 48, "seed": 1})
    res = c.lab._result("rs-d")
    d = ExperimentDesigner()
    a = d.response_surface_augmentation(res.spec, res.runs, 16, seed=3, center_replicates=4)
    b = d.response_surface_augmentation(res.spec, res.runs, 16, seed=3, center_replicates=4)
    assert a == b  # deterministic for a fixed seed
    # centre replicates are exempt from de-duplication; everything else must be unique and new
    design_pts = [p for p in a if not p["centre"]]
    keys = [tuple(sorted(p["configuration"].items())) for p in design_pts]
    assert len(keys) == len(set(keys))
    existing = {tuple(sorted(r.configuration.items())) for r in res.runs}
    assert not set(keys) & existing
    assert sum(p["centre"] for p in a) == 4
    for p in a:
        assert p["augmentation_type"] in ("center_replicate", "axial", "d_optimal")
        assert all(f.accepts(p["configuration"][f.name]) for f in res.spec.factors)
    # combined quadratic matrix: full rank and conditioned
    X, _ = quadratic_columns(res.spec, [r.configuration for r in res.runs] + [p["configuration"] for p in a])
    assert np.linalg.matrix_rank(X) == X.shape[1]
    assert np.linalg.cond(X) <= 30


# ------------------------------------------------------------------ end to end
def test_curvature_analysis_end_to_end(make_client):
    c = make_client()
    d = create_and_run(c)
    assert len(d["runs"]) == 16
    lab = c.lab
    before = (lab.repo.plan_hash("rs-1"), lab.repo.original_runs_hash("rs-1"))
    original_rows = {r["run_id"]: (r["configuration"], r["outcomes"]) for r in d["runs"]}
    pre = c.get("/api/experiments/rs-1/response-surface/status").json()
    assert pre["can_run_extra"] and not pre["sufficient"] and pre["target_model"] == "quadratic"

    r = c.post("/api/experiments/rs-1/response-surface", json={"batch_size": 4, "seed": 5})
    assert r.status_code == 202, r.text
    s = wait_surface(c, "rs-1")
    assert s["status"] == "completed" and s["sufficient"], s
    assert s["rank"] == s["n_parameters"] == 21 and s["residual_df"] >= 10
    assert s["integrity_ok"]

    after = c.get("/api/experiments/rs-1").json()
    assert len(after["runs"]) > 16
    assert (lab.repo.plan_hash("rs-1"), lab.repo.original_runs_hash("rs-1")) == before
    for row in after["runs"]:
        if row["run_id"] in original_rows:
            assert (row["configuration"], row["outcomes"]) == original_rows[row["run_id"]]
        elif row["source"] == "response_surface_augmentation":
            assert row["is_extension"] and row["extension_id"]
    # quadratic analysis now works and is strict
    a = c.post("/api/experiments/rs-1/analysis", json={"model": "quadratic"}).json()
    mi = a["effects"]["model_info"]
    assert mi["analysis_model"] == "quadratic" and mi["actual_rank"] == 21
    assert len(a["effects"]["quadratic"]) == 5 and len(a["effects"]["interactions"]) == 10


def test_quadratic_analysis_fails_loudly_when_under_designed(make_client):
    c = make_client()
    create_and_run(c, "rs-2", design={"method": "random", "n_runs": 16, "run_budget": 48, "seed": 1})
    bad = c.post("/api/experiments/rs-2/analysis", json={"model": "quadratic"})
    assert bad.status_code in (400, 409, 422, 500)
    # auto analysis is unchanged
    ok = c.post("/api/experiments/rs-2/analysis", json={}).json()
    assert ok["effects"]["model_info"]["analysis_model"] == "auto"


def test_response_surface_routes_and_frontend(make_client):
    c = make_client()
    create_and_run(c, "rs-r")
    assert c.get("/api/experiments/rs-r/response-surface/status").status_code == 200
    assert c.post("/api/experiments/rs-r/response-surface/cancel").status_code == 200
    assert c.get("/api/experiments/nope/response-surface/status").status_code == 404
    from pathlib import Path
    js = (Path(__file__).resolve().parents[1] / "frontend" / "setup_lab.js").read_text()
    for needle in ("response-surface", "run-curv", "stop-curv", "curvatureCard", "isExtRun", "response_surface_augmentation"):
        assert needle in js
    charts = (Path(__file__).resolve().parents[1] / "frontend" / "charts.js").read_text()
    assert "contour" in charts
