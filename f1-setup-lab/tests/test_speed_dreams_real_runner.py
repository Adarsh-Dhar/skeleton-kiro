"""RealRunner tests with a stub executable generated in a temporary directory (Requirements 7.1 to 7.7).

The stub is a POSIX shell script, not a Speed Dreams file. The ``-s`` argument of the real command line
(``<exe> -lc <localdir> -s <raceman> -x -tl 3 -ts stdout``) selects the stub's behaviour.
"""
from __future__ import annotations

import asyncio
import os
import signal
import stat
import time
from pathlib import Path

import pytest
from f1lab.adapters.speed_dreams.runner import ENV_BIN, RealRunner
from trialforge import AdapterError

STUB = r"""#!/bin/sh
# $1=-lc $2=<localdir> $3=-s $4=<mode>
echo "stub[$STUB_NAME] out args: $*"
echo "stub[$STUB_NAME] err" >&2
case "$4" in
  ok) exit 0 ;;
  fail) exit 3 ;;
  hang)
    sleep 300 &
    echo $! > child.pid
    wait ;;
  stubborn)
    trap '' TERM
    sleep 300 &
    echo $! > child.pid
    while :; do sleep 1; done ;;
esac
exit 0
"""

_spawned: list[int] = []


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


async def _gone(pid: int, within_s: float = 3.0) -> bool:
    deadline = time.monotonic() + within_s
    while time.monotonic() < deadline:
        if not _alive(pid):
            return True
        await asyncio.sleep(0.05)
    return not _alive(pid)


async def _child_pid(run_dir: Path) -> int:
    path = run_dir / "child.pid"
    for _ in range(200):
        if path.is_file() and path.read_text().strip():
            pid = int(path.read_text().strip())
            _spawned.append(pid)
            return pid
        await asyncio.sleep(0.05)
    raise AssertionError("stub did not record its child pid")


def _make_stub(directory: Path, name: str = "stub-sd") -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / name
    path.write_text(STUB.replace("$STUB_NAME", name), encoding="utf-8")
    path.chmod(0o755)
    return path


@pytest.fixture
def stub(tmp_path: Path) -> Path:
    return _make_stub(tmp_path / "bin")


@pytest.fixture(autouse=True)
def _no_env_and_cleanup(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.delenv(ENV_BIN, raising=False)
    _spawned.clear()
    yield
    for pid in _spawned:  # safety net: no leaked process whatever the test outcome
        try:
            os.killpg(pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass
        try:
            os.kill(pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass


def _runner(stub: Path, **kw) -> RealRunner:
    kw.setdefault("grace_s", 0.5)
    kw.setdefault("min_timeout_s", 0.1)
    return RealRunner(stub, **kw)


async def _start(runner: RealRunner, tmp_path: Path, mode: str, timeout_s: float = 30, name: str = "run"):
    run_dir = tmp_path / name
    handle = await runner.start(run_dir, mode, timeout_s)
    _spawned.append(runner._live[handle.run_token].pgid)
    return handle, run_dir


async def test_normal_exit_captures_output(stub: Path, tmp_path: Path) -> None:
    runner = _runner(stub)
    handle, run_dir = await _start(runner, tmp_path, "ok")
    outcome = await runner.wait(handle)
    assert (outcome.exit_code, outcome.timed_out, outcome.cancelled) == (0, False, False)
    out = outcome.stdout_path.read_text()
    assert "out args" in out and str(run_dir / "localdir") in out
    assert "-x -tl 3 -ts stdout" in out
    assert "err" in outcome.stderr_path.read_text()
    assert (run_dir / "localdir").is_dir()


async def test_non_zero_exit_reported(stub: Path, tmp_path: Path) -> None:
    runner = _runner(stub)
    handle, _ = await _start(runner, tmp_path, "fail")
    outcome = await runner.wait(handle)
    assert outcome.exit_code == 3 and not outcome.timed_out and not outcome.cancelled


async def test_timeout_stops_group_and_keeps_output(stub: Path, tmp_path: Path) -> None:
    runner = _runner(stub)
    handle, run_dir = await _start(runner, tmp_path, "hang", timeout_s=0.5)
    child = await _child_pid(run_dir)
    started = time.monotonic()
    outcome = await runner.wait(handle)
    assert outcome.timed_out and not outcome.cancelled
    assert time.monotonic() - started < 5
    assert await _gone(child)
    assert "out args" in outcome.stdout_path.read_text()
    assert "err" in outcome.stderr_path.read_text()


async def test_timeout_kills_process_that_ignores_graceful_stop(stub: Path, tmp_path: Path) -> None:
    runner = _runner(stub, grace_s=0.5)
    handle, run_dir = await _start(runner, tmp_path, "stubborn", timeout_s=0.5)
    child = await _child_pid(run_dir)
    pgid = runner._live[handle.run_token].pgid
    outcome = await runner.wait(handle)
    elapsed = time.monotonic() - handle.started_at  # the timeout runs from start
    assert outcome.timed_out and outcome.exit_code == -signal.SIGKILL
    assert 0.9 <= elapsed < 5  # timeout + grace before the kill
    assert await _gone(child) and await _gone(pgid)
    assert "out args" in outcome.stdout_path.read_text()


async def test_cancel_reports_cancelled_within_15_seconds(stub: Path, tmp_path: Path) -> None:
    runner = _runner(stub)
    handle, run_dir = await _start(runner, tmp_path, "hang")
    child = await _child_pid(run_dir)
    waiter = asyncio.ensure_future(runner.wait(handle))
    await asyncio.sleep(0.1)
    called = time.monotonic()
    await runner.cancel(handle)
    outcome = await asyncio.wait_for(waiter, timeout=15)
    assert time.monotonic() - called < 15
    assert outcome.cancelled and not outcome.timed_out
    assert await _gone(child)
    assert "err" in outcome.stderr_path.read_text()


async def test_cancel_kills_after_grace_when_stop_is_ignored(stub: Path, tmp_path: Path) -> None:
    runner = _runner(stub, grace_s=0.5)
    handle, run_dir = await _start(runner, tmp_path, "stubborn")
    child = await _child_pid(run_dir)
    waiter = asyncio.ensure_future(runner.wait(handle))
    await asyncio.sleep(0.1)
    called = time.monotonic()
    await runner.cancel(handle)
    outcome = await asyncio.wait_for(waiter, timeout=15)
    elapsed = time.monotonic() - called
    assert outcome.cancelled and outcome.exit_code == -signal.SIGKILL
    assert 0.4 <= elapsed < 15  # still alive after the stop, killed after grace
    assert await _gone(child)
    assert "out args" in outcome.stdout_path.read_text()


async def test_kill_is_immediate_and_output_readable(stub: Path, tmp_path: Path) -> None:
    runner = _runner(stub)
    handle, run_dir = await _start(runner, tmp_path, "stubborn")
    child = await _child_pid(run_dir)
    waiter = asyncio.ensure_future(runner.wait(handle))
    await asyncio.sleep(0.1)
    await runner.kill(handle)
    outcome = await asyncio.wait_for(waiter, timeout=5)
    assert outcome.cancelled and outcome.exit_code == -signal.SIGKILL
    assert await _gone(child)
    assert "out args" in outcome.stdout_path.read_text()
    assert "err" in outcome.stderr_path.read_text()


async def test_shutdown_terminates_every_process_and_children(stub: Path, tmp_path: Path) -> None:
    runner = _runner(stub, grace_s=0.5)
    handles, children, leaders = [], [], []
    for i, mode in enumerate(["hang", "stubborn", "hang"]):
        handle, run_dir = await _start(runner, tmp_path, mode, name=f"run{i}")
        handles.append(handle)
        children.append(await _child_pid(run_dir))
        leaders.append(runner._live[handle.run_token].pgid)
    assert all(_alive(p) for p in children + leaders)
    started = time.monotonic()
    await runner.shutdown()
    assert time.monotonic() - started < 15
    for pid in children + leaders:
        assert await _gone(pid), f"process {pid} survived shutdown"
    for handle in handles:  # output stays readable after shutdown
        outcome = await runner.wait(handle)
        assert outcome.cancelled
        assert "out args" in outcome.stdout_path.read_text()


async def test_leader_exit_sweeps_background_children(stub: Path, tmp_path: Path) -> None:
    runner = _runner(stub)
    handle, run_dir = await _start(runner, tmp_path, "hang", timeout_s=0.3)
    child = await _child_pid(run_dir)
    await runner.wait(handle)
    assert await _gone(child)


async def test_missing_executable_raises_and_starts_nothing(tmp_path: Path) -> None:
    missing = tmp_path / "nope" / "speed-dreams-2"
    runner = RealRunner(missing)
    run_dir = tmp_path / "run"
    with pytest.raises(AdapterError, match="Speed Dreams is not installed") as exc:
        await runner.start(run_dir, "ok", 30)
    assert str(missing) in str(exc.value)
    assert not run_dir.exists() and not runner._live


async def test_non_executable_file_raises(tmp_path: Path) -> None:
    path = tmp_path / "speed-dreams-2"
    path.write_text("#!/bin/sh\nexit 0\n")
    path.chmod(path.stat().st_mode & ~(stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH))
    runner = RealRunner(path)
    with pytest.raises(AdapterError, match="Speed Dreams is not installed") as exc:
        await runner.start(tmp_path / "run", "ok", 30)
    assert str(path) in str(exc.value)
    assert not (tmp_path / "run").exists() and not runner._live


async def test_unset_path_raises(tmp_path: Path) -> None:
    with pytest.raises(AdapterError, match="Speed Dreams is not installed"):
        await RealRunner().start(tmp_path / "run", "ok", 30)


async def test_env_var_takes_precedence_over_settings_field(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from_settings = _make_stub(tmp_path / "a", "from-settings")
    from_env = _make_stub(tmp_path / "b", "from-env")
    runner = RealRunner(from_settings, grace_s=0.5, min_timeout_s=0.1)

    handle, _ = await _start(runner, tmp_path, "ok", name="r1")
    assert "stub[from-settings]" in (await runner.wait(handle)).stdout_path.read_text()

    monkeypatch.setenv(ENV_BIN, str(from_env))
    handle, _ = await _start(runner, tmp_path, "ok", name="r2")
    assert "stub[from-env]" in (await runner.wait(handle)).stdout_path.read_text()

    monkeypatch.setenv(ENV_BIN, "   ")  # blank counts as not set
    handle, _ = await _start(runner, tmp_path, "ok", name="r3")
    assert "stub[from-settings]" in (await runner.wait(handle)).stdout_path.read_text()


async def test_invalid_env_path_is_not_replaced_by_settings_field(
    stub: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    bad = tmp_path / "missing-bin"
    monkeypatch.setenv(ENV_BIN, str(bad))
    with pytest.raises(AdapterError, match="Speed Dreams is not installed") as exc:
        await RealRunner(stub).start(tmp_path / "run", "ok", 30)
    assert str(bad) in str(exc.value)
    assert not (tmp_path / "run").exists()


@pytest.mark.parametrize("timeout_s", [9.99, 3600.01, 0])
async def test_default_timeout_range_is_10_to_3600(stub: Path, tmp_path: Path, timeout_s: float) -> None:
    with pytest.raises(AdapterError, match="allowed range"):
        await RealRunner(stub).start(tmp_path / "run", "ok", timeout_s)
    assert not (tmp_path / "run").exists()


@pytest.mark.parametrize("timeout_s", [10, 3600])
async def test_default_timeout_range_accepts_bounds(stub: Path, tmp_path: Path, timeout_s: float) -> None:
    runner = RealRunner(stub)
    handle, _ = await _start(runner, tmp_path, "ok", timeout_s=timeout_s)
    assert (await runner.wait(handle)).exit_code == 0
