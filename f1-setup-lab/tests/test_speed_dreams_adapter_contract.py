"""Task 12.8: adapter contract tests for SpeedDreamsAdapter on the FakeRunner.

Modelled on ``skeleton/packages/trialforge-core/tests/contracts/test_adapter_contract.py``. No Speed Dreams
installation, no display and no network: the datadir is built in ``tmp_path`` from the measured fixtures, the
FakeRunner writes the result file, and sockets and subprocess creation are blocked for every test.

Requirements 3.1, 3.2, 3.4, 3.5, 3.7, 3.12, 8.10, 11.1, 11.2.
"""

from __future__ import annotations

import ast
import asyncio
import shutil
import socket
import subprocess
from pathlib import Path

import pytest
from trialforge import (
    AdapterError,
    AdapterRegistry,
    ExecutionContext,
    ExecutionPolicy,
    ExperimentAdapter,
    ExperimentService,
    ExperimentSpec,
    Factor,
    MeasurementDefinition,
    Objective,
    RunStatus,
)

from f1lab.adapters.speed_dreams.factor_mapping import FactorMapping
from f1lab.adapters.speed_dreams.result_parser import LAP_TIME_UNIT, TOP_SPEED_UNIT
from f1lab.adapters.speed_dreams.runner import FakeRunner
from f1lab.adapters.speed_dreams_adapter import SpeedDreamsAdapter, SpeedDreamsError, simulation_seed
from f1lab.adapters.vehicle_model import BASELINE, stint

TESTS = Path(__file__).parent
FIXTURES = TESTS / "fixtures" / "speed_dreams"
REPO = TESTS.parents[1]
ADAPTER_SOURCE = REPO / "f1-setup-lab" / "backend" / "f1lab" / "adapters" / "speed_dreams_adapter.py"
CAR, TRACK, AI = "sc-cavallo-360", "jarama", "simplix"
VALID = {"tyre_pressure_psi": 30.0, "suspension": 40.0}
OUT_OF_RANGE = {"tyre_pressure_psi": 99.0, "suspension": 40.0}
UNMAPPED = {"front_wing": 10.0}  # sc-cavallo-360 has no wing angle: an Unmapped_Factor
_REAL_POPEN = subprocess.Popen
SOURCE_UNITS = {"lap_time": LAP_TIME_UNIT, "top_speed": TOP_SPEED_UNIT}


# ---------------------------------------------------------------- helpers (shared by nothing else)
def make_datadir(root: Path) -> Path:
    """A minimal Speed Dreams datadir filled from the measured fixtures; no installation needed."""
    data = root / "sd-data"
    model = data / "cars" / "models" / CAR
    model.mkdir(parents=True)
    shutil.copy(FIXTURES / f"setup_{CAR}.xml", model / f"{CAR}.xml")
    (data / "cars" / "categories").mkdir(parents=True)
    shutil.copy(FIXTURES / "category_Supercars.xml", data / "cars" / "categories" / "Supercars.xml")
    (data / "drivers" / AI).mkdir(parents=True)
    (data / "tracks" / "circuit" / TRACK).mkdir(parents=True)
    (data / "config" / "raceman").mkdir(parents=True)
    shutil.copy(FIXTURES / "session_config_practice.xml", data / "config" / "raceman" / "practice.xml")
    return data


def make_adapter(root: Path, runner: FakeRunner | None = None, *, name: str = "speed-dreams-sim", **kw) -> SpeedDreamsAdapter:
    kw.setdefault("max_concurrency", 2)
    return SpeedDreamsAdapter(
        name,
        runner=runner or FakeRunner(),
        factor_mapping=FactorMapping(make_datadir(root) if not (root / "sd-data").exists() else root / "sd-data"),
        runs_root=root / "runs",
        car=CAR,
        track=TRACK,
        laps=3,
        ai_driver=AI,
        version="2.4.2",
        **kw,
    )


def ctx(run_id: str = "run-1", config: dict | None = None, **kw) -> ExecutionContext:
    return ExecutionContext(experiment_id="e", run_id=run_id, configuration=config or VALID, **kw)


def values(resp) -> list[tuple[str, float]]:
    return [(m.metric, m.value) for m in resp.measurements]


class CountingRunner(FakeRunner):
    """FakeRunner that records how many runs are inside ``wait`` at once."""

    def __init__(self, **kw) -> None:
        super().__init__(**kw)
        self.active = 0
        self.peak = 0

    async def wait(self, handle):
        self.active += 1
        self.peak = max(self.peak, self.active)
        try:
            return await super().wait(handle)
        finally:
            self.active -= 1


@pytest.fixture(autouse=True)
def no_network_no_process(monkeypatch):
    """Requirement 11.1: nothing in these tests may open a socket or start a real process."""

    def blocked(*_a, **_k):
        raise AssertionError("network or subprocess use is not allowed in the adapter contract tests")

    monkeypatch.setattr(socket.socket, "connect", blocked)
    monkeypatch.setattr(socket, "create_connection", blocked)
    monkeypatch.setattr(asyncio, "create_subprocess_exec", blocked)
    monkeypatch.setattr(subprocess, "Popen", blocked)


@pytest.fixture
def adapter(tmp_path):
    return make_adapter(tmp_path)


# ---------------------------------------------------------------- protocol and metadata
def test_satisfies_protocol_and_declares_metadata_and_capabilities(adapter):
    a = adapter
    assert isinstance(a, ExperimentAdapter)
    md, caps = a.metadata, a.capabilities
    assert md.name == "speed-dreams-sim" and md.version and md.domain == "motorsport setup"
    assert md.synthetic is False and "synthetic" not in md.tags
    assert md.description == "Speed Dreams racing simulator (open source, not Formula 1)"
    assert caps.immediate_execution and caps.concurrent and caps.max_concurrency >= 1
    assert caps.idempotent and caps.retryable and caps.cancellation
    for hook in ("execute_run", "status", "shutdown"):
        assert callable(getattr(a, hook))
    reg = AdapterRegistry()
    reg.register(a)
    assert "speed-dreams-sim" in reg and reg.get("speed-dreams-sim") is a


def test_default_max_concurrency_is_at_most_four(tmp_path):
    a = make_adapter(tmp_path, max_concurrency=None)
    assert 1 <= a.capabilities.max_concurrency <= 4


def test_duplicate_registry_name_is_rejected_unless_replacing(tmp_path):
    reg = AdapterRegistry()
    first = make_adapter(tmp_path / "a")
    second = make_adapter(tmp_path / "b")
    reg.register(first)
    with pytest.raises(ValueError, match="already registered"):
        reg.register(second)
    assert reg.get("speed-dreams-sim") is first
    reg.register(second, replace=True)
    assert reg.get("speed-dreams-sim") is second


# ---------------------------------------------------------------- validate
async def test_validate_accepts_valid_and_rejects_invalid_configuration(adapter, tmp_path):
    await adapter.validate(VALID)
    with pytest.raises(AdapterError, match="tyre_pressure_psi"):
        await adapter.validate(OUT_OF_RANGE)
    with pytest.raises(AdapterError, match="front_wing"):
        await adapter.validate({**VALID, **UNMAPPED})
    with pytest.raises(AdapterError, match="bogus"):
        await adapter.validate({**VALID, "bogus": 1.0})
    assert not (tmp_path / "runs").exists()  # validation never creates a Run_Directory


async def test_validate_names_every_missing_item_and_is_not_retryable(tmp_path):
    a = make_adapter(tmp_path)
    shutil.rmtree(tmp_path / "sd-data" / "drivers" / AI)
    shutil.rmtree(tmp_path / "sd-data" / "tracks" / "circuit" / TRACK)
    with pytest.raises(SpeedDreamsError, match=rf"track '{TRACK}'.*AI driver '{AI}'") as exc:
        await a.validate(VALID)
    assert exc.value.retryable is False
    assert not (tmp_path / "runs").exists()


async def test_invalid_configuration_never_starts_a_process(tmp_path):
    runner = FakeRunner()
    a = make_adapter(tmp_path, runner)
    with pytest.raises(AdapterError):
        await a.execute_run(ctx(config=OUT_OF_RANGE))
    assert runner.started == [] and not (tmp_path / "runs").exists()


# ---------------------------------------------------------------- execution, units, source
async def test_execute_run_returns_standard_measurements_with_units_and_source(adapter):
    resp = await adapter.execute_run(ctx(metadata={"requested_metrics": ["lap_time", "top_speed"]}))
    assert resp.completed and resp.measurements
    by_metric: dict[str, list] = {}
    for m in resp.measurements:
        by_metric.setdefault(m.metric, []).append(m)
    assert set(by_metric) == {"lap_time", "top_speed"}
    assert len(by_metric["lap_time"]) == 3 and len(by_metric["top_speed"]) == 1  # one lap_time per lap
    for metric, ms in by_metric.items():
        for m in ms:
            assert m.unit == SOURCE_UNITS[metric] and m.run_id == "run-1" and isinstance(m.value, float)
            assert m.source == "speed-dreams 2.4.2"
            assert m.metadata["synthetic"] is False  # real simulator output is never labelled synthetic
    assert all(m.value > 0 for m in by_metric["lap_time"])
    top = by_metric["top_speed"][0]
    assert top.raw_unit == "m/s" and top.unit == "km/h" and top.value == pytest.approx(top.raw_value * 3.6)
    md = resp.metadata
    assert md["synthetic"] is False and md["version"] == "2.4.2" and md["car"] == CAR and md["track"] == TRACK
    assert Path(md["run_dir"]).is_dir() and md["simulation_seed"] == simulation_seed("run-1")


async def test_requested_metrics_filter_and_unfiltered_default(adapter):
    only = await adapter.execute_run(ctx("only", metadata={"requested_metrics": ["top_speed"]}))
    assert {m.metric for m in only.measurements} == {"top_speed"}
    everything = await adapter.execute_run(ctx("all"))
    assert {"lap_time", "top_speed"} <= {m.metric for m in everything.measurements}


async def test_each_run_gets_a_fresh_run_directory_outside_the_users_directory(adapter, tmp_path):
    d1 = Path((await adapter.execute_run(ctx("r1"))).metadata["run_dir"])
    d2 = Path((await adapter.execute_run(ctx("r2"))).metadata["run_dir"])
    assert d1 != d2 and d1.is_dir() and d2.is_dir()  # kept after the run
    assert tmp_path / "runs" in d1.parents
    assert Path.home().joinpath(".speed-dreams-2").resolve() not in d1.resolve().parents


# ---------------------------------------------------------------- determinism and idempotency
async def test_deterministic_idempotent_and_seed_depends_only_on_run_id(tmp_path):
    runner = FakeRunner()
    a = make_adapter(tmp_path / "x", runner)
    first = await a.execute_run(ctx())
    again = await a.execute_run(ctx())
    assert len(runner.started) == 1  # a repeated run_id starts no second process
    assert values(first) == values(again)
    assert first.metadata["run_dir"] == again.metadata["run_dir"]
    other = make_adapter(tmp_path / "y")  # a different instance, same run id and configuration
    assert values(await other.execute_run(ctx())) == values(first)
    assert first.metadata["simulation_seed"] == simulation_seed("run-1")
    assert simulation_seed("run-1") != simulation_seed("run-2")
    assert (await a.execute_run(ctx("run-2"))).metadata["simulation_seed"] == simulation_seed("run-2")


async def test_returned_response_is_a_copy_not_shared_state(adapter):
    first = await adapter.execute_run(ctx())
    first.measurements.clear()
    first.metadata["car"] = "tampered"
    again = await adapter.execute_run(ctx())
    assert again.measurements and again.metadata["car"] == CAR


# ---------------------------------------------------------------- concurrency
async def test_concurrent_execution_matches_sequential_and_shares_no_directory(tmp_path):
    ids = [f"r{i}" for i in range(6)]
    seq_adapter = make_adapter(tmp_path / "seq")
    seq = {i: values(await seq_adapter.execute_run(ctx(i))) for i in ids}
    par_adapter = make_adapter(tmp_path / "par")
    par = await asyncio.gather(*(par_adapter.execute_run(ctx(i)) for i in ids))
    assert {i: values(r) for i, r in zip(ids, par)} == seq
    assert len({r.metadata["run_dir"] for r in par}) == len(ids)


async def test_experiment_service_never_exceeds_the_declared_max_concurrency(tmp_path):
    runner = CountingRunner(delay_s=0.05)
    a = make_adapter(tmp_path, runner, max_concurrency=2)
    reg = AdapterRegistry()
    reg.register(a)
    spec = _spec(execution=ExecutionPolicy(max_concurrency=8), replicates=3)
    res = await ExperimentService(registry=reg).run(spec)
    assert all(r.status == RunStatus.COMPLETED for r in res.runs) and len(res.runs) >= 6
    assert runner.peak == 2  # reached the limit, never went above it


# ---------------------------------------------------------------- cancellation, timeout, failures
async def _wait_started(runner: FakeRunner) -> None:
    for _ in range(200):
        if runner.started:
            return
        await asyncio.sleep(0.01)
    raise AssertionError("the run never started")


async def test_cancel_interrupts_a_running_run_and_a_later_run_succeeds(tmp_path):
    runner = FakeRunner(delay_s=30)
    a = make_adapter(tmp_path, runner)
    task = asyncio.create_task(a.execute_run(ctx("c1")))
    await _wait_started(runner)
    assert (await a.status("c1")).state == "running"
    await a.cancel("c1")
    with pytest.raises(SpeedDreamsError, match="cancelled") as exc:
        await asyncio.wait_for(task, 5)
    assert exc.value.retryable is False
    assert (await a.status("c1")).state == "unknown"  # a cancelled run is not cached as completed
    runner.delay_s = 0
    assert (await a.execute_run(ctx("c1"))).completed
    await a.cancel("never-started")  # cancelling an unknown run is a no-op


async def test_cancelled_task_cancels_the_runner(tmp_path):
    runner = FakeRunner(delay_s=30)
    a = make_adapter(tmp_path, runner)
    task = asyncio.create_task(a.execute_run(ctx("c2")))
    await _wait_started(runner)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert runner._stop[runner.started[0].run_token].is_set()
    assert (await a.status("c2")).state == "unknown"


async def test_shutdown_cancels_every_active_run(tmp_path):
    runner = FakeRunner(delay_s=30)
    a = make_adapter(tmp_path, runner)
    tasks = [asyncio.create_task(a.execute_run(ctx(f"s{i}"))) for i in range(2)]
    while len(runner.started) < 2:
        await asyncio.sleep(0.01)
    await a.shutdown()
    for t in tasks:
        with pytest.raises(SpeedDreamsError, match="cancelled"):
            await asyncio.wait_for(t, 5)


async def test_timeout_raises_retryable_error_and_is_never_a_success(tmp_path):
    runner = FakeRunner(delay_s=5)
    a = make_adapter(tmp_path, runner, run_timeout_seconds=0.05)
    with pytest.raises(SpeedDreamsError, match="timed out after 0.05 seconds") as exc:
        await a.execute_run(ctx("t1"))
    assert exc.value.retryable is True
    assert (await a.status("t1")).state == "unknown"  # nothing cached


async def test_service_timeout_fails_the_run_and_stops_the_runner(tmp_path):
    runner = FakeRunner(delay_s=30)
    a = make_adapter(tmp_path, runner)
    reg = AdapterRegistry()
    reg.register(a)
    spec = _spec(execution=ExecutionPolicy(max_concurrency=2, run_timeout_seconds=0.1), replicates=1)
    res = await ExperimentService(registry=reg).run(spec)
    assert res.runs and all(r.status == RunStatus.FAILED and "timed out" in (r.error or "") for r in res.runs)
    assert all(runner._stop[h.run_token].is_set() for h in runner.started)


async def test_non_zero_exit_is_retryable_and_missing_result_is_not(tmp_path):
    bad_exit = make_adapter(tmp_path / "a", FakeRunner(crash=True, exit_code=3))
    with pytest.raises(SpeedDreamsError, match="exited with status 3") as exc:
        await bad_exit.execute_run(ctx())
    assert exc.value.retryable is True
    no_result = make_adapter(tmp_path / "b", FakeRunner(crash=True, exit_code=0))  # a failed session exits 0
    with pytest.raises(AdapterError) as exc2:
        await no_result.execute_run(ctx())
    assert getattr(exc2.value, "retryable", False) is False
    assert "result" in str(exc2.value).lower()


# ---------------------------------------------------------------- legacy path
async def test_legacy_prepare_execute_path_and_unsupported_operations(adapter):
    with pytest.raises(SpeedDreamsError, match="before prepare"):
        await adapter.execute(VALID)
    await adapter.prepare(ctx("legacy-1"))
    resp = await adapter.execute(VALID)
    assert resp.completed and {m.run_id for m in resp.measurements} == {"legacy-1"}
    with pytest.raises(AdapterError):
        await adapter.collect_result("legacy-1")  # immediate adapters have nothing to collect
    assert (await adapter.status("legacy-1")).state == "completed"
    assert (await adapter.status("h")).state == "unknown"


# ---------------------------------------------------------------- restart decides `resumable`
async def test_restart_loses_in_flight_state_so_resumable_is_false(tmp_path):
    runner = FakeRunner(delay_s=30)
    a = make_adapter(tmp_path, runner)
    task = asyncio.create_task(a.execute_run(ctx("rs1")))
    await _wait_started(runner)
    # simulated process death: a new adapter instance has no memory of the interrupted run
    reborn = make_adapter(tmp_path / "again", FakeRunner())
    assert (await reborn.status("rs1")).state == "unknown"
    with pytest.raises(AdapterError):
        await reborn.collect_result("rs1")
    assert reborn.capabilities.resumable is False  # status/collect_result cannot resume, so it must not claim to
    # recovery is a clean re-run: same run id => same values as an uninterrupted run
    again = await reborn.execute_run(ctx("rs1"))
    assert values(again) == values(await make_adapter(tmp_path / "ref").execute_run(ctx("rs1")))
    await a.cancel("rs1")
    with pytest.raises(SpeedDreamsError):
        await task


# ---------------------------------------------------------------- full experiment through the service
def _spec(*, execution: ExecutionPolicy | None = None, replicates: int = 2) -> ExperimentSpec:
    return ExperimentSpec(
        name="contract-speed-dreams",
        experiment_id="contract-sd",
        factors=[
            Factor(name="tyre_pressure_psi", factor_type="continuous", lower=25, upper=45),
            Factor(name="suspension", factor_type="continuous", lower=20, upper=80),
        ],
        objectives=[Objective(metric="lap_time", direction="minimize")],
        measurement_definitions=[
            MeasurementDefinition(metric="lap_time", unit=LAP_TIME_UNIT),
            MeasurementDefinition(metric="top_speed", unit=TOP_SPEED_UNIT),
        ],
        adapter_name="speed-dreams-sim",
        design_method="factorial",
        design_options={"continuous_levels": 2, "replicates": replicates},
        execution=execution or ExecutionPolicy(max_concurrency=2),
        run_budget=40,
        random_seed=2,
    )


async def test_full_experiment_through_the_service_with_registry(tmp_path):
    runner = FakeRunner()
    a = make_adapter(tmp_path, runner)
    reg = AdapterRegistry()
    reg.register(a)
    svc = ExperimentService(registry=reg)
    res = await svc.run(_spec())
    assert res.status.value == "completed" and res.runs and all(r.status == RunStatus.COMPLETED for r in res.runs)
    assert len(runner.started) == len(res.runs)  # exactly one process per run
    for r in res.runs:
        assert r.measurements and all(m.run_id == r.run_id for m in r.measurements)
        assert {m.source for m in r.measurements} == {"speed-dreams 2.4.2"}
        assert all(m.metadata["synthetic"] is False for m in r.measurements)
        assert {p.metric for p in r.processed_measurements} == {"lap_time", "top_speed"}
    an = svc.analyse(res)
    assert an.best_run_id
    rep = svc.report(res, an)
    assert rep.reproducibility["adapters"][0]["synthetic"] is False


# ---------------------------------------------------------------- architecture and isolation
def test_adapter_source_imports_only_from_the_top_level_of_trialforge():
    tree = ast.parse(ADAPTER_SOURCE.read_text(encoding="utf-8"))
    seen = False
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module and node.module.split(".")[0] == "trialforge":
            seen = True
            assert node.level == 0 and node.module == "trialforge", f"deep trialforge import: {node.module}"
        if isinstance(node, ast.Import):
            for alias in node.names:
                assert not alias.name.startswith("trialforge."), f"deep trialforge import: {alias.name}"
    assert seen


def test_skeleton_source_contains_no_speed_dreams_knowledge():
    files = [p for p in (REPO / "skeleton").rglob("*.py") if "/src/" in p.as_posix() and "/build/" not in p.as_posix()]
    assert files, "no skeleton source files found"
    needle = ("speed dreams", "speed_dreams", "speed-dreams", "speeddreams", "simplix")
    hits = [str(p) for p in files if any(n in p.read_text(encoding="utf-8").lower() for n in needle)]
    assert hits == []


def test_synthetic_adapter_output_is_identical_to_the_baseline(monkeypatch):
    from f1lab.adapters.sim_adapter import F1SimulatorAdapter

    async def run(adapter: F1SimulatorAdapter):
        return await adapter.execute_run(
            ExecutionContext(experiment_id="e", run_id="base-1", configuration=dict(BASELINE))
        )

    a, b = F1SimulatorAdapter("synthetic"), F1SimulatorAdapter("synthetic")
    r1, r2 = asyncio.run(run(a)), asyncio.run(run(b))
    assert [m.model_dump(exclude={"measurement_id"}) for m in r1.measurements] == [
        m.model_dump(exclude={"measurement_id"}) for m in r2.measurements
    ]
    expected = {(rec["lap"], k): round(rec[k], 4) for rec in stint(BASELINE, "base-1", 5, 0.03) for k in ("lap_time",)}
    got = {(m.metadata["lap"], m.metric): m.value for m in r1.measurements if m.metric == "lap_time"}
    assert got == expected
    assert r1.metadata["synthetic"] is True and all(m.metadata["synthetic"] is True for m in r1.measurements)
    # The mathematics is unchanged since the recorded baseline commit (baseline_results.json).
    import json

    commit = json.loads((TESTS / "fixtures" / "baseline_results.json").read_text(encoding="utf-8"))["base_commit"]
    rel = "f1-setup-lab/backend/f1lab/adapters/vehicle_model.py"
    monkeypatch.setattr(subprocess, "Popen", _REAL_POPEN)  # git is the only process this suite may start
    try:
        old = subprocess.run(["git", "show", f"{commit}:{rel}"], cwd=REPO, capture_output=True, check=True).stdout
    except (OSError, subprocess.CalledProcessError) as exc:
        pytest.skip(f"git history with baseline commit {commit} is not available: {exc}")
    assert (REPO / rel).read_bytes() == old
