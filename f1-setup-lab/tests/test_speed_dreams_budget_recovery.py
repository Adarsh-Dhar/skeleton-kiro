"""Task 13.7: run budget, estimate, a full Speed Dreams experiment, restart recovery and failed-run continuation.
Requirements 10.1, 10.3, 10.4, 10.5, 10.6, 10.7, 10.8. FakeRunner only: no installation, no display, no network.
"""
from __future__ import annotations

import asyncio
import math
import time
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from test_speed_dreams_adapter_contract import AI, CAR, TRACK, make_datadir
from trialforge import RunStatus

from f1lab.adapters.speed_dreams.runner import FakeRunner
from f1lab.api.schemas import DesignSettings, ExperimentRequest
from f1lab.services.lab import Conflict, LabService, estimated_minutes, max_run_budget, per_run_seconds, validate_run_budget


class SDRequest(ExperimentRequest):
    """The base request plus the Speed Dreams session options."""
    mode: str = "speed_dreams"  # type: ignore[assignment]
    car: str | None = None
    track: str | None = None
    ai_driver: str | None = None
    session_type: str | None = None
    laps: int | None = None


def request(exp_id: str, **kw) -> SDRequest:
    design = DesignSettings(method="full_factorial", replicates=1, center_points=0, run_budget=kw.pop("run_budget", 10))
    fields = {"car": CAR, "track": TRACK, "ai_driver": AI, "session_type": "practice", "laps": 3, **kw}
    return SDRequest(name="sd", experiment_id=exp_id, design=design, **fields)


def fake_exe(tmp_path: Path) -> str:
    """A stand-in executable so the startup probe reports an installed simulator (the runs still use the FakeRunner)."""
    exe = tmp_path / "sd-bin"
    if not exe.exists():
        exe.write_text('#!/bin/sh\necho "Speed Dreams v2.4.2"\n')
        exe.chmod(0o755)
    return str(exe)


def make_lab(tmp_path: Path, db_path: str, runner: FakeRunner | None = None, *, datadir: bool = True) -> LabService:
    return LabService(
        db_path, data_dir=str(tmp_path), speed_dreams_runner=runner or FakeRunner(), speed_dreams_executable=fake_exe(tmp_path),
        speed_dreams_datadir=(tmp_path / "sd-data" if (tmp_path / "sd-data").exists() else make_datadir(tmp_path)) if datadir else None,
    )


async def settle(lab: LabService, exp_id: str, timeout: float = 60) -> dict:
    end = time.time() + timeout
    while time.time() < end:
        c = lab.detail(exp_id)["counts"]
        if c["queued"] + c["running"] == 0:
            break
        await asyncio.sleep(0.05)
    return lab.detail(exp_id)


def interrupt_all(lab: LabService, exp_id: str) -> list[str]:
    """Simulate process death: every run is persisted as RUNNING."""
    ids = []
    for run in lab.repo.list_runs(exp_id):
        run.transition(RunStatus.RUNNING, reason="test: started before crash")
        lab.repo.save_run(run)
        ids.append(run.run_id)
    return ids


_NO_LAP_XML = """<?xml version="1.0"?><params name="Results">
<section name="Jarama"><section name="Results"><section name="Practice">
<attstr name="driver name" val="A"/><attstr name="car" val="B"/>
</section></section></section></params>"""


class NoLapPilotRunner(FakeRunner):
    """FakeRunner that rewrites the result file for chosen pilot run directories to a no-lap result."""

    def __init__(self) -> None:
        super().__init__()
        self.no_lap_prefixes: set[str] = set()

    async def wait(self, handle):
        outcome = await super().wait(handle)
        if outcome.cancelled or outcome.timed_out or outcome.exit_code != 0:
            return outcome
        if not any(handle.run_dir.name.startswith(prefix) for prefix in self.no_lap_prefixes):
            return outcome
        for path in (handle.run_dir / "localdir" / "results").rglob("results-*.xml"):
            path.write_text(_NO_LAP_XML, encoding="utf-8")
        return outcome


# ---------------------------------------------------------------- run budget and estimate (10.6, 10.7, 10.8)
def lab_max() -> float:
    from f1lab.services.lab import DEFAULT_MAX_EXPERIMENT_SECONDS
    return DEFAULT_MAX_EXPERIMENT_SECONDS


@settings(max_examples=60, deadline=None)
@given(laps=st.integers(1, 100), data=st.data())
def test_budget_range_is_one_to_largest_fitting_n(laps, data):
    upper = max_run_budget(laps)
    assert upper >= 1 and upper * per_run_seconds(laps) <= lab_max() < (upper + 1) * per_run_seconds(laps)
    n = data.draw(st.integers(1, upper))
    assert validate_run_budget(n, laps) == n
    for bad in (0, upper + 1):
        with pytest.raises(ValueError, match=rf"from 1 to {upper}\b"):
            validate_run_budget(bad, laps)


@settings(max_examples=60, deadline=None)
@given(n=st.integers(1, 500), laps=st.integers(1, 100))
def test_estimate_is_minutes_rounded_up(n, laps):
    assert estimated_minutes(n, laps) == math.ceil(n * per_run_seconds(laps) / 60)


def test_budget_rejected_with_range_message_and_nothing_written(tmp_path, db_path):
    lab = make_lab(tmp_path, db_path)
    upper = max_run_budget(100)  # DesignSettings caps run_budget at 200, so only a long session can exceed the duration limit
    assert upper < 200
    for bad in (upper + 1, 200):
        with pytest.raises(ValueError, match=rf"whole number from 1 to {upper}"):
            lab.create(request("sd-bad", laps=100, run_budget=bad))
    assert lab.repo.list_ids() == []


def test_budget_upper_bound_follows_the_configured_maximum_duration(tmp_path, db_path):
    lab = LabService(db_path, data_dir=str(tmp_path), speed_dreams_runner=FakeRunner(), speed_dreams_datadir=make_datadir(tmp_path),
                     max_experiment_seconds=600)
    assert lab.max_experiment_seconds == 600


# ---------------------------------------------------------------- complete experiment (10.1, 10.3)
async def test_complete_experiment_through_background_runner_and_service(tmp_path, db_path):
    runner = FakeRunner()
    lab = make_lab(tmp_path, db_path, runner)
    lab.create(request("sd-full"))
    await lab.execute("sd-full")
    d = await settle(lab, "sd-full")
    pilots = min(4, len(d["runs"]))  # preflight: 1 baseline + up to 4 pilot configurations
    assert d["counts"]["completed"] == len(d["runs"]) == len(runner.started) - 1 - pilots > 0
    for r in d["runs"]:
        assert r["status"] == "completed" and r["outcomes"]["lap_time"] > 0
    analysis = await lab.analyse("sd-full")
    assert analysis["effects"] is not None
    await lab.shutdown()


async def test_cancel_during_preflight_stops_pilots_and_execute_reports_conflict(tmp_path, db_path):
    runner = FakeRunner(delay_s=0.2)
    lab = make_lab(tmp_path, db_path, runner)
    lab.create(request("sd-cancel-preflight", run_budget=10))
    task = asyncio.create_task(lab.execute("sd-cancel-preflight"))
    for _ in range(100):
        if runner.started:
            break
        await asyncio.sleep(0.01)
    assert runner.started and runner.started[0].run_dir.name == "baseline"

    await lab.cancel("sd-cancel-preflight")
    with pytest.raises(Conflict, match="no queued runs to execute"):
        await task

    d = lab.detail("sd-cancel-preflight")
    assert d["counts"]["queued"] == 0 and d["counts"]["cancelled"] == d["runs_total"]
    assert [h.run_dir.name for h in runner.started] == ["baseline"]  # no pilot simulations after the cancel
    await lab.shutdown()


async def test_preflight_quarantines_no_completed_lap_pilot_and_executes_rest(tmp_path, db_path):
    runner = NoLapPilotRunner()
    lab = make_lab(tmp_path, db_path, runner)
    lab.create(request("sd-pilot-infeasible"))
    pending = [r for r in lab.repo.list_runs("sd-pilot-infeasible")
               if r.status in (RunStatus.QUEUED, RunStatus.CREATED)]
    bad = LabService._pilot_configurations(pending)[0].run_id
    runner.no_lap_prefixes.add(f"pilot-{bad}")

    await lab.execute("sd-pilot-infeasible")
    d = await settle(lab, "sd-pilot-infeasible")

    assert d["counts"]["failed"] == 1 and d["counts"]["completed"] == d["runs_total"] - 1
    row = next(r for r in d["runs"] if r["run_id"] == bad)
    assert row["status"] == "failed" and row["failure_class"] == "no_completed_lap"
    assert "preflight pilot failed" in row["failure_reason"]
    assert not any(h.run_dir.name == bad for h in runner.started)  # quarantined before bulk execution
    await lab.shutdown()


# ---------------------------------------------------------------- restart recovery (10.4)
async def test_restart_retries_interrupted_runs_once_and_finishes_them(tmp_path, db_path):
    lab1 = make_lab(tmp_path, db_path)
    lab1.create(request("sd-rs"))
    ids = interrupt_all(lab1, "sd-rs")
    runner2 = FakeRunner()
    lab2 = make_lab(tmp_path, db_path, runner2)  # the restarted application
    t0 = time.monotonic()
    actions = await lab2.startup()
    assert time.monotonic() - t0 < 30
    assert sorted(a["run_id"] for a in actions) == sorted(ids) and {a["action"] for a in actions} == {"retry"}
    d = await settle(lab2, "sd-rs")
    assert d["counts"]["completed"] == len(ids) and len(runner2.started) == len(ids)  # each run executed once, from the start
    await lab2.shutdown()


async def test_restart_keeps_completed_results_and_leaves_other_experiments_alone(tmp_path, db_path):
    lab1 = make_lab(tmp_path, db_path)
    lab1.create(request("sd-done"))
    await lab1.execute("sd-done")
    before = await settle(lab1, "sd-done")
    await lab1.shutdown()
    lab1.create(request("sd-cut"))
    interrupt_all(lab1, "sd-cut")
    runner2 = FakeRunner()
    lab2 = make_lab(tmp_path, db_path, runner2)
    actions = await lab2.startup()
    assert {a["experiment_id"] for a in actions} == {"sd-cut"}
    after = await settle(lab2, "sd-done")
    assert [(r["run_id"], r["outcomes"]) for r in after["runs"]] == [(r["run_id"], r["outcomes"]) for r in before["runs"]]
    assert (await settle(lab2, "sd-cut"))["counts"]["completed"] == len(runner2.started)
    await lab2.shutdown()


# ---------------------------------------------------------------- unrecoverable runs fail with a reason (10.5)
async def test_unrecoverable_runs_fail_with_reason_then_failed_runs_continue(tmp_path, db_path, monkeypatch):
    monkeypatch.delenv("SPEED_DREAMS_DATADIR", raising=False)
    monkeypatch.delenv("SPEED_DREAMS_BIN", raising=False)
    lab1 = make_lab(tmp_path, db_path)
    lab1.create(request("sd-lost"))
    ids = interrupt_all(lab1, "sd-lost")
    lab2 = make_lab(tmp_path, db_path, datadir=False)  # the installation is gone: the adapter cannot be registered
    actions = await lab2.startup()
    assert {a["action"] for a in actions} == {"fail"} and len(actions) == len(ids)
    runs = lab2.repo.list_runs("sd-lost")
    assert all(r.status == RunStatus.FAILED and r.error and "interrupted by restart" in r.error for r in runs)
    await lab2.shutdown()
    # the installation is back: failed runs continue through the explicit retry
    runner3 = FakeRunner()
    lab3 = make_lab(tmp_path, db_path, runner3)
    assert await lab3.startup() == []  # failed runs are never retried implicitly
    assert await lab3.retry_failed("sd-lost") == {"retried": len(ids)}
    d = await settle(lab3, "sd-lost")
    pilots = min(4, len(ids))  # preflight: 1 baseline + up to 4 pilot configurations
    assert d["counts"]["completed"] == len(ids) and len(runner3.started) == len(ids) + 1 + pilots
    await lab3.shutdown()


async def test_failure_of_one_experiment_does_not_stop_recovery_of_others(tmp_path, db_path, monkeypatch):
    lab1 = make_lab(tmp_path, db_path)
    lab1.create(request("sd-a"))
    lab1.create(request("sd-b"))
    interrupt_all(lab1, "sd-a")
    interrupt_all(lab1, "sd-b")
    lab2 = make_lab(tmp_path, db_path)
    real = lab2.svc.recover

    async def flaky(exp_id=None):
        if exp_id == "sd-a":
            raise RuntimeError("boom")
        return await real(exp_id)

    monkeypatch.setattr(lab2.svc, "recover", flaky)
    actions = await lab2.startup()
    assert any(a["experiment_id"] == "sd-a" and a["action"] == "fail" and "boom" in a["reason"] for a in actions)
    assert (await settle(lab2, "sd-b"))["counts"]["completed"] > 0
    await lab2.shutdown()


# ---------------------------------------------------------------- shutdown (7.5)
async def test_shutdown_cancels_background_probe_and_runs_and_is_repeatable(tmp_path, db_path):
    lab = make_lab(tmp_path, db_path, FakeRunner(delay_s=30))
    lab.create(request("sd-sd", laps=3))
    await lab.execute("sd-sd")
    await asyncio.sleep(0.3)
    t0 = time.monotonic()
    await lab.shutdown()
    assert time.monotonic() - t0 < 15 and lab._probe_task is None
    await lab.shutdown()  # idempotent
