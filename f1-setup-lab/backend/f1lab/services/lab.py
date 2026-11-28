"""LabService: the F1 workflow on top of the TRIALFORGE SDK.

The SDK does all experiment work (design, execution, measurements, statistics, optimisation, persistence, reports);
this class only maps the application's concepts (setup factors, stability limit, telemetry) onto SDK objects.
"""

from __future__ import annotations

import asyncio
import csv
import io
import logging
import math
import os
import uuid
from pathlib import Path
from typing import Any

from trialforge import (
    AdapterRegistry,
    Constraint,
    ExecutionPolicy,
    ExperimentResult,
    ExperimentService,
    ExperimentSpec,
    ExperimentStatus,
    Factor,
    LocalBackgroundRunner,
    MeasurementDefinition,
    Objective,
    ReportEngine,
    RunStatus,
)

from db.config import resolve_db_url, sqlite_file_path
from db.models.common import APP_F1
from db.scoped import ScopedExperimentRepository
from f1lab.adapters.sim_adapter import F1SimulatorAdapter
from f1lab.adapters.speed_dreams.factor_mapping import (
    DISCOVERED_PARAMETER_SPECS,
    MAPPED_FACTOR_SPECS,
    FactorMapping,
    from_sim_unit,
)
from f1lab.adapters.speed_dreams.result_parser import LAP_TIME_UNIT, TOP_SPEED_UNIT
from f1lab.adapters.speed_dreams.runner import RealRunner, Runner
from f1lab.adapters.speed_dreams.status import SimulatorStatus, SimulatorStatusProbe
from f1lab.adapters.speed_dreams_adapter import DEFAULT_RUN_TIMEOUT_S, SpeedDreamsAdapter
from f1lab.adapters.vehicle_model import BASELINE, FACTORS, METRIC_UNITS
from f1lab.api.schemas import ExperimentRequest
from f1lab.provenance import SD_FACTOR_LABELS, label_for, notice_for
from f1lab.services import narrative, report_html

ADAPTER_PREFIX = "f1-sim/"
ENV_MAX_EXPERIMENT_SECONDS = "SPEED_DREAMS_MAX_EXPERIMENT_SECONDS"
ENV_DATADIR = "SPEED_DREAMS_DATADIR"
DEFAULT_MAX_EXPERIMENT_SECONDS = 3600  # design decision 4: a setting, set from the Discovery measurement of per-run duration
SPEED_DREAMS_MODE = "speed_dreams"
STARTUP_PROBE_SECONDS = 5.0  # Requirement 9.3: the background check delays startup by at most this long
_SD_APP_UNITS = {s.name: s.app_unit for s in (*MAPPED_FACTOR_SPECS, *DISCOVERED_PARAMETER_SPECS)}
log = logging.getLogger("f1lab.lab")
GENERATORS = {4: ["D=ABC"], 3: ["C=AB"]}  # half fractions of the enabled factors (resolution IV and III)


def mode_of(spec: ExperimentSpec) -> str:
    return spec.metadata.get("mode", "synthetic")


# Which design settings each method uses. Anything else the user typed is ignored by the SDK designer and is reported as such.
DESIGN_CONTROLS: dict[str, tuple[str, ...]] = {
    "factorial": ("replicates",), "ofat": ("replicates",), "fractional_factorial": ("replicates", "center_points"),
    "central_composite": ("center_points",), "box_behnken": ("center_points",), "random": ("n_runs",),
}  # fmt: skip


class NotFound(KeyError):
    pass


class Conflict(RuntimeError):
    pass


def per_run_seconds(laps: int) -> int:
    """Measured session duration of one Speed Dreams run (design: ``ceil(2 + 0.30 x laps)`` seconds)."""
    return math.ceil(2 + 0.30 * laps)


def max_run_budget(laps: int, max_experiment_seconds: float = DEFAULT_MAX_EXPERIMENT_SECONDS) -> int:
    """The largest N whose total duration (N sequential runs) fits the maximum experiment duration (Requirement 10.6)."""
    return int(max_experiment_seconds // per_run_seconds(laps))


def estimated_minutes(runs: int, laps: int) -> int:
    """Estimated total run time in minutes, rounded up (Requirement 10.8)."""
    return math.ceil(runs * per_run_seconds(laps) / 60)


def validate_run_budget(run_budget: Any, laps: int, max_experiment_seconds: float = DEFAULT_MAX_EXPERIMENT_SECONDS) -> int:
    """Return ``run_budget`` when it is a whole number in 1..max; otherwise raise ``ValueError`` stating the range (Requirement 10.7)."""
    upper = max_run_budget(laps, max_experiment_seconds)
    if isinstance(run_budget, bool) or not isinstance(run_budget, int) or not 1 <= run_budget <= upper:
        raise ValueError(
            f"run_budget must be a whole number from 1 to {upper} for {laps} laps "
            f"(maximum experiment duration {int(max_experiment_seconds)} s, {per_run_seconds(laps)} s per run); got {run_budget!r}"
        )
    return run_budget


def measurement_definitions(mode: str = "synthetic") -> list[MeasurementDefinition]:
    if mode == SPEED_DREAMS_MODE:  # Derivable_Metrics only: never an estimated or zero-filled metric (Requirement 6.6)
        return [
            MeasurementDefinition(metric="lap_time", unit=LAP_TIME_UNIT, required=True),
            MeasurementDefinition(metric="top_speed", unit=TOP_SPEED_UNIT, required=False),
        ]
    defs = [MeasurementDefinition(metric=m, unit=u, required=m not in ("top_speed", "tyre_degradation")) for m, u in METRIC_UNITS.items()]
    return defs


class LabService:
    """Owns the SDK service, the per-experiment adapters and the background runner."""

    def __init__(
        self,
        db_path: str | None = None,
        data_dir: str | None = None,
        *,
        speed_dreams_runner: Runner | None = None,
        speed_dreams_datadir: str | os.PathLike[str] | None = None,
        speed_dreams_executable: str | None = None,
        max_experiment_seconds: float | None = None,
    ) -> None:
        """``db_path`` is for tests only; production always uses the root database (``TRIALFORGE_DB`` / ``data/trialforge.db``).

        ``speed_dreams_runner`` is the Runner shared by every Speed Dreams experiment (``RealRunner`` in production, ``FakeRunner`` in tests).
        """
        url = resolve_db_url(db_path)
        file = sqlite_file_path(url)
        self.data_dir = Path(data_dir) if data_dir else (file.parent if file else Path("data"))
        self.registry = AdapterRegistry()
        self.repo = ScopedExperimentRepository(APP_F1, url)
        self.svc = ExperimentService(registry=self.registry, repository=self.repo)
        self.runner = LocalBackgroundRunner(self.svc)
        env_datadir = os.environ.get(ENV_DATADIR, "").strip()
        self.speed_dreams_datadir = Path(speed_dreams_datadir) if speed_dreams_datadir else (Path(env_datadir) if env_datadir else None)
        self.speed_dreams_runner: Runner = speed_dreams_runner or RealRunner(speed_dreams_executable, datadir=self.speed_dreams_datadir)
        self.status_probe = SimulatorStatusProbe(speed_dreams_executable, datadir=self.speed_dreams_datadir)
        self.simulator_status: SimulatorStatus | None = None  # cached last probe result (Requirements 9.2, 9.3, 9.4)
        self._probe_task: asyncio.Task | None = None
        self._sd_adapters: list[SpeedDreamsAdapter] = []
        env_max = os.environ.get(ENV_MAX_EXPERIMENT_SECONDS, "").strip()
        self.max_experiment_seconds: float = (
            max_experiment_seconds if max_experiment_seconds is not None else (float(env_max) if env_max else DEFAULT_MAX_EXPERIMENT_SECONDS)
        )

    # ------------------------------------------------------------------ lifecycle
    async def startup(self) -> list[dict]:
        """Probe the simulator (bounded to 5 s), re-register adapters for stored experiments, recover interrupted runs.

        Requirements 9.3 (background check, at most 5 s of startup delay), 10.4 (``recover()`` well within 30 s of start),
        10.5 (a run that cannot be recovered is marked failed; the others continue).
        """
        self._probe_task = asyncio.create_task(self._probe_and_cache())
        await asyncio.wait({self._probe_task}, timeout=STARTUP_PROBE_SECONDS)  # keeps running in the background if slower
        for exp_id in self.repo.list_ids():
            try:
                self._register_adapter(self.repo.get_spec(exp_id))
            except Exception as exc:  # noqa: BLE001  recover() then fails that experiment's runs with a reason
                log.warning("could not register the adapter of experiment %s: %s", exp_id, exc)
        actions: list[dict] = []
        for exp_id in self.repo.list_ids():
            try:
                actions.extend(await self.svc.recover(exp_id))
            except Exception as exc:  # noqa: BLE001  one experiment must not stop the others
                log.exception("recovery of experiment %s failed", exp_id)
                actions.append({"experiment_id": exp_id, "run_id": None, "action": "fail", "reason": f"recovery failed: {exc}"})
        for exp_id in {a["experiment_id"] for a in actions if a["action"] == "retry"}:
            self.runner.submit(exp_id)  # re-queued runs are executed again, once, from the start
        return actions

    async def _probe_and_cache(self, timeout_s: float = STARTUP_PROBE_SECONDS) -> SimulatorStatus:
        status = await asyncio.to_thread(self.status_probe.check, timeout_s)
        self.simulator_status = status
        for adapter in self._sd_adapters:
            adapter.sim_status = status
        return status

    async def check_simulator_status(self) -> SimulatorStatus:
        """Re-run the probe on demand (Requirement 9.2); caches and returns the result. Starts no Speed Dreams session."""
        return await self._probe_and_cache()

    INSTALL_INSTRUCTIONS = "f1-setup-lab/README.md"

    def simulator_status_view(self, status: SimulatorStatus | None = None) -> dict[str, Any]:
        """JSON view of a Simulator_Status (Requirements 9.1, 9.5, 9.6, 9.7). Failure: one reason, empty lists, install pointer."""
        st = status if status is not None else self.simulator_status
        if st is None:
            return {"checked": False, "installed": False, "version": None, "executable_path": None, "checked_at": None,
                    "reason": "not checked yet", "cars": [], "tracks": [], "ai_drivers": [], "session_types": [],
                    "install_instructions": self.INSTALL_INSTRUCTIONS}  # fmt: skip
        ok = st.installed
        return {
            "checked": True, "installed": ok, "version": st.version, "executable_path": st.executable_path,
            "checked_at": st.checked_at_iso, "reason": st.reason,
            "cars": list(st.cars) if ok else [], "tracks": list(st.tracks) if ok else [],
            "ai_drivers": list(st.ai_drivers) if ok else [], "session_types": self._session_types() if ok else [],
            "install_instructions": self.INSTALL_INSTRUCTIONS,
        }  # fmt: skip

    def _session_types(self) -> list[str]:
        """Race manager names offered by the installation (``config/raceman/<name>.xml``); empty when unreadable."""
        try:
            return sorted(p.stem for p in (self._resolve_speed_dreams_datadir() / "config" / "raceman").glob("*.xml"))
        except (OSError, ValueError):
            return []

    def session_options(self) -> dict[str, list[str]]:
        view = self.simulator_status_view()
        return {k: view[k] for k in ("cars", "tracks", "ai_drivers", "session_types")}

    def car_factors(self, car: str) -> dict[str, Any]:
        """The Mapped_Factors and Discovered_Parameters of ``car`` with their real ranges, in app units (Requirement 5.4, 5.6).

        Read-only: reads the car's Setup_File under the Speed Dreams data directory; raises ValueError when the
        installation or the car is unavailable."""
        fm = FactorMapping(self._resolve_speed_dreams_datadir())

        def entry(ref, name: str) -> dict[str, Any]:
            lo, hi = (from_sim_unit(v, _SD_APP_UNITS[name], ref.unit) for v in (ref.min, ref.max))
            return {"low": lo, "high": hi, "unit": _SD_APP_UNITS[name], "sim_unit": ref.unit,
                    "label": SD_FACTOR_LABELS.get(name, name), "parameter": f"{ref.section}/{ref.attribute}"}  # fmt: skip

        adjustable = lambda name, ref: from_sim_unit(ref.min, _SD_APP_UNITS[name], ref.unit) < from_sim_unit(ref.max, _SD_APP_UNITS[name], ref.unit)
        return {
            "car": car,
            "mapped": {name: entry(ref, name) for name, ref in fm.mapped_factors(car).items() if adjustable(name, ref)},
            "discovered": {name: entry(ref, name) for name, ref in fm.discovered_parameters(car).items() if adjustable(name, ref)},
        }  # fmt: skip

    def run_diagnostics(self, exp_id: str, run_id: str) -> dict[str, Any]:
        """Failure reason and captured output (last 50 lines of stdout and stderr) of the run's latest attempt directory."""
        res = self._result(exp_id)
        run = next((r for r in res.runs if r.run_id == run_id), None)
        if run is None:
            raise NotFound(run_id)
        base = self.data_dir / "speed-dreams-runs" / exp_id
        dirs = [p for p in (base.glob(f"{run_id}*") if base.is_dir() else []) if p.is_dir() and (p.name == run_id or p.name.startswith(f"{run_id}-attempt"))]
        latest = max(dirs, key=lambda p: p.stat().st_mtime_ns, default=None)

        def tail(name: str) -> list[str]:
            try:
                return (latest / name).read_text(encoding="utf-8", errors="replace").splitlines()[-50:] if latest else []
            except OSError:
                return []

        return {
            "run_id": run_id, "experiment_id": exp_id, "status": run.status.value, "attempts": run.attempts, "error": run.error,
            "run_directory": str(latest) if latest else None, "stdout_tail": tail("stdout.log"), "stderr_tail": tail("stderr.log"),
        }  # fmt: skip

    def cached_simulator_status(self) -> SimulatorStatus | None:
        """The last probe result without running a probe (``None`` until the first check completes)."""
        return self.simulator_status

    def _register_adapter(self, spec: ExperimentSpec) -> None:
        if spec.adapter_name and spec.adapter_name not in self.registry:
            if mode_of(spec) == SPEED_DREAMS_MODE:
                adapter = self._speed_dreams_adapter(spec)
                self.registry.register(adapter)
                self._sd_adapters.append(adapter)
                return
            cfg = spec.metadata.get("lab", {})
            self.registry.register(
                F1SimulatorAdapter(
                    spec.adapter_name,
                    latency_seconds=cfg.get("latency_seconds", 0.0),
                    fault_rate=cfg.get("fault_rate", 0.0),
                    stint_laps=cfg.get("stint_laps", 5),
                )  # fmt: skip
            )

    def _resolve_speed_dreams_datadir(self) -> Path:
        if self.speed_dreams_datadir is not None:
            return self.speed_dreams_datadir
        exe = self.status_probe.configured_path()
        found = self.status_probe._data_dir(exe) if exe else None
        if found is None:
            raise ValueError("the Speed Dreams data directory is not available; set SPEED_DREAMS_DATADIR or SPEED_DREAMS_BIN")
        return found

    def _speed_dreams_adapter(self, spec: ExperimentSpec) -> SpeedDreamsAdapter:
        md = spec.metadata
        return SpeedDreamsAdapter(
            spec.adapter_name or "",
            runner=self.speed_dreams_runner,
            factor_mapping=FactorMapping(self._resolve_speed_dreams_datadir()),
            runs_root=self.data_dir / "speed-dreams-runs",
            car=md["car"], track=md["track"], laps=md["laps"], ai_driver=md["ai_driver"],
            session_type=md.get("session_type", "practice"),
            status=self.simulator_status,
            run_timeout_seconds=DEFAULT_RUN_TIMEOUT_S,
        )  # fmt: skip

    async def shutdown(self) -> None:
        """Stop background runs, then every adapter (which terminates its Speed Dreams process tree, Requirement 7.5)."""
        task, self._probe_task = self._probe_task, None
        if task is not None and not task.done():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        await self.runner.shutdown()
        await self.registry.shutdown_all()
        runner_shutdown = getattr(self.speed_dreams_runner, "shutdown", None)
        if runner_shutdown is not None:  # RealRunner: terminate any process tree still alive, in under 15 s
            await runner_shutdown()

    # ------------------------------------------------------------------ creation
    def require_simulator_available(self) -> None:
        """Requirement 1.9: refuse a ``speed_dreams`` request while the cached Simulator_Status is not available, stating its reason.

        A status that was never computed is not a failure; the adapter's own installation check still guards the runs."""
        st = self.simulator_status
        if st is not None and not st.installed:
            raise ValueError(f"Speed Dreams is not available: {st.reason or 'unknown reason'}; use the synthetic model or fix the installation")

    def build_spec(self, req: ExperimentRequest, exp_id: str) -> ExperimentSpec:
        if getattr(req, "mode", "synthetic") == SPEED_DREAMS_MODE:
            self.require_simulator_available()
            return self._build_speed_dreams_spec(req, exp_id)
        return self._build_synthetic_spec(req, exp_id)

    def update_mode(self, exp_id: str, mode: str) -> None:
        """There is no way to change a stored experiment's mode (Requirement 1.10): always refused."""
        stored = mode_of(self._result(exp_id).spec)
        raise Conflict(f"the mode of experiment '{exp_id}' is {stored!r} and cannot be changed (requested {mode!r})")

    def run_estimate(self, laps: int, run_budget: int) -> dict[str, Any]:
        """The accepted run budget range and the estimated total run time for the Speed Dreams form (Requirements 10.6, 10.8)."""
        return {
            "max_experiment_seconds": self.max_experiment_seconds, "per_run_seconds": per_run_seconds(laps),
            "run_budget_max": max_run_budget(laps, self.max_experiment_seconds), "estimated_minutes": estimated_minutes(run_budget, laps),
        }  # fmt: skip

    def _build_speed_dreams_spec(self, req: ExperimentRequest, exp_id: str) -> ExperimentSpec:
        opts = {k: getattr(req, k, None) for k in ("car", "track", "ai_driver", "session_type", "laps")}
        missing = [k for k, v in opts.items() if v is None]
        if missing:
            raise ValueError("a speed_dreams experiment needs " + ", ".join(missing))
        laps = opts["laps"]
        d = req.design
        validate_run_budget(d.run_budget, laps, self.max_experiment_seconds)
        fm = FactorMapping(self._resolve_speed_dreams_datadir())
        mapped = fm.mapped_factors(opts["car"])
        factors = []
        for name, ref in mapped.items():
            lo, hi = (from_sim_unit(v, _SD_APP_UNITS[name], ref.unit) for v in (ref.min, ref.max))
            factors.append(Factor(name=name, factor_type="continuous", lower=lo, upper=hi, unit=_SD_APP_UNITS[name], default=round((lo + hi) / 2, 6)))
        if len(factors) < 2:
            raise ValueError(f"car '{opts['car']}' offers fewer than two adjustable factors ({sorted(mapped)}); choose another car")
        discovered = fm.discovered_parameters(opts["car"])
        for name in getattr(req, "extra_parameters", None) or []:
            ref = discovered.get(name)
            if ref is None:
                raise ValueError(f"car '{opts['car']}' has no discovered parameter '{name}' that can be used as a factor")
            lo, hi = (from_sim_unit(v, _SD_APP_UNITS[name], ref.unit) for v in (ref.min, ref.max))
            if not lo < hi:
                raise ValueError(f"car '{opts['car']}': discovered parameter '{name}' is not adjustable (range [{lo}, {hi}])")
            factors.append(Factor(name=name, factor_type="continuous", lower=lo, upper=hi, unit=_SD_APP_UNITS[name], default=round((lo + hi) / 2, 6)))
        method, options = self._design_options(req, len(factors))
        return ExperimentSpec(
            experiment_id=exp_id, name=req.name, hypothesis=req.hypothesis,
            description="F1 SETUP LAB experiment on the Speed Dreams racing simulator (open source, not Formula 1).",
            factors=factors, objectives=[Objective(metric="lap_time", direction="minimize")],
            measurement_definitions=measurement_definitions(SPEED_DREAMS_MODE), design_method=method, design_options=options,
            adapter_name=ADAPTER_PREFIX + exp_id, run_budget=d.run_budget, random_seed=d.seed,
            execution=ExecutionPolicy(max_retries=req.simulator.max_retries, max_concurrency=2, run_timeout_seconds=DEFAULT_RUN_TIMEOUT_S),
            metadata={"app": "f1-setup-lab", "synthetic": False, "mode": SPEED_DREAMS_MODE, **opts,
                      "estimated_minutes": estimated_minutes(d.run_budget, laps), "design_settings": self.design_settings_applied(req)},
        )  # fmt: skip

    @staticmethod
    def design_settings_applied(req: ExperimentRequest) -> dict[str, Any]:
        """Which of the replicate, centre-point and run-count settings this design method actually uses, and the values applied."""
        d = req.design
        method = {"full_factorial": "factorial"}.get(d.method, d.method)
        uses = DESIGN_CONTROLS.get(method, ())
        values = {"replicates": d.replicates, "center_points": max(d.center_points, 1) if method in ("central_composite", "box_behnken") else d.center_points,
                  "n_runs": min(d.n_runs, d.run_budget)}  # fmt: skip
        return {"applied": {k: values[k] for k in uses}, "ignored": {k: values[k] for k in ("replicates", "center_points", "n_runs") if k not in uses}}

    @staticmethod
    def _design_options(req: ExperimentRequest, k: int) -> tuple[str, dict[str, Any]]:
        d = req.design
        method = {"full_factorial": "factorial"}.get(d.method, d.method)
        options: dict[str, Any] = {"replicates": d.replicates}
        if method == "fractional_factorial":
            options["center_points"] = d.center_points
            if k in GENERATORS:
                options["generators"] = GENERATORS[k]
        elif method in ("central_composite", "box_behnken"):
            options["center_points"] = max(d.center_points, 1)
            options.pop("replicates")
        elif method == "random":
            options = {"n_runs": min(d.n_runs, d.run_budget)}
        return method, options

    def _build_synthetic_spec(self, req: ExperimentRequest, exp_id: str) -> ExperimentSpec:
        factors = []
        for name, s in req.factors.items():
            if not s.enabled:
                continue
            base = BASELINE[name]
            factors.append(Factor(name=name, factor_type="continuous", lower=s.low, upper=s.high, unit=FACTORS[name]["unit"],
                                  default=base if s.low <= base <= s.high else round((s.low + s.high) / 2, 6)))  # fmt: skip
        k = len(factors)
        d = req.design
        method, options = self._design_options(req, k)
        objectives = [Objective(metric="lap_time", direction="minimize")]
        if req.also_minimise_tyre_wear:
            objectives.append(Objective(metric="tyre_degradation", direction="minimize", weight=0.5))
        return ExperimentSpec(
            experiment_id=exp_id, name=req.name, hypothesis=req.hypothesis,
            description="F1 SETUP LAB experiment on a SYNTHETIC vehicle model.",
            factors=factors, objectives=objectives,
            constraints=[Constraint(metric="stability", kind="output", minimum=req.min_stability)],
            measurement_definitions=measurement_definitions(), design_method=method, design_options=options,
            adapter_name=ADAPTER_PREFIX + exp_id, run_budget=d.run_budget, random_seed=d.seed,
            execution=ExecutionPolicy(max_retries=req.simulator.max_retries, max_concurrency=4, run_timeout_seconds=120),
            metadata={"app": "f1-setup-lab", "synthetic": True, "mode": "synthetic", "lab": req.simulator.model_dump(), "min_stability": req.min_stability,
                      "design_settings": self.design_settings_applied(req)},
        )  # fmt: skip

    def create(self, req: ExperimentRequest) -> dict:
        """Validate, register the experiment's simulator, generate the design. Raises SDK ValidationError/DesignError."""
        exp_id = req.experiment_id or "f1-" + uuid.uuid4().hex[:8]
        if self.repo.has_experiment(exp_id) or self.repo.exists_anywhere(exp_id):
            raise Conflict(f"an experiment with id '{exp_id}' already exists")
        spec = self.build_spec(req, exp_id)
        self._register_adapter(spec)
        try:
            self.svc.design(spec)
        except Exception:
            if spec.adapter_name:
                self.registry.unregister(spec.adapter_name)
            raise
        return self.detail(exp_id)

    # ------------------------------------------------------------------ views
    def _result(self, exp_id: str) -> ExperimentResult:
        try:
            return self.svc.get(exp_id)
        except KeyError:
            raise NotFound(exp_id) from None

    @staticmethod
    def _run_row(r, source_label: str) -> dict:
        out = narrative.run_outcomes(r) if r.status == RunStatus.COMPLETED else {}
        return {
            "run_id": r.run_id, "order": r.order, "status": r.status.value, "configuration": r.configuration,
            "coded": r.coded, "replicate": r.replicate, "attempts": r.attempts, "error": r.error,
            "outcomes": {k: round(v, 4) for k, v in out.items()},
            "feasible": r.metadata.get("feasible") if r.status == RunStatus.COMPLETED else None,
            "point_kind": r.metadata.get("point_kind") or ("center" if r.metadata.get("center_point") else None),
            "iteration": r.metadata.get("sequential_iteration"),
            "source_label": source_label,
            "failure_reason": r.error if r.status == RunStatus.FAILED else None,
            "diagnostics_url": f"/api/experiments/{r.experiment_id}/runs/{r.run_id}/diagnostics" if r.status == RunStatus.FAILED else None,
            "quality_warnings": r.metadata.get("quality_warnings", [])[:5],
        }  # fmt: skip

    def _summary(self, res: ExperimentResult) -> dict:
        counts = {s.value: 0 for s in RunStatus}
        for r in res.runs:
            counts[r.status.value] += 1
        src = self._provenance(res)
        rows = [self._run_row(r, src) for r in res.runs]
        feasible = [r for r in rows if r["status"] == "completed" and r["feasible"] and "lap_time" in r["outcomes"]]
        best = min(feasible, key=lambda r: r["outcomes"]["lap_time"]) if feasible else None
        spec = res.spec
        return {
            "id": spec.experiment_id, "name": spec.name, "hypothesis": spec.hypothesis, "status": res.status.value,
            "created_at": spec.created_at.isoformat(), "design_method": res.plan.method, "run_budget": spec.run_budget,
            "runs_total": len(res.runs), "counts": counts, "min_stability": spec.metadata.get("min_stability"),
            "mode": mode_of(spec),
            "factors": [{"name": f.name, "low": f.lower if f.lower is not None else min(f.values), "high": f.upper if f.upper is not None else max(f.values),
                         "values": f.values, "unit": f.unit,
                         "label": FACTORS.get(f.name, {}).get("label") or SD_FACTOR_LABELS.get(f.name, f.name)}
                        for f in spec.factors],
            "best": {"run_id": best["run_id"], "lap_time": best["outcomes"]["lap_time"], "stability": best["outcomes"].get("stability"),
                     "configuration": best["configuration"]} if best else None,
            "multi_objective": len(spec.objectives) > 1,
        }  # fmt: skip

    def list(self) -> list[dict]:
        out = []
        for i in self.repo.list_ids():
            try:
                out.append(self._summary(self._result(i)))
            except NotFound:  # an experiment without a design (e.g. interrupted creation) is not listed
                continue
        return sorted(out, key=lambda s: s["created_at"], reverse=True)

    @staticmethod
    def _source_counts(res: ExperimentResult) -> dict[str, int]:
        """Completed runs per Simulation_Source; the key is the experiment's mode."""
        done = [r for r in res.runs if r.status == RunStatus.COMPLETED]
        return {mode_of(res.spec): len(done)}

    @staticmethod
    def _provenance(res: ExperimentResult) -> str:
        """The Provenance_Label of the experiment: the Simulation_Source (mode) decides; an unknown mode is an error."""
        return label_for(mode_of(res.spec))

    def detail(self, exp_id: str) -> dict:
        res = self._result(exp_id)
        d = self._summary(res)
        d["runs"] = [self._run_row(r, self._provenance(res)) for r in res.runs]
        d["design"] = self.design_view(res)
        d["simulator"] = res.spec.metadata.get("lab", {})
        d["synthetic_notice"] = notice_for(mode_of(res.spec))
        label = self._provenance(res)
        d["notice"] = notice_for(mode_of(res.spec))
        d["source_label"] = label
        d["source_counts"] = self._source_counts(res)
        return d

    def design_view(self, res: ExperimentResult) -> dict:
        info = res.plan.design_info
        keep = ("type", "k", "p", "runs", "generators", "defining_relation", "resolution", "alias_structure", "factor_letters",
                "replicates", "center_points", "complete", "limitations", "alpha", "inscribed", "full_grid_size", "base_factors")  # fmt: skip
        uses = DESIGN_CONTROLS.get(res.plan.method, ())
        labels = {"replicates": "replicates", "center_points": "centre points", "n_runs": "run count"}
        saved = res.spec.metadata.get("design_settings") or {}
        ignored = saved.get("ignored") or {}
        not_used = [k for k in labels if k not in uses]
        summary = f"{res.plan.method.replace('_', ' ')} design: {len(res.plan.runs)} runs. Uses " + (", ".join(labels[k] for k in uses) or "no extra settings") + "."
        if not_used:
            summary += " Does not use " + ", ".join(labels[k] for k in not_used) + (
                "; any values entered for them are not used." if any(ignored.get(k) for k in not_used) else ".")
        if res.plan.method == "random":
            summary += " A random design has no replicated runs and no centre points, so pure error cannot be estimated from it."
        return {
            "settings_used": list(uses), "settings_not_used": not_used, "settings_ignored": ignored, "settings_summary": summary,
            "method": res.plan.method, "seed": res.plan.random_seed, "runs_planned": len(res.plan.runs),
            "randomization": res.plan.randomization.get("scheme"),
            **{k: info[k] for k in keep if k in info},
            "control": res.plan.control_configuration,
        }  # fmt: skip

    def runs(self, exp_id: str) -> list[dict]:
        res = self._result(exp_id)
        return [self._run_row(r, self._provenance(res)) for r in res.runs]

    # ------------------------------------------------------------------ execution
    def execute(self, exp_id: str) -> dict:
        res = self._result(exp_id)
        if not any(r.status in (RunStatus.QUEUED, RunStatus.CREATED) for r in res.runs):
            raise Conflict("no queued runs to execute")
        self._register_adapter(res.spec)
        self.runner.submit(exp_id)
        return {"started": True, "queued": sum(r.status == RunStatus.QUEUED for r in res.runs)}

    async def cancel(self, exp_id: str) -> dict:
        self._result(exp_id)
        res = await self.svc.cancel(exp_id)
        return self._summary(res)

    def retry_failed(self, exp_id: str) -> dict:
        res = self._result(exp_id)
        failed = [r for r in res.runs if r.status == RunStatus.FAILED]
        if not failed:
            raise Conflict("no failed runs to retry")
        for r in failed:
            self.svc.retry_run(exp_id, r.run_id)
        self._register_adapter(res.spec)
        self.runner.submit(exp_id)
        return {"retried": len(failed)}

    # ------------------------------------------------------------------ analysis & optimisation
    def _completed(self, exp_id: str) -> ExperimentResult:
        res = self._result(exp_id)
        if not any(r.status == RunStatus.COMPLETED for r in res.runs):
            raise Conflict("no completed runs yet: execute the experiment first")
        return res

    async def analyse(self, exp_id: str, alpha: float = 0.05, bootstrap: bool = False) -> dict:
        res = self._completed(exp_id)
        analysis = await asyncio.to_thread(self.svc.analyse, res, alpha=alpha, bootstrap=bootstrap)
        fx = narrative.factor_effects(analysis, alpha)
        rec = narrative.recommendation(res, analysis, alpha)
        rows = {r["run_id"]: r for r in self.runs(exp_id)}
        return {
            "alpha": alpha, "summary": self._summary(res), "effects": fx, "recommendation": rec,
            "main_effects": [e.model_dump(mode="json") for e in analysis.main_effects if e.metric == "lap_time"],
            "comparisons": [e.model_dump(mode="json") for e in analysis.effects if e.metric == "lap_time"][:60],
            "interaction_tests": [i.model_dump(mode="json") for i in analysis.interactions if i.metric == "lap_time"],
            "descriptive": analysis.descriptive, "sample_sizes": analysis.sample_sizes, "warnings": analysis.warnings,
            "limitations": analysis.limitations, "assumptions": analysis.assumptions,
            "feasible_run_ids": analysis.feasible_run_ids, "pareto_run_ids": analysis.pareto_run_ids,
            "infeasible": [{"run_id": i["run_id"], "violations": i["violations"], "lap_time": i["objectives"].get("lap_time")} for i in analysis.infeasible_runs],
            "best_run_id": analysis.best_run_id, "runs": rows, "excluded_runs": analysis.excluded_runs, "outlier_runs": analysis.outlier_flags,
            "parameters": analysis.parameters,
        }  # fmt: skip

    async def optimise_suggest(self, exp_id: str, count: int, method: str) -> list[dict]:
        res = self._completed(exp_id)
        if len(res.runs) >= res.spec.run_budget:
            raise Conflict("run budget exhausted")
        recs = await asyncio.to_thread(self.svc.optimise, res.spec, res, count=count, method=method)
        if not recs:
            raise Conflict("the optimiser found no unseen feasible candidate")
        return [r.model_dump(mode="json") for r in recs]

    async def optimise_apply(self, exp_id: str, count: int, method: str) -> dict:
        res = self._completed(exp_id)
        if any(r.status in (RunStatus.QUEUED, RunStatus.RUNNING) for r in res.runs):
            raise Conflict("wait for the current runs to finish before requesting new ones")
        recs = await self.optimise_suggest(exp_id, count, method)
        iteration = len(self.repo.get_plan(exp_id).design_info.get("sequential_extensions", [])) + 1
        runs = self.svc.add_runs(exp_id, [r["configuration"] for r in recs], iteration=iteration, source=f"optimizer:{method}")
        self._register_adapter(res.spec)
        self.runner.submit(exp_id)
        return {"iteration": iteration, "added_runs": [r.run_id for r in runs], "recommendations": recs}

    def optimisation_history(self, exp_id: str) -> list[dict]:
        self._result(exp_id)
        return [r.model_dump(mode="json") for r in self.repo.list_recommendations(exp_id)]

    async def recommendation(self, exp_id: str) -> dict:
        res = self._completed(exp_id)
        analysis = await asyncio.to_thread(self.svc.analysis_engine.analyse, res)
        return narrative.recommendation(res, analysis)

    # ------------------------------------------------------------------ reports
    async def report(self, exp_id: str) -> dict:
        res = self._completed(exp_id)
        analysis = await asyncio.to_thread(self.svc.analyse, res)
        report = await asyncio.to_thread(self.svc.report, res, analysis)
        rec = narrative.recommendation(res, analysis)
        return {
            "report": report.model_dump(mode="json"),
            "recommendation": rec,
            "effects": rec["effects"],
            "synthetic_notice": notice_for(mode_of(res.spec)),
            "notice": notice_for(mode_of(res.spec)),
            "source_label": self._provenance(res),
        }

    async def report_html(self, exp_id: str) -> str:
        data = await self.report(exp_id)
        res = self._result(exp_id)
        runs = self.runs(exp_id)
        design = self.design_view(res)
        return report_html.render(res.spec.name, res.spec.hypothesis, data["recommendation"], design, runs, data["effects"], data["report"], mode_of(res.spec))

    def csv_export(self, exp_id: str, kind: str) -> str:
        res = self._result(exp_id)
        if kind == "runs":
            label = self._provenance(res)
            return self._with_source(ReportEngine.to_csv(res), lambda row: label)
        if kind == "measurements":
            # The SDK CSV carries a per-measurement ``source`` (the adapter); add the experiment's Provenance_Label.
            return self._with_column(ReportEngine.measurements_csv(res), "provenance_label", self._provenance(res))
        if kind == "effects":
            label = self._provenance(self._completed(exp_id))
            return self._with_source(ReportEngine.effects_csv(self.svc.analysis_engine.analyse(self._completed(exp_id))), lambda row: label)
        raise NotFound(kind)

    @classmethod
    def _with_source(cls, text: str, label_of) -> str:
        """Append a ``source`` column (the provenance label of the row) to a CSV produced by the SDK."""
        return cls._with_column(text, "source", label_of)

    @staticmethod
    def _with_column(text: str, column: str, label_of) -> str:
        """Append ``column`` to a CSV produced by the SDK; ``label_of`` maps a row (or None for the header-only case) to the label."""
        rows = list(csv.DictReader(io.StringIO(text)))
        header = list(rows[0].keys()) if rows else next(csv.reader(io.StringIO(text)), [])
        out = io.StringIO()
        w = csv.DictWriter(out, fieldnames=[*header, column], lineterminator="\r\n")
        w.writeheader()
        if rows:
            for row in rows:
                w.writerow({**row, column: label_of(row) if callable(label_of) else label_of})
        return out.getvalue()

    def csv_notice(self, exp_id: str) -> str:
        """The data-source notice for a CSV download (sent as a response header, so the CSV itself stays machine-readable)."""
        return notice_for(mode_of(self._result(exp_id).spec))

    def delete_supported(self) -> bool:
        return False

    @staticmethod
    def is_active(status: str) -> bool:
        return status in (ExperimentStatus.RUNNING.value, ExperimentStatus.QUEUED.value)
