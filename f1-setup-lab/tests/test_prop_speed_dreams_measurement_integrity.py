"""Properties 7 and 8: measurements pass through the adapter unmodified, and event flags are never dropped.

**Validates: Requirements 3.10, 3.11, 6.10**

Property 7: for any result the FakeRunner writes, the measurements the adapter returns have the values, units
and lap numbers that ``parse_result`` extracted from the same Run_Directory, with no rounding, correction or
dropping.

Property 8: every lap that carries an event (``damage``: the only event the result file can express, see the
``result_parser`` docstring) still yields its ``lap_time`` measurement, with the event type in its metadata.
"""

from __future__ import annotations

import asyncio
import itertools
import tempfile
from pathlib import Path

from hypothesis import given, settings
from hypothesis import strategies as st

from f1lab.adapters.speed_dreams.factor_mapping import FactorMapping
from f1lab.adapters.speed_dreams.result_parser import parse_result
from f1lab.adapters.speed_dreams.runner import FakeRunner
from f1lab.adapters.speed_dreams_adapter import SpeedDreamsAdapter

CAR = "prop-car"
TRACK = "prop-track"
DRIVER = "prop-bot"

_CAR_XML = '<?xml version="1.0"?>\n<params name="T" type="template">\n<section name="Car"><attnum name="mass" unit="kg" min="800" max="2500" val="1000"/></section>\n</params>\n'
_PRACTICE_XML = (
    '<?xml version="1.0"?>\n<params name="Practice">\n'
    '<section name="Tracks"><section name="1"><attstr name="name" val="x"/><attstr name="category" val="x"/></section></section>\n'
    '<section name="Practice"><attnum name="laps" val="1"/></section>\n'
    '<section name="Drivers"><section name="1"><attstr name="module" val="x"/><attnum name="idx" val="0"/></section></section>\n'
    "</params>\n"
)

_ids = itertools.count(1)


def _install(root: Path) -> FactorMapping:
    data = root / "data"
    model = data / "cars" / "models" / CAR
    model.mkdir(parents=True)
    (model / f"{CAR}.xml").write_text(_CAR_XML, encoding="utf-8")
    (data / "tracks" / "road" / TRACK).mkdir(parents=True)
    (data / "drivers" / DRIVER).mkdir(parents=True)
    raceman = data / "config" / "raceman"
    raceman.mkdir(parents=True)
    (raceman / "practice.xml").write_text(_PRACTICE_XML, encoding="utf-8")
    return FactorMapping(data)


def _adapter(root: Path, runner: FakeRunner, laps: int) -> SpeedDreamsAdapter:
    return SpeedDreamsAdapter(
        "prop-sd",
        runner=runner,
        factor_mapping=_install(root),
        runs_root=root / "runs",
        car=CAR,
        track=TRACK,
        laps=laps,
        ai_driver=DRIVER,
        version="test",
    )


def _execute(adapter: SpeedDreamsAdapter, root: Path):
    from trialforge import ExecutionContext

    run_id = f"run-{next(_ids)}"
    ctx = ExecutionContext(experiment_id="exp", run_id=run_id, configuration={})
    return asyncio.run(adapter.execute_run(ctx))


_lap_time = st.floats(min_value=20.0, max_value=400.0, allow_nan=False, allow_infinity=False)
_speed = st.floats(min_value=1.0, max_value=150.0, allow_nan=False, allow_infinity=False)
_damage = st.one_of(st.just(0.0), st.floats(min_value=0.001, max_value=50000.0, allow_nan=False, allow_infinity=False))


@st.composite
def _sessions(draw):
    laps = draw(st.integers(1, 8))
    return (
        laps,
        draw(st.lists(_lap_time, min_size=laps, max_size=laps)),
        draw(st.lists(_speed, min_size=laps, max_size=laps)),
        draw(st.lists(_damage, min_size=laps, max_size=laps)),
    )


def _run(session):
    laps, times, speeds, damages = session
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        runner = FakeRunner(laps=laps, lap_times=times, top_speeds=speeds, damages=damages)
        adapter = _adapter(root, runner, laps)
        response = _execute(adapter, root)
        parsed = parse_result(Path(response.metadata["run_dir"]))
        return response, parsed


@settings(max_examples=60, deadline=None)
@given(session=_sessions())
def test_measurements_equal_parser_output_exactly(session) -> None:
    """Property 7."""
    response, parsed = _run(session)
    laps = session[0]
    assert response.completed
    lap_ms = [m for m in response.measurements if m.metric == "lap_time"]
    top_ms = [m for m in response.measurements if m.metric == "top_speed"]

    # One lap_time per parsed lap, same order, lap numbers, values and unit; nothing rounded or dropped.
    assert len(parsed.laps) == laps
    assert [m.metadata["lap"] for m in lap_ms] == [lap.lap for lap in parsed.laps] == list(range(1, laps + 1))
    assert [m.value for m in lap_ms] == [lap.time_s for lap in parsed.laps]
    assert all(m.unit == parsed.units["lap_time"] for m in lap_ms)
    assert [m.metadata["damages"] for m in lap_ms] == [lap.damages for lap in parsed.laps]

    # One top_speed per run: the parser's km/h value, with the raw m/s value and unit kept.
    assert len(top_ms) == 1
    top = top_ms[0]
    assert top.value == parsed.top_speed
    assert top.unit == parsed.units["top_speed"]
    assert top.raw_value == max(lap.top_speed for lap in parsed.laps)
    assert top.raw_unit == parsed.top_speed_source_unit
    assert len(response.measurements) == laps + 1


@settings(max_examples=60, deadline=None)
@given(session=_sessions())
def test_event_flags_are_preserved_never_dropped(session) -> None:
    """Property 8."""
    response, parsed = _run(session)
    lap_ms = {m.metadata["lap"]: m for m in response.measurements if m.metric == "lap_time"}
    # Every lap is still measured, including those with events.
    assert set(lap_ms) == {lap.lap for lap in parsed.laps}
    run_events: set[str] = set()
    for lap in parsed.laps:
        flagged = lap.damages is not None and lap.damages > 0
        assert ("damage" in lap.events) == flagged
        assert tuple(lap_ms[lap.lap].metadata["events"]) == lap.events
        assert lap_ms[lap.lap].value == lap.time_s
        run_events.update(lap.events)
    top = next(m for m in response.measurements if m.metric == "top_speed")
    assert set(top.metadata["events"]) == run_events
