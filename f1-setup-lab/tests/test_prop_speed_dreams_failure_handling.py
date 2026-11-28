"""Property tests for adapter failure handling (Properties 10 and 11).

**Property 10: A missing or unparseable result file always raises, never partially succeeds**
**Property 11: Timeout always terminates the process and never returns success**
**Validates: Requirements 4.9, 7.3, 7.10, 7.11**
"""
from __future__ import annotations

import asyncio
import shutil
import tempfile
from pathlib import Path

from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from trialforge import AdapterError, ExecutionContext

from f1lab.adapters.speed_dreams.factor_mapping import FactorMapping
from f1lab.adapters.speed_dreams.runner import FakeRunner, RunHandle, RunOutcome
from f1lab.adapters.speed_dreams_adapter import SpeedDreamsAdapter

FIXTURES = Path(__file__).parent / "fixtures" / "speed_dreams"
CAR = "sc-cavallo-360"
TRACK = "jarama"
DRIVER = "simplix"
SETTINGS = settings(max_examples=25, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture])

run_ids = st.from_regex(r"[A-Za-z0-9][A-Za-z0-9_-]{0,15}", fullmatch=True)


def _make_datadir(root: Path) -> Path:
    data = root / "data"
    (data / "cars" / "models" / CAR).mkdir(parents=True)
    shutil.copy(FIXTURES / f"setup_{CAR}.xml", data / "cars" / "models" / CAR / f"{CAR}.xml")
    (data / "cars" / "categories").mkdir()
    shutil.copy(FIXTURES / "category_Supercars.xml", data / "cars" / "categories" / "Supercars.xml")
    (data / "tracks" / "circuit" / TRACK).mkdir(parents=True)
    (data / "drivers" / DRIVER).mkdir(parents=True)
    (data / "config" / "raceman").mkdir(parents=True)
    shutil.copy(FIXTURES / "session_config_practice.xml", data / "config" / "raceman" / "practice.xml")
    return data


class _BadResultRunner(FakeRunner):
    """Exit 0, but the result file is absent, empty, truncated, not XML, or has an empty results section."""

    def __init__(self, kind: str, **kw) -> None:
        super().__init__(**kw)
        self.kind = kind

    async def wait(self, handle: RunHandle) -> RunOutcome:
        outcome = await super().wait(handle)
        out_dir = handle.run_dir / "localdir" / "results" / "practice"
        if self.kind == "missing":
            shutil.rmtree(handle.run_dir / "localdir" / "results", ignore_errors=True)
            return outcome
        (result,) = out_dir.glob("results-*.xml")
        text = result.read_text(encoding="utf-8")
        if self.kind == "empty":
            result.write_text("", encoding="utf-8")
        elif self.kind == "truncated":
            result.write_text(text[: max(1, len(text) // 3)], encoding="utf-8")
        elif self.kind == "garbage":
            result.write_text("this is not xml \x00 <<<", encoding="utf-8")
        return outcome


class _TrackingRunner(FakeRunner):
    """FakeRunner that records every outcome so a test can see that the process was terminated."""

    def __init__(self, **kw) -> None:
        super().__init__(**kw)
        self.outcomes: list[RunOutcome] = []

    async def wait(self, handle: RunHandle) -> RunOutcome:
        outcome = await super().wait(handle)
        self.outcomes.append(outcome)
        return outcome


def _adapter(root: Path, runner: FakeRunner, **kw) -> SpeedDreamsAdapter:
    data = _make_datadir(root)
    return SpeedDreamsAdapter(
        "sd-failure-test", runner=runner, factor_mapping=FactorMapping(data), runs_root=root / "runs",
        car=CAR, track=TRACK, laps=3, ai_driver=DRIVER, version="test", **kw,
    )  # fmt: skip


def _ctx(run_id: str) -> ExecutionContext:
    return ExecutionContext(experiment_id="exp-1", run_id=run_id, configuration={})


@SETTINGS
@given(kind=st.sampled_from(["missing", "empty", "truncated", "garbage"]), run_id=run_ids)
def test_missing_or_unparseable_result_always_raises(kind: str, run_id: str) -> None:
    """Property 10: exit 0 with a missing or broken result file raises and caches nothing."""
    root = Path(tempfile.mkdtemp())
    try:
        adapter = _adapter(root, _BadResultRunner(kind))
        try:
            asyncio.run(adapter.execute_run(_ctx(run_id)))
        except AdapterError as exc:
            assert str(exc)
            if kind == "missing":
                assert "results" in str(exc)  # names the expected path
        else:
            raise AssertionError("a bad result file returned a response")
        assert run_id not in adapter._cache
        assert not adapter._active
    finally:
        shutil.rmtree(root, ignore_errors=True)


@SETTINGS
@given(run_id=run_ids)
def test_crash_without_result_raises_even_with_exit_zero(run_id: str) -> None:
    """Property 10: a crash that leaves no result file raises even when the exit status is 0."""
    root = Path(tempfile.mkdtemp())
    try:
        adapter = _adapter(root, FakeRunner(crash=True, exit_code=0))
        try:
            asyncio.run(adapter.execute_run(_ctx(run_id)))
        except AdapterError:
            pass
        else:
            raise AssertionError("a run without a result file returned a response")
        assert run_id not in adapter._cache
    finally:
        shutil.rmtree(root, ignore_errors=True)


@SETTINGS
@given(exit_code=st.integers(min_value=1, max_value=255), run_id=run_ids)
def test_nonzero_exit_raises_retryable(exit_code: int, run_id: str) -> None:
    """Requirement 7.3 / 4.9: a non-zero exit raises with the status in the message, retryable."""
    root = Path(tempfile.mkdtemp())
    try:
        adapter = _adapter(root, FakeRunner(crash=True, exit_code=exit_code))
        try:
            asyncio.run(adapter.execute_run(_ctx(run_id)))
        except AdapterError as exc:
            assert f"status {exit_code}" in str(exc)
            assert getattr(exc, "retryable", None) is True
        else:
            raise AssertionError("a non-zero exit returned a response")
        assert run_id not in adapter._cache
    finally:
        shutil.rmtree(root, ignore_errors=True)


@SETTINGS
@given(
    timeout_s=st.floats(min_value=0.01, max_value=0.2),
    extra=st.floats(min_value=0.5, max_value=5.0),
    crash=st.booleans(),
    run_id=run_ids,
)
def test_timeout_terminates_and_never_succeeds(timeout_s: float, extra: float, crash: bool, run_id: str) -> None:
    """Property 11: a run that outlasts the timeout raises a retryable error, ends the process, caches nothing."""
    root = Path(tempfile.mkdtemp())
    try:
        runner = _TrackingRunner(delay_s=timeout_s + extra, crash=crash)
        adapter = _adapter(root, runner, run_timeout_seconds=timeout_s)

        async def go() -> None:
            await asyncio.wait_for(adapter.execute_run(_ctx(run_id)), timeout=timeout_s + 2)

        try:
            asyncio.run(go())
        except AdapterError as exc:
            assert "timed out" in str(exc)
            assert getattr(exc, "retryable", None) is True
        else:
            raise AssertionError("a timed-out run returned a response")
        (outcome,) = runner.outcomes
        assert outcome.timed_out and outcome.exit_code == -9  # the process was ended, not left running
        assert not adapter._active
        assert run_id not in adapter._cache
        assert not list((adapter.run_directory("exp-1", run_id) / "localdir").glob("results/**/*.xml"))
    finally:
        shutil.rmtree(root, ignore_errors=True)


def test_a_timed_out_run_can_be_retried_to_success(tmp_path: Path) -> None:
    """After a timeout nothing is cached, so the same run_id succeeds once the simulator is fast enough."""
    runner = FakeRunner(delay_s=1.0)
    adapter = _adapter(tmp_path, runner, run_timeout_seconds=0.05)
    try:
        asyncio.run(adapter.execute_run(_ctx("r1")))
    except AdapterError:
        pass
    else:
        raise AssertionError("expected a timeout")
    runner.delay_s = 0.0
    response = asyncio.run(adapter.execute_run(_ctx("r1")))
    assert response.completed and response.measurements
