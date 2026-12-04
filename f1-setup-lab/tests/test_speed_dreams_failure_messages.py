"""Exact AdapterError messages of the Speed Dreams adapter (Requirements 7.7 to 7.12) and metric rules (6.x)."""
from __future__ import annotations

import shutil
from datetime import UTC, datetime
from pathlib import Path

import pytest
from trialforge import AdapterError, ExecutionContext

from f1lab.adapters.speed_dreams.factor_mapping import FactorMapping
from f1lab.adapters.speed_dreams.result_parser import expected_result_path
from f1lab.adapters.speed_dreams.runner import FakeRunner, RunHandle, RunOutcome
from f1lab.adapters.speed_dreams.status import SUPPORTED_VERSIONS, SimulatorStatus
from f1lab.adapters.speed_dreams_adapter import SpeedDreamsAdapter

FIXTURES = Path(__file__).parent / "fixtures" / "speed_dreams"
CAR, TRACK, DRIVER = "sc-cavallo-360", "jarama", "simplix"


def _datadir(root: Path) -> Path:
    for name in ("setup_sc-cavallo-360.xml", "category_Supercars.xml", "session_config_practice.xml"):
        assert (FIXTURES / name).is_file(), f"required fixture is missing: {name}"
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


def _adapter(root: Path, runner: FakeRunner | None = None, **kw) -> SpeedDreamsAdapter:
    return SpeedDreamsAdapter(
        "sd-msg", runner=runner or FakeRunner(), factor_mapping=FactorMapping(_datadir(root)),
        runs_root=root / "runs", car=CAR, track=TRACK, laps=3, ai_driver=DRIVER, version="2.4.2", **kw,
    )  # fmt: skip


def _ctx(run_id: str = "r1", config: dict | None = None, metrics: list[str] | None = None) -> ExecutionContext:
    meta = {"requested_metrics": metrics} if metrics else {}
    return ExecutionContext(experiment_id="exp", run_id=run_id, configuration=config or {}, metadata=meta)


def _status(installed: bool, reason: str | None, version: str | None, path: str | None) -> SimulatorStatus:
    return SimulatorStatus(installed, version, path, datetime.now(UTC), reason)


class _LogRunner(FakeRunner):
    """Crash run whose stdout holds a chosen number of lines."""

    def __init__(self, lines: int, exit_code: int = 3) -> None:
        super().__init__(crash=True, exit_code=exit_code)
        self.lines = lines

    async def wait(self, handle: RunHandle) -> RunOutcome:
        outcome = await super().wait(handle)
        outcome.stdout_path.write_text("".join(f"line {i}\n" for i in range(1, self.lines + 1)))
        outcome.stderr_path.write_text("")
        return outcome


class _ResultRunner(FakeRunner):
    """Exit 0 run that then deletes or rewrites the result file."""

    def __init__(self, content: str | None) -> None:
        super().__init__()
        self.content = content

    async def wait(self, handle: RunHandle) -> RunOutcome:
        outcome = await super().wait(handle)
        (result,) = (handle.run_dir / "localdir" / "results").glob("*/results-*.xml")
        if self.content is None:
            result.unlink()
        else:
            result.write_text(self.content, encoding="utf-8")
        return outcome


def _no_run_started(root: Path, runner: FakeRunner) -> None:
    assert runner.started == []
    assert not (root / "runs").exists()


# -- Requirements 7.7 to 7.12 -------------------------------------------------------------------------

@pytest.mark.parametrize("reason", ["executable missing", "not executable"])
async def test_7_7_not_installed_names_path_and_starts_nothing(tmp_path: Path, reason: str) -> None:
    runner = FakeRunner()
    adapter = _adapter(tmp_path, runner, status=_status(False, reason, None, "/opt/sd/speed-dreams-2"))
    with pytest.raises(AdapterError) as exc:
        await adapter.execute_run(_ctx())
    assert str(exc.value) == "engine is not installed: /opt/sd/speed-dreams-2"
    _no_run_started(tmp_path, runner)


async def test_7_8_unsupported_version_states_found_and_supported(tmp_path: Path) -> None:
    runner = FakeRunner()
    adapter = _adapter(tmp_path, runner, status=_status(False, "version unsupported", "1.0", "/opt/sd/sd2"))
    with pytest.raises(AdapterError) as exc:
        await adapter.execute_run(_ctx())
    assert str(exc.value) == (
        f"engine version 1.0 is not supported; supported versions: {', '.join(SUPPORTED_VERSIONS)}"
    )
    _no_run_started(tmp_path, runner)


async def test_7_9_nonzero_exit_is_retryable_and_shows_last_20_lines(tmp_path: Path) -> None:
    with pytest.raises(AdapterError) as exc:
        await _adapter(tmp_path, _LogRunner(25, exit_code=3)).execute_run(_ctx())
    expected_tail = "\n".join(f"line {i}" for i in range(6, 26))
    assert str(exc.value) == f"engine exited with status 3; last output:\n{expected_tail}"
    assert exc.value.retryable is True


async def test_7_9_fewer_than_20_lines_shows_all(tmp_path: Path) -> None:
    with pytest.raises(AdapterError) as exc:
        await _adapter(tmp_path, _LogRunner(4, exit_code=1)).execute_run(_ctx())
    assert str(exc.value) == "engine exited with status 1; last output:\nline 1\nline 2\nline 3\nline 4"


async def test_7_10_missing_result_names_expected_path_and_is_not_retryable(tmp_path: Path) -> None:
    adapter = _adapter(tmp_path, _ResultRunner(None))
    with pytest.raises(AdapterError) as exc:
        await adapter.execute_run(_ctx("r10"))
    run_dir = adapter.run_directory("exp", "r10")
    msg = str(exc.value)
    assert msg.startswith(f"result file not found, expected {expected_result_path(run_dir)}")
    assert "; last output:\n" in msg and "Fake session" in msg
    assert exc.value.retryable is False


async def test_no_completed_lap_is_retryable(tmp_path: Path) -> None:
    no_lap = (
        '<?xml version="1.0"?><params name="Results">'
        '<section name="Jarama"><section name="Results"><section name="Practice">'
        '<attstr name="driver name" val="A"/><attstr name="car" val="B"/>'
        '</section></section></section></params>'
    )
    adapter = _adapter(tmp_path, _ResultRunner(no_lap))
    with pytest.raises(AdapterError) as exc:
        await adapter.execute_run(_ctx("r-no-lap"))
    assert exc.value.retryable is True
    assert getattr(exc.value, "failure_kind", None) == "no_completed_lap"


async def test_7_11_unparseable_result_names_file_and_first_error(tmp_path: Path) -> None:
    adapter = _adapter(tmp_path, _ResultRunner("<params><section></params>"))
    with pytest.raises(AdapterError) as exc:
        await adapter.execute_run(_ctx("r11"))
    run_dir = adapter.run_directory("exp", "r11")
    (path,) = (run_dir / "localdir" / "results").glob("*/results-*.xml")
    msg = str(exc.value)
    assert msg.startswith(f"result file {path} cannot be parsed: ")
    assert "mismatched tag" in msg
    assert getattr(exc.value, "retryable", False) is False


async def test_7_12_invalid_configuration_is_not_retryable_and_starts_nothing(tmp_path: Path) -> None:
    runner = FakeRunner()
    adapter = _adapter(tmp_path, runner)
    with pytest.raises(AdapterError) as exc:
        await adapter.execute_run(_ctx(config={"bogus": 1.5}))
    assert str(exc.value) == f"car '{CAR}': invalid configuration: unknown parameter 'bogus' (value 1.5)"
    assert getattr(exc.value, "retryable", False) is False
    _no_run_started(tmp_path, runner)


@pytest.mark.parametrize(
    "name,value",
    [
        ("mass", 1200.0),
        ("cx", 0.3),
        ("front_clift", 0.5),
        ("rear_clift", 0.5),
    ],
)
async def test_fixed_property_rejected_before_simulator(tmp_path: Path, name: str, value: float) -> None:
    runner = FakeRunner()
    adapter = _adapter(tmp_path, runner)
    with pytest.raises(AdapterError, match=f"fixed vehicle property '{name}'"):
        await adapter.execute_run(_ctx(run_id="fixed-property-test", config={name: value}))
    assert runner.started == []
    assert not (tmp_path / "runs").exists()


# -- Requirements 6.1, 6.2, 6.6, 6.7, 6.8 -------------------------------------------------------------

async def test_one_lap_time_per_lap_with_unit_and_lap_number(tmp_path: Path) -> None:
    resp = await _adapter(tmp_path).execute_run(_ctx())
    laps = [m for m in resp.measurements if m.metric == "lap_time"]
    assert [m.metadata["lap"] for m in laps] == [1, 2, 3]
    assert all(m.value > 0 and m.unit == "s" and m.source == "simulation 2.4.2" for m in laps)
    assert all(m.metadata["synthetic"] is False for m in resp.measurements)


async def test_top_speed_converted_with_original_unit_recorded(tmp_path: Path) -> None:
    resp = await _adapter(tmp_path).execute_run(_ctx(metrics=["top_speed"]))
    (m,) = resp.measurements
    assert m.metric == "top_speed" and m.unit == "km/h" and m.raw_unit == "m/s"
    assert m.value == pytest.approx(m.raw_value * 3.6) and m.metadata["original_unit"] == "m/s"


async def test_underivable_metrics_are_never_fabricated(tmp_path: Path) -> None:
    resp = await _adapter(tmp_path).execute_run(_ctx(metrics=["stability", "tyre_degradation", "sector_1"]))
    assert resp.measurements == []


async def test_missing_top_speed_raises_naming_metric_and_stores_nothing(tmp_path: Path) -> None:
    text = "\n".join(
        line for line in (FIXTURES / "result_practice_jarama_3laps.xml").read_text().splitlines()
        if 'name="top speed"' not in line
    )
    adapter = _adapter(tmp_path, _ResultRunner(text))
    with pytest.raises(AdapterError, match="missing metric top_speed"):
        await adapter.execute_run(_ctx("r67", metrics=["top_speed"]))
    assert "r67" not in adapter._cache


async def test_invalid_lap_time_names_metric_and_lap(tmp_path: Path) -> None:
    text = (FIXTURES / "result_practice_jarama_3laps.xml").read_text().replace(
        'name="time" val="104.552"', 'name="time" val="0"'
    )
    with pytest.raises(AdapterError, match="metric lap_time of lap 2"):
        await _adapter(tmp_path, _ResultRunner(text)).execute_run(_ctx())
