"""Property 9 and adapter-level Properties 5 and 6, through ``SpeedDreamsAdapter`` with the FakeRunner.

**Validates: Requirements 4.5, 5.5, 5.7, 5.8**

Property 9: the Simulation_Seed is a pure function of ``run_id``: the same across calls, adapter instances and
whatever configuration, track, lap count or runs root changes.
Properties 5 and 6: ``validate`` rejects out-of-range and unmapped configurations (no Run_Directory, no process
started) and accepts values equal to a parameter's minimum or maximum.
"""

from __future__ import annotations

import asyncio
import tempfile
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from trialforge import AdapterError, ExecutionContext

from f1lab.adapters.speed_dreams.factor_mapping import (
    DISCOVERED_PARAMETER_SPECS,
    MAPPED_FACTOR_SPECS,
    FactorMapping,
    from_sim_unit,
)
from f1lab.adapters.speed_dreams.runner import FakeRunner
from f1lab.adapters.speed_dreams_adapter import SpeedDreamsAdapter, simulation_seed

CAR = "prop-car"
AI = "simplix"
TRACKS = ("jarama", "monza")
_WHEELS = ("Front Right Wheel", "Front Left Wheel", "Rear Right Wheel", "Rear Left Wheel")
_SUSP = ("Front Right Suspension", "Front Left Suspension", "Rear Right Suspension", "Rear Left Suspension")
_MODEL_XML = (
    '<?xml version="1.0"?>\n<params name="T" type="template">\n'
    '<section name="Car"><attstr name="category" val="Cat"/>'
    '<attnum name="mass" unit="kg" min="800" max="2500" val="1234.5"/></section>\n'
    + "".join(
        f'<section name="{w}"><attnum name="pressure" unit="kPa" min="{150 + i}" max="{400 - i}" val="203.5"/>'
        f'<attnum name="toe" unit="deg" min="-1" max="1" val="0.25"/>'
        f'<attnum name="ride height" unit="mm" min="{10 + i}" max="{90 - i}" val="33"/></section>\n'
        for i, w in enumerate(_WHEELS)
    )
    + "".join(
        f'<section name="{s}"><attnum name="spring" unit="N/m" val="40000"/>'
        f'<attnum name="bellcrank" min="0.5" max="2" val="1.1"/></section>\n'
        for s in _SUSP
    )
    + '<section name="Aerodynamics"><attnum name="Cx" min="0.1" max="1" val="0.3"/>'
    '<attnum name="front Clift" min="0" max="1" val="0.2"/></section>\n'
    + "</params>\n"
)
_CATEGORY_XML = (
    '<?xml version="1.0"?>\n<params name="Cat">\n'
    + "".join(f'<section name="{s}"><attnum name="spring" unit="kN/m" min="10" max="90" val="60"/></section>\n' for s in _SUSP)
    + "</params>\n"
)
_PRACTICE_XML = (
    '<?xml version="1.0"?>\n<params name="Practice">\n'
    '<section name="Tracks"><section name="1"><attstr name="name" val="x"/><attstr name="category" val="x"/></section></section>\n'
    '<section name="Practice"><attnum name="laps" val="1"/></section>\n'
    '<section name="Drivers"><section name="1"><attstr name="module" val="x"/><attnum name="idx" val="0"/></section></section>\n'
    "</params>\n"
)
_UNMAPPED = ("front_wing", "rear_wing")  # the fixture car has no wing attributes
_SPECS = {s.name: s for s in (*DISCOVERED_PARAMETER_SPECS, *MAPPED_FACTOR_SPECS)}


def _install(root: Path) -> FactorMapping:
    """A minimal Speed Dreams data directory: one car, two tracks, one robot and the stock practice template."""
    data = root / "data"
    model = data / "cars" / "models" / CAR
    model.mkdir(parents=True)
    (model / f"{CAR}.xml").write_text(_MODEL_XML, encoding="utf-8")
    (data / "cars" / "categories").mkdir(parents=True)
    (data / "cars" / "categories" / "Cat.xml").write_text(_CATEGORY_XML, encoding="utf-8")
    for t in TRACKS:
        (data / "tracks" / "road" / t).mkdir(parents=True)
    (data / "drivers" / AI).mkdir(parents=True)
    (data / "config" / "raceman").mkdir(parents=True)
    (data / "config" / "raceman" / "practice.xml").write_text(_PRACTICE_XML, encoding="utf-8")
    return FactorMapping(data)


def _adapter(root: Path, mapping: FactorMapping, runner: FakeRunner, *, name="sd", track="jarama", laps=1, runs="runs"):
    return SpeedDreamsAdapter(
        name, runner=runner, factor_mapping=mapping, runs_root=root / runs,
        car=CAR, track=track, laps=laps, ai_driver=AI, version="2.4",
    )  # fmt: skip


def _snapshot(root: Path) -> dict[str, bytes | None]:
    return {str(p.relative_to(root)): (p.read_bytes() if p.is_file() else None) for p in sorted(root.rglob("*"))}


def _bounds(refs: dict, name: str) -> tuple[float, float]:
    ref, spec = refs[name], _SPECS[name]
    lo, hi = from_sim_unit(ref.min, spec.app_unit, ref.unit), from_sim_unit(ref.max, spec.app_unit, ref.unit)
    return min(lo, hi), max(lo, hi)


_run_ids = st.from_regex(r"[A-Za-z0-9][A-Za-z0-9._-]{0,30}", fullmatch=True)


# -- Property 9 ----------------------------------------------------------------------------
@settings(max_examples=100, deadline=None)
@given(run_id=st.text(max_size=60))
def test_seed_is_a_pure_function_of_run_id(run_id: str) -> None:
    seed = simulation_seed(run_id)
    assert seed == simulation_seed(run_id)
    assert isinstance(seed, int) and 0 <= seed < 2**32


@settings(max_examples=25, deadline=None)
@given(
    run_id=_run_ids,
    track_a=st.sampled_from(TRACKS), track_b=st.sampled_from(TRACKS),
    laps_a=st.integers(1, 4), laps_b=st.integers(1, 4),
    pressure=st.floats(22.5, 57.0),
)  # fmt: skip
def test_executed_seed_ignores_everything_but_run_id(run_id, track_a, track_b, laps_a, laps_b, pressure) -> None:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        mapping = _install(root)
        a = _adapter(root, mapping, FakeRunner(), name="a", track=track_a, laps=laps_a, runs="runs-a")
        b = _adapter(root, mapping, FakeRunner(laps=2), name="b", track=track_b, laps=laps_b, runs="runs-b")

        async def go():
            ra = await a.execute_run(ExecutionContext(experiment_id="e1", run_id=run_id, configuration={}))
            rb = await b.execute_run(
                ExecutionContext(experiment_id="e2", run_id=run_id, configuration={"tyre_pressure_psi": pressure}, random_seed=7)
            )
            return ra, rb

        ra, rb = asyncio.run(go())
        expected = simulation_seed(run_id)
        assert ra.metadata["simulation_seed"] == rb.metadata["simulation_seed"] == expected


# -- Properties 5 and 6 through validate ---------------------------------------------------
@settings(max_examples=60, deadline=None)
@given(data=st.data())
def test_validate_rejects_out_of_range_and_unmapped_without_side_effects(data) -> None:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        mapping = _install(root)
        runner = FakeRunner()
        adapter = _adapter(root, mapping, runner)
        refs = {**mapping.discovered_parameters(CAR), **mapping.mapped_factors(CAR)}

        config: dict[str, float] = {}
        offenders: dict[str, float] = {}
        for name in data.draw(st.lists(st.sampled_from(sorted(refs)), unique=True, max_size=len(refs))):
            lo, hi = _bounds(refs, name)
            config[name] = lo + data.draw(st.floats(0.0, 1.0)) * (hi - lo)
            config[name] = min(max(config[name], lo), hi)
        for name in data.draw(st.lists(st.sampled_from(_UNMAPPED), unique=True, max_size=2)):
            config[name] = offenders[name] = data.draw(st.floats(-1e6, 1e6, allow_nan=False))
        for name in data.draw(st.lists(st.from_regex(r"unknown_[a-z]{1,8}", fullmatch=True), unique=True, max_size=2)):
            config[name] = offenders[name] = data.draw(st.floats(-1e6, 1e6, allow_nan=False))
        for name in data.draw(st.lists(st.sampled_from(sorted(refs)), unique=True, max_size=3)):
            lo, hi = _bounds(refs, name)
            margin = max(hi - lo, 1.0) * data.draw(st.floats(1e-2, 10.0))
            config[name] = offenders[name] = hi + margin if data.draw(st.booleans()) else lo - margin
        if not offenders:
            name = data.draw(st.sampled_from(sorted(refs)))
            config[name] = offenders[name] = _bounds(refs, name)[1] + 1000.0

        before = _snapshot(root)
        with pytest.raises(AdapterError) as exc:
            asyncio.run(adapter.validate(config))
        message = str(exc.value)
        for name, value in offenders.items():
            assert name in message and str(value) in message, (name, value, message)
        assert not (root / "runs").exists()  # no Run_Directory
        assert runner.started == []  # no process
        assert _snapshot(root) == before  # no Setup_File changed


@settings(max_examples=60, deadline=None)
@given(data=st.data())
def test_validate_accepts_boundary_values(data) -> None:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        mapping = _install(root)
        runner = FakeRunner()
        adapter = _adapter(root, mapping, runner)
        refs = {k: v for k, v in {**mapping.discovered_parameters(CAR), **mapping.mapped_factors(CAR)}.items()
                if _SPECS[k].experimental}
        names = data.draw(st.lists(st.sampled_from(sorted(refs)), unique=True, min_size=1, max_size=len(refs)))
        config = {n: _bounds(refs, n)[data.draw(st.integers(0, 1))] for n in names}
        asyncio.run(adapter.validate(config))  # must not raise
        assert not (root / "runs").exists() and runner.started == []
