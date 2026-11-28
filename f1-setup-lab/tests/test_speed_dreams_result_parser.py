"""Result parser against the real captured fixture (Requirements 6.2, 6.6, 6.8, 7.10, 7.11).

A missing fixture fails the test, it never skips it.
"""
from __future__ import annotations

import math
import shutil
from pathlib import Path

import pytest
from trialforge import AdapterError

from f1lab.adapters.speed_dreams.result_parser import MS_TO_KMH, expected_result_path, parse_result

FIXTURE = Path(__file__).parent / "fixtures" / "speed_dreams" / "result_practice_jarama_3laps.xml"


def _run_dir(tmp_path: Path, text: str | None = None) -> Path:
    assert FIXTURE.is_file(), f"required fixture is missing: {FIXTURE}"
    target = tmp_path / "run" / "localdir" / "results" / "practice" / "results-2026-01-01-00-00.xml"
    target.parent.mkdir(parents=True)
    if text is None:
        shutil.copy(FIXTURE, target)
    else:
        target.write_text(text, encoding="utf-8")
    return tmp_path / "run"


def test_real_fixture_gives_one_lap_time_per_lap(tmp_path: Path) -> None:
    parsed = parse_result(_run_dir(tmp_path))
    assert (parsed.track, parsed.session) == ("Jarama", "Practice")
    assert [lap.lap for lap in parsed.laps] == [1, 2, 3]
    assert [lap.time_s for lap in parsed.laps] == [108.884, 104.552, 104.538]
    assert all(lap.time_s > 0 and math.isfinite(lap.time_s) for lap in parsed.laps)
    assert parsed.units["lap_time"] == "s"


def test_top_speed_is_converted_and_original_unit_recorded(tmp_path: Path) -> None:
    parsed = parse_result(_run_dir(tmp_path))
    assert parsed.top_speed == pytest.approx(67.085 * MS_TO_KMH)
    assert parsed.top_speed_source_unit == "m/s"
    assert parsed.units["top_speed"] == "km/h" and parsed.units["lap_top_speed"] == "m/s"
    assert [lap.top_speed for lap in parsed.laps] == [65.1216, 67.0674, 67.085]  # per lap, unconverted


def test_absent_top_speed_is_not_fabricated(tmp_path: Path) -> None:
    text = "\n".join(line for line in FIXTURE.read_text().splitlines() if 'name="top speed"' not in line)
    parsed = parse_result(_run_dir(tmp_path, text))
    assert parsed.top_speed is None and all(lap.top_speed is None for lap in parsed.laps)


@pytest.mark.parametrize("bad", ["0", "-3", "nan", "inf", "abc"])
def test_invalid_lap_time_names_metric_and_lap(tmp_path: Path, bad: str) -> None:
    text = FIXTURE.read_text().replace('name="time" val="104.552"', f'name="time" val="{bad}"')
    with pytest.raises(AdapterError) as exc:
        parse_result(_run_dir(tmp_path, text))
    assert "metric lap_time of lap 2" in str(exc.value)


def test_missing_result_file_names_expected_path(tmp_path: Path) -> None:
    run_dir = tmp_path / "run"
    with pytest.raises(AdapterError) as exc:
        parse_result(run_dir)
    assert str(exc.value) == f"Speed Dreams result file not found, expected {expected_result_path(run_dir)}"


def test_unparseable_file_names_file_and_first_error(tmp_path: Path) -> None:
    run_dir = _run_dir(tmp_path, "<params><section></params>")
    path = next(run_dir.rglob("results-*.xml"))
    with pytest.raises(AdapterError) as exc:
        parse_result(run_dir)
    msg = str(exc.value)
    assert msg.startswith(f"Speed Dreams result file {path} cannot be parsed: ")
    assert "mismatched tag" in msg
