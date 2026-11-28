"""Unit tests for the Runner protocol and FakeRunner (Requirements 11.1, 7.6)."""
from __future__ import annotations

import asyncio
import xml.etree.ElementTree as ET
from pathlib import Path

from f1lab.adapters.speed_dreams.runner import FakeRunner, Runner

FIXTURE = Path(__file__).parent / "fixtures" / "speed_dreams" / "result_practice_jarama_3laps.xml"


def _result(run_dir: Path) -> Path:
    files = list((run_dir / "localdir" / "results" / "practice").glob("results-*.xml"))
    assert len(files) == 1
    return files[0]


def _laps(path: Path) -> dict[str, dict[str, str]]:
    practice = next(s for s in ET.parse(path).getroot().iter("section") if s.get("name") == "Practice")
    return {
        s.get("name"): {a.get("name"): a.get("val") for a in s.findall("attnum")}
        for s in practice.findall("section")
    }


async def test_default_run_matches_fixture_values(tmp_path: Path) -> None:
    runner = FakeRunner()
    assert isinstance(runner, Runner)
    handle = await runner.start(tmp_path / "run", "practice", 30)
    outcome = await runner.wait(handle)
    assert outcome.exit_code == 0 and not outcome.timed_out and not outcome.cancelled
    assert outcome.stdout_path == tmp_path / "run" / "stdout.log" and outcome.stderr_path.exists()
    assert _laps(_result(tmp_path / "run")) == _laps(FIXTURE)


async def test_lap_count_from_session_config(tmp_path: Path) -> None:
    raceman = tmp_path / "run" / "localdir" / "config" / "raceman"
    raceman.mkdir(parents=True)
    (raceman / "practice.xml").write_text(
        '<params name="Practice"><section name="Practice"><attnum name="laps" val="5"/></section></params>'
    )
    runner = FakeRunner()
    await runner.wait(await runner.start(tmp_path / "run", "practice", 30))
    assert len(_laps(_result(tmp_path / "run"))) == 5


async def test_crash_mode_writes_no_result_and_uses_exit_code(tmp_path: Path) -> None:
    runner = FakeRunner(crash=True, exit_code=3)
    outcome = await runner.wait(await runner.start(tmp_path, "practice", 30))
    assert outcome.exit_code == 3
    assert not (tmp_path / "localdir").exists()
    assert "Error" in outcome.stdout_path.read_text()


async def test_delay_beyond_timeout_reports_timeout(tmp_path: Path) -> None:
    runner = FakeRunner(delay_s=5)
    outcome = await runner.wait(await runner.start(tmp_path, "practice", 0.05))
    assert outcome.timed_out and outcome.exit_code == -9
    assert not (tmp_path / "localdir").exists()


async def test_cancel_and_kill_interrupt_a_delayed_run(tmp_path: Path) -> None:
    runner = FakeRunner(delay_s=30)
    for action, code in ((runner.cancel, -15), (runner.kill, -9)):
        handle = await runner.start(tmp_path / str(code), "practice", 60)
        task = asyncio.create_task(runner.wait(handle))
        await asyncio.sleep(0.01)
        await action(handle)
        outcome = await asyncio.wait_for(task, 2)
        assert outcome.cancelled and outcome.exit_code == code
        assert not (tmp_path / str(code) / "localdir").exists()
