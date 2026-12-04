"""Properties 3 and 4 of the Speed Dreams adapter, driven through the FakeRunner.

Property 3: Idempotent execution with no duplicate process.
Property 4: Concurrent runs share no mutable state.

**Validates: Requirements 3.8, 3.9, 4.2**

No installation, display or network is used. The data tree is built in a temporary directory per example.
"""

from __future__ import annotations

import asyncio
import tempfile
from pathlib import Path

from hypothesis import given, settings
from hypothesis import strategies as st
from trialforge import ExecutionContext

from f1lab.adapters.speed_dreams.factor_mapping import FactorMapping
from f1lab.adapters.speed_dreams.runner import FakeRunner
from f1lab.adapters.speed_dreams_adapter import SpeedDreamsAdapter

CAR = "prop-car"
TRACK = "jarama"
DRIVER = "simplix"
LAPS = 2

_MODEL_XML = (
    '<?xml version="1.0"?>\n<params name="T" type="template">\n'
    '<section name="Aerodynamics"><attnum name="front Clift" min="0" max="1" val="0.2"/>'
    '<attnum name="rear Clift" min="0" max="1" val="0.3"/></section>\n'
    '<section name="Brake System"><attnum name="front-rear brake repartition" min="0" max="1" val="0.5"/></section>\n'
    "</params>\n"
)
_RACEMAN_XML = (
    '<?xml version="1.0"?>\n<params name="Practice">\n'
    '<section name="Tracks"><section name="1"><attstr name="name" val="x"/><attstr name="category" val="y"/></section></section>\n'
    '<section name="Practice"><attnum name="laps" val="1"/></section>\n'
    '<section name="Drivers"><section name="1"><attstr name="module" val="z"/><attnum name="idx" val="9"/></section></section>\n'
    "</params>\n"
)

_run_ids = st.lists(st.from_regex(r"[a-z][a-z0-9-]{0,10}", fullmatch=True), min_size=1, max_size=5, unique=True)
_values = st.floats(0.0, 1.0, allow_nan=False)
_configs = st.fixed_dictionaries({"brake_balance": _values})  # front/rear Clift are fixed properties: never valid factors


def _build(root: Path) -> SpeedDreamsAdapter:
    data = root / "data"
    model = data / "cars" / "models" / CAR
    model.mkdir(parents=True)
    (model / f"{CAR}.xml").write_text(_MODEL_XML, encoding="utf-8")
    (data / "tracks" / "circuit" / TRACK).mkdir(parents=True)
    (data / "drivers" / DRIVER).mkdir(parents=True)
    (data / "config" / "raceman").mkdir(parents=True)
    (data / "config" / "raceman" / "practice.xml").write_text(_RACEMAN_XML, encoding="utf-8")
    return SpeedDreamsAdapter(
        "sd-test",
        runner=FakeRunner(),
        factor_mapping=FactorMapping(data),
        runs_root=root / "runs",
        car=CAR,
        track=TRACK,
        laps=LAPS,
        ai_driver=DRIVER,
        version="test",
    )


def _ctx(run_id: str, config: dict[str, float]) -> ExecutionContext:
    return ExecutionContext(experiment_id="exp-1", run_id=run_id, configuration=dict(config))


@settings(max_examples=40, deadline=None)
@given(run_id=st.from_regex(r"[a-z][a-z0-9-]{0,10}", fullmatch=True), config=_configs, concurrent=st.booleans())
def test_property_3_repeated_run_id_returns_equal_result_and_starts_one_process(run_id, config, concurrent) -> None:
    """Property 3: two calls with one run_id give equal responses and the Runner's ``start`` runs once."""

    async def scenario(adapter: SpeedDreamsAdapter):
        if concurrent:
            return await asyncio.gather(adapter.execute_run(_ctx(run_id, config)), adapter.execute_run(_ctx(run_id, config)))
        return [await adapter.execute_run(_ctx(run_id, config)), await adapter.execute_run(_ctx(run_id, config))]

    with tempfile.TemporaryDirectory() as tmp:
        adapter = _build(Path(tmp))
        first, second = asyncio.run(scenario(adapter))
        assert first == second
        assert first.completed and first.measurements
        assert len(adapter.runner.started) == 1


@settings(max_examples=40, deadline=None)
@given(run_ids=_run_ids, data=st.data())
def test_property_4_concurrent_runs_share_no_mutable_state(run_ids, data) -> None:
    """Property 4: each concurrent call returns only its own measurements and uses only its own Run_Directory."""
    configs = {rid: data.draw(_configs) for rid in run_ids}

    async def scenario(adapter: SpeedDreamsAdapter):
        return await asyncio.gather(*(adapter.execute_run(_ctx(rid, configs[rid])) for rid in run_ids))

    with tempfile.TemporaryDirectory() as tmp:
        adapter = _build(Path(tmp))
        responses = asyncio.run(scenario(adapter))
        run_dirs = [Path(r.metadata["run_dir"]) for r in responses]

        assert len(set(run_dirs)) == len(run_ids)
        assert len(adapter.runner.started) == len(run_ids)
        assert {h.run_dir for h in adapter.runner.started} == set(run_dirs)

        for rid, response, run_dir in zip(run_ids, responses, run_dirs, strict=True):
            assert response.measurements
            assert {m.run_id for m in response.measurements} == {rid}
            assert run_dir.name == rid and run_dir.parent == adapter.runs_root / "exp-1"
            # The run's private car file holds this run's configuration and no other run's.
            car_file = run_dir / "datadir" / "cars" / "models" / CAR / f"{CAR}.xml"
            written = adapter.mapping.read_setup_file(CAR, car_file, factors=("brake_balance",))
            assert written == configs[rid]
            # The result file was produced inside the run's own directory.
            assert list((run_dir / "localdir" / "results").rglob("results-*.xml"))
        # The installation's own car file is never written.
        original = adapter.mapping.setup_path(CAR).read_text(encoding="utf-8")
        assert original == _MODEL_XML
