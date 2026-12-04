"""Run extra: append-only statistical augmentation until the pairwise-interaction model is estimable.

FakeRunner only: no installation, no display, no network.
"""

from __future__ import annotations

import asyncio
import time

import pytest
from conftest import SD_SESSION, make_sd_lab, wait_done
from fastapi.testclient import TestClient
from sd_fake import ResponsiveFakeRunner
from trialforge import ExperimentDesigner

from f1lab.api.app import create_app
from f1lab.services import sufficiency
from f1lab.services.lab import LabService

K5 = {"extra_parameters": ["brake_balance", "front_ride_height", "rear_ride_height"]}  # 2 mapped + 3 discovered = 5 factors
DESIGN16 = {"method": "random", "n_runs": 16, "replicates": 1, "center_points": 0, "run_budget": 40, "seed": 1}


class FlakyRunner(ResponsiveFakeRunner):
    """Fails the runs whose 1-based start number is in ``fail``."""

    def __init__(self, fail=()):
        super().__init__()
        self.fail = set(fail)

    async def wait(self, handle):
        self.crash = handle.run_token in self.fail
        return await super().wait(handle)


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


def create_and_run(client, exp_id="rx-1", budget=40, design=None):
    body = {**SD_SESSION, "name": "rx", "experiment_id": exp_id, **K5, "simulator": {"max_retries": 0},
            "design": {**(design or DESIGN16), "run_budget": budget}}
    r = client.post("/api/experiments", json=body)
    assert r.status_code == 201, r.text
    assert client.post(f"/api/experiments/{exp_id}/execute").status_code == 202
    return wait_done(client, exp_id)


def wait_extra(client, exp_id, timeout=120):
    end = time.time() + timeout
    while time.time() < end:
        s = client.get(f"/api/experiments/{exp_id}/run-extra/status").json()
        if s["status"] != "running":
            return s
        time.sleep(0.1)
    raise AssertionError("Run extra did not finish")


# ------------------------------------------------------------------ statistics
def test_five_factor_requirements():
    r = sufficiency.pairwise_requirements(5)
    assert (r["model_parameters"], r["minimum_runs"], r["recommended_runs"], r["target_observations"]) == (16, 26, 32, 32)


def mi(n, rank=16, npar=16, inter=True):
    return {"n_observations": n, "rank": rank, "n_parameters": npar, "residual_df": n - rank, "interactions_included": inter}


def test_assess_rules():
    a = sufficiency.assess(mi(16, inter=False), {}, 5)
    assert not a["sufficient"] and a["runs_needed"] == 16
    assert not sufficiency.assess(mi(25), {}, 5)["sufficient"]
    assert sufficiency.assess(mi(32), {"condition_number": 12.0}, 5)["sufficient"]
    rank_def = sufficiency.assess(mi(32, rank=14), {}, 5)
    assert not rank_def["sufficient"] and any("rank-deficient" in m for m in rank_def["missing"])
    assert not sufficiency.assess(mi(32), {"condition_number": 80.0}, 5)["sufficient"]
    assert not sufficiency.assess(None, None, 5)["sufficient"]
    assert sufficiency.assess(mi(26), {}, 5, required_df=10)["sufficient"]


# ------------------------------------------------------------------ generator
def test_random_extension_is_seeded_unique_and_in_range(make_client):
    c = make_client()
    create_and_run(c)
    res = c.lab._result("rx-1")
    d = ExperimentDesigner()
    a = d.random_extension(res.spec, res.runs, 8, seed=7)
    assert a == d.random_extension(res.spec, res.runs, 8, seed=7) != d.random_extension(res.spec, res.runs, 8, seed=8)
    keys = {tuple(sorted(x.items())) for x in a} | {tuple(sorted(r.configuration.items())) for r in res.runs}
    assert len(keys) == 8 + len(res.runs)
    for cfg in a:
        assert all(f.accepts(cfg[f.name]) for f in res.spec.factors)


# ------------------------------------------------------------------ end to end
def test_reaches_sufficiency_and_never_touches_original_data(make_client):
    c = make_client()
    d = create_and_run(c)
    assert len(d["runs"]) == 16 and d["counts"]["completed"] == 16
    lab = c.lab
    before = (lab.repo.plan_hash("rx-1"), lab.repo.original_runs_hash("rx-1"))
    original_rows = {r["run_id"]: (r["configuration"], r["outcomes"]) for r in d["runs"]}
    pre = c.get("/api/experiments/rx-1/run-extra/status").json()
    assert pre["can_run_extra"] and not pre["sufficient"] and pre["target_observations"] == 32

    r = c.post("/api/experiments/rx-1/run-extra", json={"batch_size": 4, "seed": 5})
    assert r.status_code == 202 and r.json()["target_observations"] == 32 and r.json()["runs_to_add"] == 16
    s = wait_extra(c, "rx-1")
    assert s["status"] == "completed" and s["sufficient"] and s["valid_observations"] == 32
    assert s["rank"] == s["n_parameters"] == 16 and s["residual_df"] >= 16 and s["integrity_ok"]

    after = c.get("/api/experiments/rx-1").json()
    assert len(after["runs"]) == 32 and after["extra_runs"] == 16
    assert (lab.repo.plan_hash("rx-1"), lab.repo.original_runs_hash("rx-1")) == before
    for row in after["runs"]:
        if row["run_id"] in original_rows:
            assert (row["configuration"], row["outcomes"]) == original_rows[row["run_id"]]
            assert row["source"] == "original_design"
        else:
            assert row["source"] == "run_extra"
    assert len(lab.repo.list_analyses("rx-1")) >= 1
    a = c.post("/api/experiments/rx-1/analysis", json={}).json()
    assert a["effects"]["model_info"]["interactions_included"] and a["effects"]["model_info"]["residual_df"] >= 16
    assert c.post("/api/experiments/rx-1/run-extra").status_code == 409  # already sufficient


def test_budget_exhausted_stops_and_reports_what_is_missing(make_client):
    c = make_client()
    create_and_run(c, "rx-b", budget=20)
    assert c.post("/api/experiments/rx-b/run-extra", json={"batch_size": 2}).status_code == 202
    s = wait_extra(c, "rx-b")
    assert s["status"] == "budget_exhausted" and not s["sufficient"] and s["missing"] and s["remaining_budget"] == 0
    assert len(c.get("/api/experiments/rx-b").json()["runs"]) == 20  # budget never increased


def test_failed_runs_do_not_count_and_are_replaced(make_client):
    # start #1 is the baseline preflight, #2-5 the pilot configurations, #6-21 the 16 design runs,
    # so the first two Run-extra runs are starts #22 and #23
    c = make_client(FlakyRunner(fail={22, 23}))
    create_and_run(c, "rx-f")
    assert c.post("/api/experiments/rx-f/run-extra", json={"batch_size": 4}).status_code == 202
    s = wait_extra(c, "rx-f")
    assert s["status"] == "completed" and s["valid_observations"] == 32 and s["failed_extra_runs"] == 2
    assert len(c.get("/api/experiments/rx-f").json()["runs"]) == 34


def test_double_start_is_rejected_and_cancel_keeps_completed_runs(make_client):
    c = make_client(FlakyRunner())
    create_and_run(c, "rx-c")
    assert c.post("/api/experiments/rx-c/run-extra", json={"batch_size": 1}).status_code == 202
    assert c.post("/api/experiments/rx-c/run-extra", json={"batch_size": 1}).status_code == 409
    s = c.post("/api/experiments/rx-c/run-extra/cancel").json()
    s = wait_extra(c, "rx-c")
    assert s["status"] == "cancelled"
    runs = c.get("/api/experiments/rx-c").json()["runs"]
    assert sum(r["status"] == "completed" for r in runs) >= 16 and len(runs) < 32
    assert c.post("/api/experiments/rx-c/run-extra").status_code == 202  # resumable later


def test_unknown_experiment_is_404(make_client):
    assert make_client().get("/api/experiments/nope/run-extra/status").status_code == 404


async def test_interrupted_job_resumes_after_restart(tmp_path, db_path, monkeypatch):
    monkeypatch.delenv("SPEED_DREAMS_BIN", raising=False)
    lab = make_sd_lab(tmp_path, db_path)
    await lab.startup()
    from f1lab.api.schemas import ExperimentRequest

    lab.create(ExperimentRequest(**{**SD_SESSION, "name": "rx", "experiment_id": "rx-r", **K5,
                                    "design": {**DESIGN16}, "simulator": {"max_retries": 0}}))
    await lab.execute("rx-r")
    while lab.runner.is_running("rx-r"):
        await asyncio.sleep(0.05)
    a = await lab._extra_assess(lab._result("rx-r"), None)
    lab.repo.create_extension("rx-r", "ext-restart", {
        "target_model": "pairwise", "required_residual_df": a["required_residual_df"], "target_observations": 32, "batch_size": 4,
        "initial_observations": 16, "random_seed": 3, "batches": 0, "run_ids": [], "base": lab._fingerprint("rx-r"),
        "assessment": a, "error": None})  # a job that was running when the process died
    await lab.shutdown()
    lab2 = LabService(db_path, data_dir=str(tmp_path / "lab-data"), speed_dreams_runner=ResponsiveFakeRunner(),
                      speed_dreams_datadir=tmp_path / "sd-data", speed_dreams_executable=str(tmp_path / "sd-bin"))
    await lab2.startup()
    await lab2._extra_tasks["rx-r"]
    job = lab2.repo.list_extensions("rx-r")[-1]
    assert job["status"] == "completed" and len(lab2._result("rx-r").runs) == 32
    await lab2.shutdown()


def test_frontend_wires_the_run_extra_controls():
    from pathlib import Path

    js = (Path(__file__).resolve().parents[1] / "frontend" / "setup_lab.js").read_text()
    for needle in ("run-extra", "stop-extra", "/run-extra/status", "/run-extra/cancel", "extraCard", "srcFilter"):
        assert needle in js


def test_frontend_surfaces_run_extra_status_errors():
    from pathlib import Path

    js = (Path(__file__).resolve().parents[1] / "frontend" / "setup_lab.js").read_text()
    draw = js[js.index("const extraError"):js.index("const watchExtra")]
    assert "catch (e)" in draw and "el.innerHTML = extraError(e)" in draw and "errorsBox(e)" in draw
    assert "extra-retry" in js
    assert ".catch(() => {})" not in js[js.index("drawExtra().then"):]
