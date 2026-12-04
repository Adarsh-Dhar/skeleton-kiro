"""Auto-recovery controller and calibration-to-safe-profile workflow.

Covers the reliability gate items: honest terminal statuses (never 'completed' while
unresolved failures remain), preserved infeasible observations, the separately approved
recovery budget, design-aware replacement selection, persisted recovery jobs that survive
a restart, and the calibration proposal that feeds the safe-range profile approval UI.
FakeRunner only: no installation, no display, no network.
"""
from __future__ import annotations

import asyncio
import json
import time
from pathlib import Path

import pytest
from test_speed_dreams_adapter_contract import AI, CAR, TRACK
from test_speed_dreams_budget_recovery import make_lab, request
from trialforge import RunStatus

from f1lab.adapters.speed_dreams.runner import FakeRunner
from f1lab.api.schemas import DesignSettings, ExperimentRequest
from f1lab.services.auto_recovery import MAX_ATTEMPTS_PER_RUN
from f1lab.services.lab import LabService


NO_LAP = "the session ended with no completed lap: driver did not finish"
TIMEOUT = "the session timed out before finishing"


class SDRequest(ExperimentRequest):
    mode: str = "speed_dreams"  # type: ignore[assignment]
    car: str | None = None
    track: str | None = None
    ai_driver: str | None = None
    session_type: str | None = None
    laps: int | None = None


def sd_request(exp_id: str, **kw) -> SDRequest:
    design = kw.pop("design", DesignSettings(method="full_factorial", replicates=1, center_points=0, run_budget=10))
    fields = {"car": CAR, "track": TRACK, "ai_driver": AI, "session_type": "practice", "laps": 3, **kw}
    return SDRequest(name="sd", experiment_id=exp_id, design=design, **fields)


def random_request(exp_id: str, n_runs: int) -> SDRequest:
    """A random design of exactly ``n_runs`` runs inside a budget of the same size."""
    return sd_request(exp_id, design=DesignSettings(method="random", n_runs=n_runs, run_budget=n_runs, seed=3))


def set_run(lab: LabService, exp_id: str, run_id: str, status: RunStatus, *,
            error: str | None = None, attempts: int = 0) -> None:
    run = next(r for r in lab.repo.list_runs(exp_id) if r.run_id == run_id)
    # walk the legal lifecycle path to the target status (queued -> running -> completed/failed)
    path = {RunStatus.COMPLETED: [RunStatus.RUNNING, RunStatus.COMPLETED],
            RunStatus.FAILED: [RunStatus.FAILED]}.get(status, [status])
    for step in path:
        if run.status != step:
            run.transition(step, reason="test")
    run.error = error
    run.attempts = attempts
    lab.repo.save_run(run)


def finish_all_but(lab: LabService, exp_id: str, failed: dict[str, tuple[str, int]]) -> None:
    """Every run terminal: ``failed`` maps run_id -> (error, attempts); the rest complete."""
    for r in lab.repo.list_runs(exp_id):
        spec = failed.get(r.run_id)
        if spec is None:
            set_run(lab, exp_id, r.run_id, RunStatus.COMPLETED)
        else:
            set_run(lab, exp_id, r.run_id, RunStatus.FAILED, error=spec[0], attempts=spec[1])


async def wait_recovery(lab: LabService, exp_id: str, timeout: float = 60) -> dict:
    end = time.time() + timeout
    while time.time() < end:
        try:
            job = lab.recovery_status(exp_id)
        except Exception:
            job = None
        if job and job["status"] != "running":
            return job
        await asyncio.sleep(0.05)
    raise AssertionError(f"recovery of {exp_id} did not finish in {timeout}s")


# ------------------------------------------------------------------ completion honesty
async def test_infeasible_failures_are_preserved_and_reported_not_completed(tmp_path, db_path):
    lab = make_lab(tmp_path, db_path)
    lab.create(request("rc-infeasible"))
    ids = [r.run_id for r in lab.repo.list_runs("rc-infeasible")]
    n_planned = len(ids)
    finish_all_but(lab, "rc-infeasible", {ids[0]: (NO_LAP, 1), ids[1]: (NO_LAP, 1)})
    # the design leaves fewer leftover slots than failures: one replacement needs the approved budget
    leftover = lab.repo.get_spec("rc-infeasible").run_budget - n_planned
    lab.recovery_start("rc-infeasible", recovery_budget=max(0, 2 - leftover))
    job = await wait_recovery(lab, "rc-infeasible")
    # both infeasible runs were replaced and re-ran to completion, but the original failures
    # remain recorded: the honest status is not 'completed'
    assert job["status"] == "completed_with_infeasible_runs"
    res = lab.detail("rc-infeasible")
    kept = [r for r in res["runs"] if r["run_id"] in ids[:2]]
    assert all(r["status"] == "failed" for r in kept)
    assert all(r["failure_class"] == "no_completed_lap" for r in kept)
    assert res["counts"]["failed"] == 2 and res["runs_total"] == n_planned + 2
    replaces = [r for r in res["runs"] if r["run_id"] not in ids]
    assert len(replaces) == 2 and all(r["source"] == "auto_recovery" for r in replaces)
    await lab.shutdown()


async def test_unresolved_failures_report_partial_never_completed(tmp_path, db_path):
    lab = make_lab(tmp_path, db_path)
    lab.create(request("rc-partial"))
    ids = [r.run_id for r in lab.repo.list_runs("rc-partial")]
    # a retryable failure that already used every attempt is exhausted, not infeasible
    finish_all_but(lab, "rc-partial", {ids[0]: (TIMEOUT, MAX_ATTEMPTS_PER_RUN)})
    lab.recovery_start("rc-partial")
    job = await wait_recovery(lab, "rc-partial")
    assert job["status"] == "partial"
    assert any(a["run_id"] == ids[0] and a["action"] == "exhausted" for a in job["actions"])
    assert job["summary"]["failed"] == 1
    await lab.shutdown()


async def test_pause_on_unexplained_fault(tmp_path, db_path):
    lab = make_lab(tmp_path, db_path)
    lab.create(request("rc-pause"))
    ids = [r.run_id for r in lab.repo.list_runs("rc-pause")]
    finish_all_but(lab, "rc-pause", {ids[0]: ("engine exited with status -6 (SIGABRT)", 1)})
    lab.recovery_start("rc-pause")
    job = await wait_recovery(lab, "rc-pause")
    assert job["status"] == "paused" and job["error"] and "paused at run" in job["error"]
    # the failed run is still there and was never silently replaced
    assert lab.detail("rc-pause")["counts"]["failed"] == 1
    await lab.shutdown()


async def test_recovery_rejects_double_start_and_missing_failures(tmp_path, db_path):
    lab = make_lab(tmp_path, db_path)
    lab.create(request("rc-guard"))
    with pytest.raises(Exception, match="no failed runs"):
        lab.recovery_start("rc-guard")
    ids = [r.run_id for r in lab.repo.list_runs("rc-guard")]
    finish_all_but(lab, "rc-guard", {ids[0]: (TIMEOUT, 1)})
    lab.recovery_start("rc-guard")
    # while the controller is live a second start is a conflict
    try:
        lab.recovery_start("rc-guard")
        second = None
    except Exception as exc:  # noqa: BLE001
        second = exc
    assert second is not None
    await wait_recovery(lab, "rc-guard")
    await lab.shutdown()


# ------------------------------------------------------------------ recovery budget
async def test_budget_exhausted_without_approval_then_approved_budget_works(tmp_path, db_path):
    lab = make_lab(tmp_path, db_path)
    lab.create(random_request("rc-budget", 5))  # 5 runs, budget 5: no leftover slots
    ids = [r.run_id for r in lab.repo.list_runs("rc-budget")]
    finish_all_but(lab, "rc-budget", {ids[0]: (NO_LAP, 1)})
    lab.recovery_start("rc-budget")  # no approved recovery budget
    job = await wait_recovery(lab, "rc-budget")
    assert job["status"] == "budget_exhausted"
    assert job["budget_blocked"] is True
    assert lab.detail("rc-budget")["runs_total"] == 5  # nothing was added
    # the stored spec is untouched: the experiment budget is still 5
    assert lab.repo.get_spec("rc-budget").run_budget == 5

    # a second recovery with an explicitly approved budget of 2 persists the extension
    # into the spec (the executor enforces run_budget on every execution) and may then
    # add replacements beyond the original five slots
    lab.recovery_start("rc-budget", recovery_budget=2)
    job = await wait_recovery(lab, "rc-budget")
    assert job["status"] == "completed_with_infeasible_runs"
    res = lab.detail("rc-budget")
    assert res["runs_total"] == 6  # 5 original + 1 replacement inside the approved budget
    assert lab.repo.get_spec("rc-budget").run_budget == 7  # 5 + 2 approved
    assert lab.repo.get_spec("rc-budget").metadata["recovery_budget_total"] == 2
    added = [r for r in res["runs"] if r["run_id"] not in ids]
    assert len(added) == 1 and added[0]["source"] == "auto_recovery"
    await lab.shutdown()


async def test_recovery_budget_is_bounded_and_validated(tmp_path, db_path):
    lab = make_lab(tmp_path, db_path)
    lab.create(request("rc-bounds"))
    ids = [r.run_id for r in lab.repo.list_runs("rc-bounds")]
    finish_all_but(lab, "rc-bounds", {ids[0]: (TIMEOUT, 1)})
    for bad in (-1, 101, 1.5, "2"):
        with pytest.raises(ValueError, match="recovery_budget"):
            lab.recovery_start("rc-bounds", bad)
    lab.recovery_start("rc-bounds")
    await wait_recovery(lab, "rc-bounds")
    await lab.shutdown()


# ------------------------------------------------------------------ persistence & resume
async def test_recovery_job_is_persisted_and_visible_after_restart(tmp_path, db_path):
    lab1 = make_lab(tmp_path, db_path)
    lab1.create(request("rc-persist"))
    ids = [r.run_id for r in lab1.repo.list_runs("rc-persist")]
    finish_all_but(lab1, "rc-persist", {ids[0]: (NO_LAP, 1)})
    lab1.recovery_start("rc-persist")
    job = await wait_recovery(lab1, "rc-persist")
    assert job["status"] == "completed_with_infeasible_runs"
    path = lab1._recovery_path("rc-persist")
    assert path.is_file()
    stored = json.loads(path.read_text())
    assert stored["status"] == "completed_with_infeasible_runs" and stored["experiment_id"] == "rc-persist"
    await lab1.shutdown()

    lab2 = make_lab(tmp_path, db_path)  # a fresh application on the same data dir
    status = lab2.recovery_status("rc-persist")  # readable without any in-memory state
    assert status["status"] == "completed_with_infeasible_runs"
    await lab2.shutdown()


async def test_running_recovery_resumes_after_restart(tmp_path, db_path):
    lab1 = make_lab(tmp_path, db_path, runner=FakeRunner(delay_s=5))
    lab1.create(request("rc-resume"))
    ids = [r.run_id for r in lab1.repo.list_runs("rc-resume")]
    finish_all_but(lab1, "rc-resume", {ids[0]: (TIMEOUT, 1)})  # retryable: the controller will retry it
    lab1.recovery_start("rc-resume")
    await asyncio.sleep(0.4)  # let the controller reach runner.wait on the retried run
    assert lab1._recovery_path("rc-resume").is_file()
    await lab1.shutdown()  # the persisted job stays 'running'
    stored = json.loads(lab1._recovery_path("rc-resume").read_text())
    assert stored["status"] == "running"

    lab2 = make_lab(tmp_path, db_path)  # restart with a fast runner
    await lab2.startup()
    job = await wait_recovery(lab2, "rc-resume")
    assert job["status"] == "completed"
    assert lab2.detail("rc-resume")["counts"]["failed"] == 0
    await lab2.shutdown()


# ------------------------------------------------------------------ design-aware replacement
async def test_replacement_uses_design_aware_pick_not_first_random(tmp_path, db_path):
    lab = make_lab(tmp_path, db_path)
    lab.create(request("rc-design"))
    res = lab._result("rc-design")
    spec = res.spec
    seed = (spec.random_seed or 0) + len(res.runs) * 7919
    pool = await lab._replacement_pool(spec, res, lab.registry.select(spec)[1], seed)
    assert pool
    pick = lab._choose_replacement(spec, res, pool)
    assert pick in pool
    # determinism: same inputs -> same pick
    assert lab._choose_replacement(spec, res, pool) == pick
    # a centre-point failure prefers a centre-ish candidate when the pool has one
    centre_cfg = {f.name: f.decode(0.0) for f in spec.factors if f.factor_type == "continuous"}
    centre_cfg.update({f.name: (f.values or [None])[0] for f in spec.factors if f.factor_type != "continuous"})
    extreme_cfg = {f.name: f.upper for f in spec.factors if f.factor_type == "continuous"}
    extreme_cfg.update({f.name: (f.values or [None])[0] for f in spec.factors if f.factor_type != "continuous"})
    chosen = lab._choose_replacement(spec, res, [extreme_cfg, centre_cfg], prefer_center=True)
    assert chosen == centre_cfg
    await lab.shutdown()


# ------------------------------------------------------------------ calibration -> profile
async def test_calibration_proposal_reviews_each_bound_and_shrinks_on_failure(tmp_path, db_path):
    lab = make_lab(tmp_path, db_path)
    adjustable = lab.setup_profile_view(CAR)["parameters"]
    names = list(adjustable)[:2]
    assert names
    n1, n2 = names
    stock = {n: adjustable[n]["sim_low"] + 0.4 * (adjustable[n]["sim_high"] - adjustable[n]["sim_low"]) for n in names}
    steps = [{"kind": "baseline", "run_id": "baseline", "status": "completed", "best_lap_time": 100.0,
              "configuration": dict(stock)}]
    for name in names:
        lo = adjustable[name]["sim_low"]
        hi = adjustable[name]["sim_high"]
        steps.append({"kind": "parameter", "parameter": name, "bound": "low", "run_id": f"{name}-low",
                      "status": "completed", "best_lap_time": 100.5, "configuration": {**stock, name: lo}})
        steps.append({"kind": "parameter", "parameter": name, "bound": "high", "run_id": f"{name}-high",
                      "status": "failed", "error": "boom", "configuration": {**stock, name: hi}})
    lab._calibration_jobs["j1"] = {"job_id": "j1", "status": "done", "car": CAR, "parameters": names,
                                  "steps": steps, "cancel_requested": False}
    p = lab.calibration_proposal("j1")
    assert p["baseline_lap_time"] == 100.0
    for name in names:
        v = p["parameters"][name]
        # only the low bound produced a lap: the proposal is stock..low, not the full tested range
        assert v["proposed"] is True
        assert v["safe_min"] == pytest.approx(min(stock[name], adjustable[name]["sim_low"]))
        assert v["safe_max"] == pytest.approx(max(stock[name], adjustable[name]["sim_low"]))
        assert v["low_delta"] == pytest.approx(0.5) and v["high_delta"] is None
    # a running job has no proposal yet
    lab._calibration_jobs["j2"] = {"job_id": "j2", "status": "running", "car": CAR, "parameters": names, "steps": []}
    with pytest.raises(Exception, match="has not finished"):
        lab.calibration_proposal("j2")
    with pytest.raises(Exception):
        lab.calibration_proposal("missing")
    await lab.shutdown()


async def test_calibration_proposal_full_range_when_both_bounds_complete(tmp_path, db_path):
    lab = make_lab(tmp_path, db_path)
    adjustable = lab.setup_profile_view(CAR)["parameters"]
    name = next(iter(adjustable))
    info = adjustable[name]
    lab._calibration_jobs["j3"] = {
        "job_id": "j3", "status": "done", "car": CAR, "parameters": [name],
        "steps": [
            {"kind": "baseline", "run_id": "baseline", "status": "completed", "best_lap_time": 100.0,
             "configuration": {name: 50.0}},
            {"kind": "parameter", "parameter": name, "bound": "low", "run_id": "l", "status": "completed",
             "best_lap_time": 100.2, "configuration": {name: info["sim_low"]}},
            {"kind": "parameter", "parameter": name, "bound": "high", "run_id": "h", "status": "completed",
             "best_lap_time": 100.9, "configuration": {name: info["sim_high"]}},
        ], "cancel_requested": False}
    v = lab.calibration_proposal("j3")["parameters"][name]
    assert v["safe_min"] == pytest.approx(info["sim_low"]) and v["safe_max"] == pytest.approx(info["sim_high"])
    assert v["low_delta"] == pytest.approx(0.2) and v["high_delta"] == pytest.approx(0.9)
    await lab.shutdown()


# ------------------------------------------------------------------ API surface
async def test_recover_api_accepts_budget_and_status_is_readable(tmp_path, db_path, client):
    lab = client.lab
    d = client.post("/api/experiments", json={
        **{k: v for k, v in
           {"mode": "speed_dreams", "car": CAR, "track": TRACK, "ai_driver": AI,
            "session_type": "practice", "laps": 3}.items()},
        "name": "api recovery", "design": {"method": "full_factorial", "replicates": 1, "run_budget": 40, "seed": 1},
    }).json()
    exp_id = d["id"]
    # mark one run failed through the service, then drive recovery over HTTP
    run = lab.repo.list_runs(exp_id)[0]
    set_run(lab, exp_id, run.run_id, RunStatus.FAILED, error=TIMEOUT, attempts=MAX_ATTEMPTS_PER_RUN)
    # all other runs must be terminal before recovery may start
    for r in lab.repo.list_runs(exp_id):
        if r.run_id != run.run_id:
            set_run(lab, exp_id, r.run_id, RunStatus.COMPLETED)
    r = client.post(f"/api/experiments/{exp_id}/recover", json={"recovery_budget": 3})
    assert r.status_code == 202 and r.json()["recovery_budget"] == 3
    r = client.post(f"/api/experiments/{exp_id}/recover", json={"recovery_budget": -1})
    assert r.status_code == 422
    end = time.time() + 60
    status = None
    while time.time() < end:
        status = client.get(f"/api/experiments/{exp_id}/recover/status").json()
        if status["status"] != "running":
            break
        time.sleep(0.05)
    assert status["status"] == "partial"
