"""LabService: the F1 workflow on top of the TRIALFORGE SDK.

The SDK does all experiment work (design, execution, measurements, statistics, optimisation, persistence, reports);
this class only maps the application's concepts (setup factors, stability limit, telemetry) onto SDK objects.
"""

from __future__ import annotations

import asyncio
import csv
import io
import itertools
import json
import logging
import math
import os
import random
import shutil
import tempfile
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
from sqlalchemy.orm import Session
from trialforge import (
    AdapterRegistry,
    ExecutionContext,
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
from trialforge.designer import classical as _cl
from trialforge.errors import ValidationError as TFValidationError
from trialforge.persistence.repository import ExperimentRecord, is_extension_run, spec_hash

from db.config import resolve_db_url, sqlite_file_path
from db.models.common import APP_F1
from db.scoped import ScopedExperimentRepository
from f1lab.adapters.speed_dreams.factor_mapping import (
    DISCOVERED_PARAMETER_SPECS,
    MAPPED_FACTOR_SPECS,
    FactorMapping,
    from_sim_unit,
)
from f1lab.adapters.speed_dreams.result_parser import LAP_TIME_UNIT, TOP_SPEED_UNIT
from f1lab.adapters.speed_dreams.runner import RealRunner, Runner
from f1lab.adapters.speed_dreams.status import SimulatorStatus, SimulatorStatusProbe
from f1lab.adapters.speed_dreams.validation import validate_configuration
from f1lab.adapters.speed_dreams_adapter import DEFAULT_RUN_TIMEOUT_S, SUPPORTED_SESSION_TYPES, SpeedDreamsAdapter
from f1lab.api.schemas import ExperimentRequest
from f1lab.provenance import SD_FACTOR_LABELS, label_for, notice_for
from f1lab.services import auto_recovery, narrative, report_html, sufficiency
from f1lab.services.setup_profiles import SetupProfiles, repo_profiles_dir

ADAPTER_PREFIX = "f1-sim/"
ENV_MAX_EXPERIMENT_SECONDS = "SPEED_DREAMS_MAX_EXPERIMENT_SECONDS"
ENV_DATADIR = "SPEED_DREAMS_DATADIR"
DEFAULT_MAX_EXPERIMENT_SECONDS = 3600  # design decision 4: a setting, set from the Discovery measurement of per-run duration
SPEED_DREAMS_MODE = "speed_dreams"
STARTUP_PROBE_SECONDS = 5.0  # Requirement 9.3: the background check delays startup by at most this long
_SD_APP_UNITS = {s.name: s.app_unit for s in (*MAPPED_FACTOR_SPECS, *DISCOVERED_PARAMETER_SPECS)}
_DISC_SPECS = {s.name: s for s in DISCOVERED_PARAMETER_SPECS}
log = logging.getLogger("f1lab.lab")
GENERATORS = {4: ["D=ABC"], 3: ["C=AB"]}  # half fractions of the enabled factors (resolution IV and III)
_GEN_LETTERS = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"


def _fraction_score(masks: list[int]) -> tuple[int, int]:
    """``(resolution, -count at that resolution)`` of the fraction defined by base-letter subset masks.

    Each mask is the right-hand side of one generator; a word of the defining relation for a combo of
    ``t`` generators has length ``t`` (the generated letters) plus the popcount of the XOR of their masks,
    so the minimum over all non-empty combos is exactly the design resolution recomputed by the SDK."""
    p = len(masks)
    xors = [0] * (1 << p)
    best, count = 1 << 30, 0
    for t in range(1, 1 << p):
        lsb = t & -t
        v = xors[t ^ lsb] ^ masks[lsb.bit_length() - 1]
        xors[t] = v
        w = t.bit_count() + v.bit_count()
        if w < best:
            best, count = w, 1
        elif w == best:
            count += 1
    return best, -count


def _fraction_generators(k: int, p: int) -> list[str]:
    """Search for ``p`` generators of a ``2^(k-p)`` fraction maximising resolution.

    Used when the SDK's built-in table has no entry for ``(k, p)`` (it stops at k=8); without this the
    request fails with "no built-in generators". The first ``k-p`` letters are the base (non-generated)
    factors — any other choice is isomorphic — and each generator defines one of the remaining letters
    from a non-empty subset of the base. Exhaustive when the combination count is small, otherwise a
    deterministic random search (seeded by ``k`` and ``p`` so the same request always yields the same design)."""
    b = k - p
    pool = list(range(1, 1 << b))  # non-empty subsets of the b base letters
    evals = 1 << p
    combos = math.comb(len(pool), p) if len(pool) >= p else math.comb(len(pool) + p - 1, p)
    best_masks: list[int] | None = None
    best_score: tuple[int, int] | None = None

    def consider(ms: list[int]) -> None:
        nonlocal best_masks, best_score
        s = _fraction_score(ms)
        if best_score is None or s > best_score:
            best_score, best_masks = s, list(ms)

    if combos * evals <= 4_000_000:
        chooser = itertools.combinations if len(pool) >= p else itertools.combinations_with_replacement
        for ms in chooser(pool, p):
            consider(list(ms))
    else:
        rng = random.Random(0xF15E + k * 131 + p)
        for _ in range(max(200, min(20_000, 4_000_000 // evals))):
            ms = rng.sample(pool, p) if len(pool) >= p else [rng.choice(pool) for _ in range(p)]
            consider(ms)
    assert best_masks is not None
    base, gen = _GEN_LETTERS[:b], _GEN_LETTERS[b:k]
    return [f"{g}={''.join(base[j] for j in range(b) if m >> j & 1)}" for g, m in zip(gen, best_masks)]


def _fractional_generators(k: int, req: ExperimentRequest) -> list[str] | None:
    """Generators to put in ``design_options`` for a fractional factorial, or ``None`` to let the SDK choose.

    Mirrors the SDK's selection (smallest ``p`` with ``2^(k-p)`` design points fitting the run budget after
    replicates and centre points); returns a computed set only when the SDK table has no built-in entry
    for that ``(k, p)``, which is otherwise a guaranteed DesignError."""
    d = req.design
    max_runs = (d.run_budget - d.center_points) // d.replicates
    if 2**k <= max_runs:
        return None  # the full factorial fits: the SDK uses it when no generators are given
    p = next((p for p in range(1, k - 1) if 2 ** (k - p) <= max_runs), None)
    if p is None or (k, p) in _cl.STANDARD_GENERATORS:
        return None  # unbuildable at any fraction, or the SDK already knows this (k, p)
    return _fraction_generators(k, p)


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


class PreflightError(Exception):
    """Experiment creation refused by the pre-creation audit.

    ``issues`` uses the API's ``{field, message}`` shape so the route can return them like a
    request-validation failure; the experiment is never created and no run budget is consumed."""

    def __init__(self, issues: list[dict[str, str]]) -> None:
        self.issues = issues
        super().__init__("; ".join(i["message"] for i in issues))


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


def failure_class(error: str | None) -> str | None:
    """Machine-readable failure category of a run error, so an infeasible setup is never confused
    with an infrastructure fault. Order matters: the simulator log tail is embedded in the message,
    so the no-lap signatures must be checked before the bare 'result file not found' one."""
    if not error:
        return None
    e = error.lower()
    if "driver roster" in e or "driverpreparationerror" in e or "driver preparation" in e:
        return "driver_preparation"
    if "timed out" in e or "timeout" in e:
        return "timeout"
    if "status -6" in e or "sigabrt" in e or "abort" in e:
        return "engine_abort"
    if "engine exited with status" in e:
        return "engine_exit"
    if ("no completed lap" in e or "too long to finish the lap" in e or "did not finish" in e
            or "elimininated" in e or "no competitor" in e):
        return "no_completed_lap"
    if "result file not found" in e:
        return "missing_result"
    if "cannot be parsed" in e or "is not a finite number" in e or "lacks" in e or "missing metric" in e:
        return "invalid_result"
    if "invalid configuration" in e or "outside [" in e or "not adjustable" in e or "unmapped factor" in e:
        return "invalid_setup"
    if ("engine is not installed" in e or "engine is missing" in e or "not supported" in e
            or "engine could not be started" in e or "engine version" in e):
        return "infrastructure"
    if "cancelled" in e or "canceled" in e:
        return "cancelled"
    return "unknown"


def measurement_definitions() -> list[MeasurementDefinition]:
    # Derivable_Metrics only: never an estimated or zero-filled metric (Requirement 6.6)
    return [
        MeasurementDefinition(metric="lap_time", unit=LAP_TIME_UNIT, required=True),
        MeasurementDefinition(metric="top_speed", unit=TOP_SPEED_UNIT, required=False),
    ]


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
        self._execution_locks: dict[str, asyncio.Lock] = {}
        env_datadir = os.environ.get(ENV_DATADIR, "").strip()
        self.speed_dreams_datadir = Path(speed_dreams_datadir) if speed_dreams_datadir else (Path(env_datadir) if env_datadir else None)
        self.speed_dreams_runner: Runner = speed_dreams_runner or RealRunner(
            speed_dreams_executable, datadir=self.speed_dreams_datadir,
            template_dir=self.data_dir / "speed-dreams-templates",
        )
        self.status_probe = SimulatorStatusProbe(speed_dreams_executable, datadir=self.speed_dreams_datadir)
        self.simulator_status: SimulatorStatus | None = None  # cached last probe result (Requirements 9.2, 9.3, 9.4)
        self._probe_task: asyncio.Task | None = None
        self._sd_adapters: list[SpeedDreamsAdapter] = []
        self._preflighted: set[str] = set()  # experiments whose baseline simulation already passed
        self._extra_tasks: dict[str, asyncio.Task] = {}  # experiment id -> live Run-extra controller
        self._extra_cancel: set[str] = set()  # extension ids whose cancellation was requested
        # Safe experimental ranges: user-saved profiles persist under the data dir; the checked-in
        # config/setup_profiles directory acts as a read-only fallback of defaults.
        self.setup_profiles = SetupProfiles(self.data_dir / "setup-profiles", fallback=(repo_profiles_dir(),))
        self._calibration_jobs: dict[str, dict[str, Any]] = {}  # setup-calibration job id -> live job
        self._recovery_jobs: dict[str, dict[str, Any]] = {}  # experiment id -> live recovery controller
        self._recovery_tasks: dict[str, asyncio.Task] = {}  # experiment id -> live recovery task
        self._recovery_dir = self.data_dir / "recovery-jobs"  # persisted recovery job state (survives restarts)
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
        for job in self.repo.running_extensions():  # a Run-extra job interrupted by the restart resumes from its stored state
            try:
                self._register_adapter(self.repo.get_spec(job["experiment_id"]))
                self._launch_extra(job["experiment_id"], job["extension_id"])
            except Exception as exc:  # noqa: BLE001
                log.warning("could not resume Run extra for %s: %s", job["experiment_id"], exc)
                self.repo.update_extension(job["extension_id"], "failed", error=f"could not resume after restart: {exc}")
        for job in self._stored_recovery_jobs():  # an auto-recovery controller interrupted by the restart resumes too
            exp_id = job["experiment_id"]
            try:
                self._register_adapter(self.repo.get_spec(exp_id))
                self._recovery_jobs[exp_id] = job
                self._launch_recovery(exp_id)
            except Exception as exc:  # noqa: BLE001
                log.warning("could not resume auto-recovery for %s: %s", exp_id, exc)
                job["status"] = "interrupted"
                job["error"] = f"could not resume after restart: {exc}"
                self._save_recovery(job)
        return actions

    async def _probe_and_cache(self, timeout_s: float = STARTUP_PROBE_SECONDS) -> SimulatorStatus:
        status = await asyncio.to_thread(self.status_probe.check, timeout_s)
        self.simulator_status = status
        for adapter in self._sd_adapters:
            adapter.sim_status = status
        return status

    def _probe_now(self) -> SimulatorStatus:
        """Synchronous variant of ``_probe_and_cache`` for callers that cannot await (``create``)."""
        status = self.status_probe.check(STARTUP_PROBE_SECONDS)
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
        """Session types offered by the installation that the adapter can actually run.

        The install ships many race manager templates (``config/raceman/<name>.xml``), but only the
        ones in ``SUPPORTED_SESSION_TYPES`` are usable: offering the rest would let a request pick a
        session the adapter then rejects. Empty when the data directory is unreadable."""
        try:
            available = {p.stem for p in (self._resolve_speed_dreams_datadir() / "config" / "raceman").glob("*.xml")}
        except (OSError, ValueError):
            return []
        return sorted(set(SUPPORTED_SESSION_TYPES) & available)

    def session_options(self) -> dict[str, list[str]]:
        view = self.simulator_status_view()
        return {k: view[k] for k in ("cars", "tracks", "ai_drivers", "session_types")}

    def car_factors(self, car: str) -> dict[str, Any]:
        """The Mapped_Factors and Discovered_Parameters of ``car`` with their real ranges, in app units (Requirement 5.4, 5.6).

        Read-only: reads the car's Setup_File under the Speed Dreams data directory; raises ValueError when the
        installation or the car is unavailable."""
        fm = FactorMapping(self._resolve_speed_dreams_datadir())
        profile = self.setup_profiles.load(car) or {}

        def entry(ref, name: str) -> dict[str, Any]:
            lo, hi = (from_sim_unit(v, _SD_APP_UNITS[name], ref.unit) for v in (ref.min, ref.max))
            safe = profile.get(name)
            return {"low": lo, "high": hi, "unit": _SD_APP_UNITS[name], "sim_unit": ref.unit,
                    "label": SD_FACTOR_LABELS.get(name, name), "parameter": f"{ref.section}/{ref.attribute}",
                    "safe_low": safe[0] if safe else None, "safe_high": safe[1] if safe else None,
                    "profiled": safe is not None}  # fmt: skip

        def adjustable(name, ref):
            return from_sim_unit(ref.min, _SD_APP_UNITS[name], ref.unit) < from_sim_unit(ref.max, _SD_APP_UNITS[name], ref.unit)
        return {
            "car": car,
            "mapped": {name: entry(ref, name) for name, ref in fm.mapped_factors(car).items() if adjustable(name, ref)},
            "discovered": {name: entry(ref, name) for name, ref in fm.discovered_parameters(car).items()
                           if adjustable(name, ref) and _DISC_SPECS[name].experimental},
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

        def warmup_logs() -> dict[str, list[str]]:
            """Tail of each driver-preparation warm-up log; the API otherwise only shows the main session output."""
            if latest is None or not latest.is_dir():
                return {}
            out: dict[str, list[str]] = {}
            for path in sorted(latest.glob("warmup-*")):
                if path.suffix not in (".log", ".err"):
                    continue
                try:
                    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
                except OSError:
                    continue
                if lines:
                    out[path.name] = lines[-20:]
            return out

        return {
            "run_id": run_id, "experiment_id": exp_id, "status": run.status.value, "attempts": run.attempts, "error": run.error,
            "run_directory": str(latest) if latest else None, "stdout_tail": tail("stdout.log"), "stderr_tail": tail("stderr.log"),
            "warmup_logs": warmup_logs(),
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
            raise ValueError(
                f"experiment '{spec.experiment_id}' has mode {mode_of(spec)!r}, which is no longer a supported "
                "simulation source; its stored results remain readable but no new runs can be executed"
            )

    def _resolve_speed_dreams_datadir(self) -> Path:
        if self.speed_dreams_datadir is not None:
            return self.speed_dreams_datadir
        exe = self.status_probe.configured_path()
        found = self.status_probe._data_dir(exe) if exe else None
        if found is None:
            raise ValueError("the engine data directory is not available; set SPEED_DREAMS_DATADIR or SPEED_DREAMS_BIN")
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
        extra = [t for t in self._extra_tasks.values() if not t.done()]
        for t in extra:
            t.cancel()
        rec = [t for t in self._recovery_tasks.values() if not t.done()]
        for t in rec:
            t.cancel()
        await asyncio.gather(*extra, *rec, return_exceptions=True)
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
            raise ValueError(f"the engine is not available: {st.reason or 'unknown reason'}; see {self.INSTALL_INSTRUCTIONS} for installation")

    def build_spec(self, req: ExperimentRequest, exp_id: str) -> ExperimentSpec:
        if getattr(req, "mode", None) != SPEED_DREAMS_MODE:
            raise ValueError(f"unsupported experiment mode {getattr(req, 'mode', None)!r}; the engine is the only simulation source")
        self.require_simulator_available()
        return self._build_speed_dreams_spec(req, exp_id)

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

    # ------------------------------------------------------------------ pre-creation audit
    @staticmethod
    def _audit_check(checks: list[dict[str, Any]], cid: str, level: str, field: str, message: str,
                     suggestion: str | None = None) -> None:
        check = {"id": cid, "level": level, "field": field, "message": message}
        if suggestion:
            check["suggestion"] = suggestion
        checks.append(check)

    def _audit_checks(self, req: ExperimentRequest) -> tuple[list[dict[str, Any]], dict[str, Any] | None]:
        """Every read-only check an experiment draft must pass, as ``(checks, design_summary)``.

        Nothing is created and no Speed Dreams session is started: the design is generated in memory
        (``ExperimentDesigner.design`` persists nothing) and the generated configurations are validated
        against the car's declared ranges without writing a Setup_File. Levels: ``error`` blocks
        creation, ``warning`` and ``info`` are reported only."""
        checks: list[dict[str, Any]] = []
        add = lambda cid, level, field, message, suggestion=None: self._audit_check(  # noqa: E731
            checks, cid, level, field, message, suggestion
        )
        opts = {k: getattr(req, k, None) for k in ("car", "track", "ai_driver", "session_type", "laps")}
        d = req.design

        # -- engine installation (the cached probe; it never starts a session)
        st = self.simulator_status
        view = self.simulator_status_view(st)
        installed = st is not None and st.installed
        if st is None:
            add("simulator", "error", "simulator", "the engine has not been checked yet",
                "run the simulator status check and try again")
        elif not installed:
            add("simulator", "error", "simulator",
                f"the engine is not available: {st.reason or 'unknown reason'}",
                f"see {self.INSTALL_INSTRUCTIONS} for installation")
        else:
            add("simulator", "info", "simulator", f"{st.version} at {st.executable_path}")

        # -- session options must name things the installation actually has
        if installed:
            for key, list_key, noun in (("car", "cars", "car"), ("track", "tracks", "track"),
                                        ("ai_driver", "ai_drivers", "AI driver")):
                items, val = view[list_key], opts[key]
                if not val:
                    add("session_options", "error", key, f"a {noun.lower()} is required",
                        "select one from the installation")
                elif not items:
                    add("session_options", "error", key,
                        f"the installation lists no {noun.lower()}s; the data directory may be incomplete",
                        "check the installation or set SPEED_DREAMS_DATADIR")
                elif val not in items:
                    shown = ", ".join(items[:8]) + ("…" if len(items) > 8 else "")
                    add("session_options", "error", key, f"{noun} '{val}' is not in this installation",
                        f"available: {shown}")
            types = view["session_types"]
            if not types:
                add("session_options", "error", "session_type",
                    "no supported session template was found in the installation",
                    "check the installation or set SPEED_DREAMS_DATADIR")
            elif opts["session_type"] not in types:
                add("session_options", "error", "session_type",
                    f"session type '{opts['session_type']}' is not available",
                    f"available: {', '.join(types)}")
            elif opts["session_type"] == "practice":
                add("session", "info", "session_type", "only practice sessions are supported")
        if installed and not any(c["id"] == "session_options" and c["level"] == "error" for c in checks):
            add("session_options", "info", "session",
                f"car '{opts['car']}', track '{opts['track']}', AI driver '{opts['ai_driver']}' "
                f"and session type '{opts['session_type']}' are all in this installation")

        # -- the car's setup file: adjustable factors and the requested extra parameters
        fm = None
        mapped: dict[str, Any] = {}
        discovered: dict[str, Any] = {}
        if opts["car"]:
            try:
                fm = FactorMapping(self._resolve_speed_dreams_datadir())
                mapped = fm.mapped_factors(opts["car"])
                discovered = fm.discovered_parameters(opts["car"])
            except Exception as exc:  # noqa: BLE001 - an unreadable Setup_File is an audit error, not a crash
                add("car_setup", "error", "car",
                    f"cannot read the setup file of car '{opts['car']}': {exc}")
        if fm is not None:
            def adjustable(name: str, ref) -> bool:
                lo, hi = (from_sim_unit(v, _SD_APP_UNITS[name], ref.unit) for v in (ref.min, ref.max))
                return lo < hi

            usable = {n: r for n, r in mapped.items() if adjustable(n, r)}
            if len(usable) < 2:
                add("car_setup", "error", "car",
                    f"car '{opts['car']}' has fewer than two adjustable setup parameters",
                    "choose another car")
            absent = [s.name for s in MAPPED_FACTOR_SPECS if s.name not in usable]
            if absent:
                add("car_setup", "info", "car",
                    f"car '{opts['car']}' has no adjustable {', '.join(absent)}; "
                    "those factors are unavailable for it")
            for name in req.extra_parameters or []:
                spec = _DISC_SPECS.get(name)
                ref = discovered.get(name)
                if spec is None:
                    add("factors", "error", "extra_parameters", f"unknown discovered parameter '{name}'")
                elif not spec.experimental:
                    add("factors", "error", "extra_parameters",
                        f"'{name}' is a fixed vehicle property, not an adjustable setup parameter")
                elif ref is None or not adjustable(name, ref):
                    add("factors", "error", "extra_parameters",
                        f"car '{opts['car']}' has no adjustable discovered parameter '{name}'")

        # -- run budget against the maximum experiment duration
        try:
            validate_run_budget(d.run_budget, opts["laps"], self.max_experiment_seconds)
        except (TypeError, ValueError) as exc:
            add("run_budget", "error", "design.run_budget", str(exc))

        # -- the design itself: spec, SDK validation, generated plan, per-configuration ranges.
        #    Skipped when the engine is known to be unavailable: build_spec would only repeat the
        #    simulator error. A never-checked status (None) still lets the build run.
        design = None
        if all(opts.values()) and (st is None or st.installed):
            spec = plan = adapter = None
            try:
                spec = self.build_spec(req, "audit-" + uuid.uuid4().hex[:8])
            except Exception as exc:  # noqa: BLE001
                add("design", "error", "design", f"the experiment cannot be built: {exc}")
            if spec is not None:
                try:
                    adapter = self._speed_dreams_adapter(spec)
                    self.registry.register(adapter)
                    self.svc.validate(spec)
                    plan = self.svc.designer.design(spec)  # in memory only; nothing is persisted
                except Exception as exc:  # noqa: BLE001
                    add("design", "error", "design", f"the experiment design cannot be generated: {exc}")
                finally:
                    if adapter is not None:
                        self.registry.unregister(adapter.metadata.name)
            if plan is not None:
                offenders = []
                if fm is not None:
                    for run in plan.runs:
                        try:
                            validate_configuration(opts["car"], run.configuration, fm)
                        except Exception as exc:  # noqa: BLE001
                            offenders.append(f"{run.run_id}: {exc}")
                if offenders:
                    shown = "; ".join(offenders[:3]) + (f"; … and {len(offenders) - 3} more" if len(offenders) > 3 else "")
                    add("configurations", "error", "design",
                        f"{len(offenders)} of {len(plan.runs)} generated setups are outside the car's declared parameter ranges",
                        shown)
                design = {"method": plan.method, "runs_planned": len(plan.runs), "run_budget": spec.run_budget,
                          "estimated_minutes": estimated_minutes(len(plan.runs), spec.metadata["laps"]),
                          "factors": [f.name for f in spec.factors]}  # fmt: skip
                add("design", "info", "design",
                    f"design generates {len(plan.runs)} run(s) with method '{plan.method}'")

        # -- limitations every draft is subject to
        add("feasibility", "warning", "design",
            "the declared parameter ranges do not guarantee that every generated setup can complete a lap",
            "the simulator can fail a session that still exits 0; run the optional smoke test or calibrate the car's safe ranges first")
        add("measurements", "info", "",
            "runs report lap time and top speed only; sector times, stability and tyre degradation are not measured")
        add("seed", "info", "design.seed",
            "the design seed reproduces the generated setups; Speed Dreams has no seed parameter, so identical "
            "results are only expected for the same configuration")
        return checks, design

    async def _smoke_test(self, req: ExperimentRequest) -> dict[str, Any]:
        """One disposable simulator session with the stock setup, in a temporary run directory.

        Creates no experiment and consumes no run budget; the only files written are the run
        directory's private data tree, session config, logs and result file under a temp dir."""
        datadir = self._resolve_speed_dreams_datadir()
        laps = max(1, min(int(req.laps), 3))
        runs_root = Path(tempfile.mkdtemp(prefix="f1-setup-lab-smoke-"))
        adapter = SpeedDreamsAdapter(
            "f1-sim/smoke-test",
            runner=self.speed_dreams_runner,
            factor_mapping=FactorMapping(datadir),
            runs_root=runs_root,
            car=req.car, track=req.track, laps=laps,
            ai_driver=req.ai_driver, session_type=req.session_type or "practice",
            status=self.simulator_status, run_timeout_seconds=DEFAULT_RUN_TIMEOUT_S,
        )  # fmt: skip
        ctx = ExecutionContext(
            experiment_id="smoke-test", run_id="smoke-1", configuration={},
            metadata={"requested_metrics": ["lap_time", "top_speed"]},
            attempt=1, idempotency_key="smoke-test-1",
        )  # fmt: skip
        try:
            resp = await adapter.execute_run(ctx)
        except Exception as exc:  # noqa: BLE001 - the failure itself is the audit finding
            return {"ran": True, "completed_lap": False, "laps": laps, "error": str(exc),
                    "failure_kind": getattr(exc, "failure_kind", None) or failure_class(str(exc)),
                    "run_dir": str(runs_root)}  # fmt: skip
        lap_times = [m.value for m in resp.measurements if m.metric == "lap_time"]
        top = next((m.value for m in resp.measurements if m.metric == "top_speed"), None)
        return {"ran": True, "completed_lap": True, "laps": laps,
                "best_lap_time": min(lap_times) if lap_times else None, "top_speed": top,
                "run_dir": resp.metadata.get("run_dir") or str(runs_root)}  # fmt: skip

    async def experiment_audit(self, req: ExperimentRequest, *, smoke_test: bool = False) -> dict[str, Any]:
        """The pre-creation audit report: every issue and warning for an experiment draft.

        Read-only by default; ``smoke_test`` adds one disposable simulator session. Creates no
        experiment record and consumes no run budget."""
        if self.simulator_status is None:
            await self.check_simulator_status()
        checks, design = self._audit_checks(req)
        smoke = None
        if smoke_test:
            if any(c["level"] == "error" for c in checks):
                smoke = {"ran": False, "reason": "the audit has failing checks; fix them before a simulator smoke test"}
                self._audit_check(checks, "smoke_test", "info", "smoke_test",
                                  "smoke test skipped: the audit already found blocking problems")
            else:
                smoke = await self._smoke_test(req)
                if smoke.get("completed_lap"):
                    self._audit_check(checks, "smoke_test", "info", "smoke_test",
                                      f"smoke test completed {smoke['laps']} lap(s) with the stock setup"
                                      + (f"; best lap {smoke['best_lap_time']:.3f} s" if smoke.get("best_lap_time") is not None else ""))
                else:
                    self._audit_check(checks, "smoke_test", "error", "smoke_test",
                                      f"smoke test failed: {smoke.get('error')}",
                                      "the stock setup cannot complete a lap on this car/track/driver; "
                                      "the experiment would fail the same way")
        errors = sum(c["level"] == "error" for c in checks)
        warnings = sum(c["level"] == "warning" for c in checks)
        return {
            "status": "fail" if errors else ("warn" if warnings else "pass"),
            "created": False, "checks": checks, "design": design, "smoke_test": smoke,
            "summary": {"errors": errors, "warnings": warnings,
                        "infos": sum(c["level"] == "info" for c in checks)},
        }  # fmt: skip

    def _build_speed_dreams_spec(self, req: ExperimentRequest, exp_id: str) -> ExperimentSpec:
        opts = {k: getattr(req, k, None) for k in ("car", "track", "ai_driver", "session_type", "laps")}
        missing = [k for k, v in opts.items() if v is None]
        if missing:
            raise ValueError("an experiment needs " + ", ".join(missing))
        if opts["session_type"] not in SUPPORTED_SESSION_TYPES:
            raise ValueError(f"unsupported session type '{opts['session_type']}'; use one of {SUPPORTED_SESSION_TYPES}")
        laps = opts["laps"]
        d = req.design
        validate_run_budget(d.run_budget, laps, self.max_experiment_seconds)
        fm = FactorMapping(self._resolve_speed_dreams_datadir())
        profile = self.setup_profiles.load(opts["car"]) or {}
        mapped = fm.mapped_factors(opts["car"])
        factors = []
        safe_ranges: dict[str, list[float]] = {}
        for name, ref in mapped.items():
            lo, hi = (from_sim_unit(v, _SD_APP_UNITS[name], ref.unit) for v in (ref.min, ref.max))
            # Exclude fixed or invalid ranges.
            if not (
                math.isfinite(lo)
                and math.isfinite(hi)
                and lo < hi
            ):
                continue
            lo, hi = self._effective_bounds(opts["car"], name, lo, hi, profile, safe_ranges)
            factors.append(Factor(name=name, factor_type="continuous", lower=lo, upper=hi, unit=_SD_APP_UNITS[name], default=round((lo + hi) / 2, 6)))
        if len(factors) < 2:
            raise ValueError(f"car '{opts['car']}' offers fewer than two adjustable mapped factors; choose another car")
        discovered = fm.discovered_parameters(opts["car"])
        for name in getattr(req, "extra_parameters", None) or []:
            ref = discovered.get(name)
            if ref is None:
                raise ValueError(f"car '{opts['car']}' has no discovered parameter '{name}' that can be used as a factor")
            if not _DISC_SPECS[name].experimental:
                raise ValueError(f"'{name}' is a fixed vehicle property of car '{opts['car']}', not an adjustable setup parameter")
            lo, hi = (from_sim_unit(v, _SD_APP_UNITS[name], ref.unit) for v in (ref.min, ref.max))
            if not lo < hi:
                raise ValueError(f"car '{opts['car']}': discovered parameter '{name}' is not adjustable (range [{lo}, {hi}])")
            lo, hi = self._effective_bounds(opts["car"], name, lo, hi, profile, safe_ranges)
            factors.append(Factor(name=name, factor_type="continuous", lower=lo, upper=hi, unit=_SD_APP_UNITS[name], default=round((lo + hi) / 2, 6)))
        method, options = self._design_options(req, len(factors))
        return ExperimentSpec(
            experiment_id=exp_id, name=req.name, hypothesis=req.hypothesis,
            description="F1 SETUP LAB experiment on the racing simulation (open source, not Formula 1).",
            factors=factors, objectives=[Objective(metric="lap_time", direction="minimize")],
            measurement_definitions=measurement_definitions(), design_method=method, design_options=options,
            adapter_name=ADAPTER_PREFIX + exp_id, run_budget=d.run_budget, random_seed=d.seed,
            execution=ExecutionPolicy(max_retries=req.simulator.max_retries, max_concurrency=1, run_timeout_seconds=DEFAULT_RUN_TIMEOUT_S),
            metadata={"app": "f1-setup-lab", "synthetic": False, "mode": SPEED_DREAMS_MODE, **opts,
                      "estimated_minutes": estimated_minutes(d.run_budget, laps), "design_settings": self.design_settings_applied(req),
                      "safe_ranges": safe_ranges},
        )  # fmt: skip

    @staticmethod
    def _effective_bounds(car: str, name: str, lo: float, hi: float,
                          profile: dict[str, tuple[float, float]],
                          safe_ranges: dict[str, list[float]]) -> tuple[float, float]:
        """Intersect the simulator-declared range ``[lo, hi]`` with the car's profile safe range.

        A profile narrows the experimental region; it can never widen it beyond what the Setup_File
        declares. A safe range that does not overlap the simulator range is a configuration error and
        is refused, not silently ignored."""
        safe = profile.get(name)
        if safe is None:
            return lo, hi
        slo, shi = safe
        nlo, nhi = max(lo, slo), min(hi, shi)
        if nlo >= nhi:
            raise ValueError(
                f"car '{car}': setup profile safe range [{slo}, {shi}] for '{name}' does not overlap "
                f"the simulator range [{lo}, {hi}]"
            )
        safe_ranges[name] = [nlo, nhi]
        return nlo, nhi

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
            else:
                gens = _fractional_generators(k, req)
                if gens is not None:
                    options["generators"] = gens
        elif method in ("central_composite", "box_behnken"):
            options["center_points"] = max(d.center_points, 1)
            options.pop("replicates")
        elif method == "random":
            options = {"n_runs": min(d.n_runs, d.run_budget)}
        return method, options

    def create(self, req: ExperimentRequest) -> dict:
        """Validate, register the experiment's simulator, generate the design. Raises SDK ValidationError/DesignError.

        The pre-creation audit runs first: a draft with error-level findings is refused with
        ``PreflightError`` and nothing is written."""
        exp_id = req.experiment_id or "f1-" + uuid.uuid4().hex[:8]
        if self.repo.has_experiment(exp_id) or self.repo.exists_anywhere(exp_id):
            raise Conflict(f"an experiment with id '{exp_id}' already exists")
        if self.simulator_status is None:
            self._probe_now()  # the audit needs a real status, not "not checked yet"
        try:
            checks, _ = self._audit_checks(req)
        except Exception:  # noqa: BLE001 - a broken audit must not block creation; build_spec still validates
            log.exception("pre-creation audit failed for experiment '%s'", exp_id)
            checks = []
        issues = [{"field": c["field"] or "experiment", "message": c["message"]}
                  for c in checks if c["level"] == "error"]
        if issues:
            raise PreflightError(issues)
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
            "source": r.metadata.get("source", "original_design"),
            "extension_id": r.metadata.get("extension_id"),
            "is_extension": is_extension_run(r.metadata),
            "quadratic_confirmation": bool(r.metadata.get("quadratic_confirmation")),
            "predicted_lap_time": r.metadata.get("predicted_lap_time"),
            "prediction_error": (round(out["lap_time"] - r.metadata["predicted_lap_time"], 4)
                                 if r.status == RunStatus.COMPLETED and "lap_time" in out
                                 and r.metadata.get("predicted_lap_time") is not None else None),
            "source_label": source_label,
            "failure_reason": r.error if r.status == RunStatus.FAILED else None,
            "failure_class": failure_class(r.error) if r.status == RunStatus.FAILED else None,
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
            "runs_total": len(res.runs), "counts": counts,
            "extra_runs": sum(is_extension_run(r.metadata) for r in res.runs), "min_stability": spec.metadata.get("min_stability"),
            "mode": mode_of(spec),
            "factors": [{"name": f.name, "low": f.lower if f.lower is not None else min(f.values), "high": f.upper if f.upper is not None else max(f.values),
                         "values": f.values, "unit": f.unit,
                         "label": SD_FACTOR_LABELS.get(f.name, f.name)}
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
                "replicates", "center_points", "complete", "alpha", "inscribed", "full_grid_size", "base_factors")  # fmt: skip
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
    def _execution_lock(self, exp_id: str) -> asyncio.Lock:
        lock = self._execution_locks.get(exp_id)
        if lock is None:
            lock = self._execution_locks[exp_id] = asyncio.Lock()
        return lock

    @staticmethod
    def _pending_runs(res: ExperimentResult) -> list:
        return [r for r in res.runs if r.status in (RunStatus.QUEUED, RunStatus.CREATED)]

    def _pending_result(self, exp_id: str) -> tuple[ExperimentResult, list]:
        res = self._result(exp_id)
        return res, self._pending_runs(res)

    async def execute(self, exp_id: str) -> dict:
        async with self._execution_lock(exp_id):
            res = self._result(exp_id)
            pending = self._pending_runs(res)
            if not pending:
                raise Conflict("no queued runs to execute")
            if self.runner.is_running(exp_id):
                raise Conflict("execution already in progress")
            self._register_adapter(res.spec)
            await self._preflight(exp_id)
            res, pending = self._pending_result(exp_id)
            if not pending:
                raise Conflict("no queued runs to execute")
            self.runner.submit(exp_id)
            return {"started": True, "queued": sum(r.status == RunStatus.QUEUED for r in pending)}

    async def cancel(self, exp_id: str) -> dict:
        self._result(exp_id)
        res = await self.svc.cancel(exp_id)
        return self._summary(res)

    async def retry_failed(self, exp_id: str) -> dict:
        async with self._execution_lock(exp_id):
            res = self._result(exp_id)
            failed = [r for r in res.runs if r.status == RunStatus.FAILED]
            if not failed:
                raise Conflict("no failed runs to retry")
            if self.runner.is_running(exp_id):
                raise Conflict("execution already in progress")
            for r in failed:
                self.svc.retry_run(exp_id, r.run_id)
            self._register_adapter(res.spec)
            await self._preflight(exp_id)
            _, pending = self._pending_result(exp_id)
            if not pending:
                raise Conflict("no queued runs to execute")
            self.runner.submit(exp_id)
            return {"retried": len(failed)}

    # ------------------------------------------------------------------ preflight
    def _stock_configuration(self, spec: ExperimentSpec) -> dict[str, float]:
        """Every experiment factor at the car's own stock value, in app units (the known-good setup)."""
        fm = FactorMapping(self._resolve_speed_dreams_datadir())
        car = spec.metadata["car"]
        return fm.read_setup_file(car, fm.setup_path(car), factors=[f.name for f in spec.factors])

    async def _preflight(self, exp_id: str) -> None:
        """Refuse to spend simulation budget on a design that cannot run.

        Two gates, cheapest first: every queued configuration must pass the adapter's own validation,
        and — once per experiment — one baseline simulation with the car's stock setup must produce a
        parseable result, proving the engine, track, robot and result pipeline all work. A failure raises
        ``Conflict`` before any run is submitted.
        """
        res, pending = self._pending_result(exp_id)
        if mode_of(res.spec) != SPEED_DREAMS_MODE:
            return
        self._register_adapter(res.spec)
        name, adapter = self.registry.select(res.spec)
        if not pending:
            return
        bad = []
        for r in pending:
            try:
                await adapter.validate(dict(r.configuration))
            except Exception as exc:  # noqa: BLE001 - report every offender, not just the first
                bad.append(f"{r.run_id}: {exc}")
        if bad:
            shown = "; ".join(bad[:5]) + (f"; ... and {len(bad) - 5} more" if len(bad) > 5 else "")
            raise Conflict(f"preflight rejected {len(bad)} of {len(pending)} queued configuration(s): {shown}")
        if exp_id in self._preflighted:
            return
        res, pending = self._pending_result(exp_id)
        if not pending:
            return
        # The baseline gets one retry so a transient engine fault does not block the whole experiment;
        # a deterministic failure (bad installation, unwritable setup) still stops here, before any run.
        last_exc: Exception | None = None
        for attempt in (1, 2):
            ctx = ExecutionContext(
                experiment_id=exp_id, run_id="baseline", configuration=self._stock_configuration(res.spec),
                metadata={"requested_metrics": sorted(m.metric for m in res.spec.measurement_definitions)},
                adapter_name=name, attempt=attempt, idempotency_key=f"baseline-{exp_id}", random_seed=res.spec.random_seed,
            )  # fmt: skip
            try:
                await adapter.execute_run(ctx)
                last_exc = None
                break
            except Exception as exc:  # noqa: BLE001
                last_exc = exc
        if last_exc is not None:
            raise Conflict(f"baseline preflight simulation failed: {type(last_exc).__name__}: {last_exc}") from last_exc
        res, pending = self._pending_result(exp_id)
        if not pending:
            return
        await self._pilot_check(exp_id, res, name, adapter, pending)
        self._preflighted.add(exp_id)

    @staticmethod
    def _pilot_configurations(pending: list, count: int = 4) -> list:
        """Up to ``count`` queued runs spread evenly across the design (deterministic)."""
        if len(pending) <= count:
            return list(pending)
        idx = sorted({round(i * (len(pending) - 1) / (count - 1)) for i in range(count)})
        return [pending[i] for i in idx]

    async def _pilot_check(self, exp_id: str, res: ExperimentResult, adapter_name: str,
                           adapter, pending: list) -> None:
        """Execute a few representative queued configurations before bulk execution.

        Range validation and a stock-setup baseline prove the pipeline works, but not that the
        experimental combinations themselves are drivable. A pilot that cannot complete a lap is a
        property of that configuration, so it is quarantined as a failed run and the remaining queued
        runs still execute. Any other pilot failure stops the experiment here — before the run budget
        is spent — because it may be an infrastructure or adapter fault. Pilot runs are adapter-level
        only for the configurations that pass: they create no Run records and never enter the analysis."""
        pilots = self._pilot_configurations(pending)
        if not pilots:
            return
        metrics = sorted(m.metric for m in res.spec.measurement_definitions)
        for r in pilots:
            res, pending = self._pending_result(exp_id)
            pending_ids = {p.run_id for p in pending}
            if not pending:
                return
            if r.run_id not in pending_ids:
                continue
            # Two attempts, like the baseline: a transient engine fault must not block the experiment,
            # while a configuration that deterministically cannot complete a lap fails both.
            # Sequential on purpose: runners may carry per-run mutable state, so pilots must not overlap.
            last_exc: Exception | None = None
            for attempt in (1, 2):
                ctx = ExecutionContext(
                    experiment_id=exp_id, run_id=f"pilot-{r.run_id}", configuration=dict(r.configuration),
                    metadata={"requested_metrics": metrics},
                    adapter_name=adapter_name, attempt=attempt, idempotency_key=f"pilot-{exp_id}-{r.run_id}",
                    random_seed=res.spec.random_seed,
                )  # fmt: skip
                try:
                    await adapter.execute_run(ctx)
                    last_exc = None
                    break
                except Exception as exc:  # noqa: BLE001
                    last_exc = exc
            if last_exc is None:
                continue
            if getattr(last_exc, "failure_kind", None) == "no_completed_lap" or failure_class(str(last_exc)) == "no_completed_lap":
                self._quarantine_preflight_failure(exp_id, r.run_id, last_exc)
                continue
            raise Conflict(
                f"preflight pilot '{r.run_id}' failed ({type(last_exc).__name__}: {last_exc}); the design may "
                "contain configurations the car cannot run — narrow the safe ranges or fix the "
                "adapter before executing"
            ) from last_exc

    def _quarantine_preflight_failure(self, exp_id: str, run_id: str, exc: Exception) -> None:
        """Mark a pilot-proven undrivable configuration FAILED without executing it as a normal run."""
        run = self.repo.get_run(run_id)
        if run.experiment_id != exp_id or run.status not in (RunStatus.QUEUED, RunStatus.CREATED):
            return
        if run.status == RunStatus.CREATED:
            run.transition(RunStatus.QUEUED, reason="preflight quarantine")
        run.error = f"preflight pilot failed: {type(exc).__name__}: {exc}"
        run.completed_at = datetime.now(UTC)
        run.metadata = {**(run.metadata or {}), "failure_class": "no_completed_lap", "preflight_pilot": True}
        run.transition(RunStatus.FAILED, reason="preflight pilot could not complete a lap")
        self.repo.save_run(run)
        self.svc._refresh_status(exp_id)

    # ------------------------------------------------------------------ setup profiles & calibration
    _MAPPED_NAMES = {s.name for s in MAPPED_FACTOR_SPECS}

    def setup_profile_view(self, car: str) -> dict[str, Any]:
        """Every adjustable parameter of ``car`` with its simulator range and, when a profile exists,
        the approved safe experimental range (app units). Read-only."""
        fm = FactorMapping(self._resolve_speed_dreams_datadir())
        profile = self.setup_profiles.load(car) or {}
        specs = {s.name: s for s in (*MAPPED_FACTOR_SPECS, *DISCOVERED_PARAMETER_SPECS)}
        refs = {**fm.discovered_parameters(car), **fm.mapped_factors(car)}
        parameters: dict[str, Any] = {}
        for name, ref in refs.items():
            spec = specs.get(name)
            if spec is None or not spec.experimental:
                continue
            lo = from_sim_unit(ref.min, _SD_APP_UNITS[name], ref.unit)
            hi = from_sim_unit(ref.max, _SD_APP_UNITS[name], ref.unit)
            if not lo < hi:
                continue
            safe = profile.get(name)
            parameters[name] = {
                "unit": _SD_APP_UNITS[name], "sim_low": lo, "sim_high": hi, "mapped": name in self._MAPPED_NAMES,
                "safe_low": safe[0] if safe else None, "safe_high": safe[1] if safe else None,
                "profiled": safe is not None, "label": SD_FACTOR_LABELS.get(name, name),
            }  # fmt: skip
        return {"car_id": car, "profile_exists": bool(profile), "parameters": parameters}

    def save_setup_profile(self, car: str, parameters: dict[str, dict[str, float]]) -> dict[str, Any]:
        """Validate and store a safe-range profile for ``car``; returns the updated view."""
        known = self.setup_profile_view(car)["parameters"]
        cleaned: dict[str, dict[str, float]] = {}
        for name, entry in parameters.items():
            info = known.get(name)
            if info is None:
                raise ValueError(f"car '{car}' has no adjustable setup parameter '{name}'")
            try:
                lo, hi = float(entry["safe_min"]), float(entry["safe_max"])
            except (KeyError, TypeError, ValueError) as exc:
                raise ValueError(f"'{name}': safe_min and safe_max must be numbers") from exc
            if not (math.isfinite(lo) and math.isfinite(hi)) or not lo < hi:
                raise ValueError(f"'{name}': safe_min must be a finite number below safe_max")
            if hi <= info["sim_low"] or lo >= info["sim_high"]:
                raise ValueError(
                    f"'{name}': safe range [{lo}, {hi}] does not overlap the simulator range "
                    f"[{info['sim_low']}, {info['sim_high']}]"
                )
            cleaned[name] = {"safe_min": lo, "safe_max": hi}
        if not cleaned:
            raise ValueError("a setup profile needs at least one parameter")
        self.setup_profiles.save(car, cleaned)
        return self.setup_profile_view(car)

    def calibration_start(self, car: str, track: str, ai_driver: str, session_type: str, laps: int,
                          parameters: list[str] | None = None) -> dict[str, Any]:
        """Start a setup-calibration job: one stock baseline, then each selected parameter at its
        proposed low and high value with everything else stock. Runs sequentially in the background;
        poll ``calibration_status``. A failed step never stops the remaining ones."""
        self.require_simulator_available()
        view = self.setup_profile_view(car)
        adjustable = {n: i for n, i in view["parameters"].items()}
        if parameters:
            unknown = [p for p in parameters if p not in adjustable]
            if unknown:
                raise ValueError(f"car '{car}' has no adjustable setup parameter(s): {', '.join(unknown)}")
            selected = list(dict.fromkeys(parameters))
        else:
            # default: the mapped factors first (the conservative core set), then profiled extras
            selected = [n for n in adjustable if adjustable[n]["mapped"]] or list(adjustable)[:4]
        if not selected:
            raise ValueError(f"car '{car}' has no adjustable setup parameters to calibrate")
        fm = FactorMapping(self._resolve_speed_dreams_datadir())
        profile = self.setup_profiles.load(car) or {}
        stock = fm.read_setup_file(car, fm.setup_path(car), factors=selected)
        steps: list[dict[str, Any]] = [{"kind": "baseline", "run_id": "baseline", "configuration": dict(stock)}]
        for name in selected:
            info = adjustable[name]
            lo, hi = self._effective_bounds(car, name, info["sim_low"], info["sim_high"], profile, {})
            for bound, value in (("low", lo), ("high", hi)):
                cfg = dict(stock)
                cfg[name] = value
                steps.append({"kind": "parameter", "parameter": name, "bound": bound,
                              "run_id": f"{name}-{bound}", "configuration": cfg})
        job_id = uuid.uuid4().hex[:12]
        adapter = SpeedDreamsAdapter(
            f"f1-calibration-{job_id}", runner=self.speed_dreams_runner,
            factor_mapping=FactorMapping(self._resolve_speed_dreams_datadir()),
            runs_root=self.data_dir / "speed-dreams-runs",
            car=car, track=track, laps=laps, ai_driver=ai_driver, session_type=session_type,
            status=self.simulator_status, run_timeout_seconds=DEFAULT_RUN_TIMEOUT_S,
        )  # fmt: skip
        job = {"job_id": job_id, "status": "running", "car": car, "track": track, "ai_driver": ai_driver,
               "session_type": session_type, "laps": laps, "parameters": selected, "steps": [],
               "current": None, "error": None, "created_at": datetime.now(UTC).isoformat(),
               "cancel_requested": False}
        self._calibration_jobs[job_id] = job
        asyncio.create_task(self._calibration_loop(job_id, adapter, steps))
        return {"job_id": job_id, "status": "running", "steps_planned": len(steps), "parameters": selected}

    async def _calibration_loop(self, job_id: str, adapter: SpeedDreamsAdapter, steps: list[dict[str, Any]]) -> None:
        job = self._calibration_jobs[job_id]
        metrics = sorted(m.metric for m in measurement_definitions())
        try:
            for step in steps:
                if job["cancel_requested"]:
                    job["status"] = "cancelled"
                    return
                job["current"] = step["run_id"]
                ctx = ExecutionContext(
                    experiment_id=f"calibration-{job_id}", run_id=step["run_id"],
                    configuration=step["configuration"], metadata={"requested_metrics": metrics},
                    adapter_name=adapter.metadata.name, attempt=1,
                    idempotency_key=f"{job_id}-{step['run_id']}", random_seed=0,
                )  # fmt: skip
                record = {k: step[k] for k in ("kind", "run_id", "parameter", "bound") if k in step}
                record["configuration"] = dict(step["configuration"])
                try:
                    resp = await adapter.execute_run(ctx)
                except Exception as exc:  # noqa: BLE001 - record and continue with the next step
                    record.update(status="failed", error=f"{type(exc).__name__}: {exc}")
                else:
                    lap_times = [m.value for m in resp.measurements if m.metric == "lap_time"]
                    record.update(status="completed", lap_times=lap_times,
                                  best_lap_time=min(lap_times) if lap_times else None)
                job["steps"].append(record)
            job["status"] = "done"
            vals = [s.get("best_lap_time") for s in job["steps"] if s.get("status") == "completed" and s.get("best_lap_time") is not None]
            if len(vals) >= 2:
                mean = sum(vals) / len(vals)
                var = sum((v - mean) ** 2 for v in vals) / (len(vals) - 1)
                job["stats"] = {"runs": len(vals), "mean_lap_time": mean, "std_lap_time": math.sqrt(var),
                                "cv": math.sqrt(var) / mean if mean else None, "min_lap_time": min(vals), "max_lap_time": max(vals)}
        except Exception as exc:  # noqa: BLE001
            log.exception("setup calibration %s failed", job_id)
            job["status"] = "failed"
            job["error"] = f"{type(exc).__name__}: {exc}"
        finally:
            job["current"] = None

    def repeatability_start(self, car: str, track: str, ai_driver: str, session_type: str, laps: int,
                            runs: int = 5) -> dict[str, Any]:
        """Run the stock setup ``runs`` times to measure simulator repeatability (mean, std, CV)."""
        self.require_simulator_available()
        if not 2 <= runs <= 20:
            raise ValueError("runs must be from 2 to 20")
        fm = FactorMapping(self._resolve_speed_dreams_datadir())
        stock = fm.read_setup_file(car, fm.setup_path(car), factors=[])
        job_id = uuid.uuid4().hex[:12]
        adapter = SpeedDreamsAdapter(
            f"f1-repeatability-{job_id}", runner=self.speed_dreams_runner,
            factor_mapping=FactorMapping(self._resolve_speed_dreams_datadir()),
            runs_root=self.data_dir / "speed-dreams-runs",
            car=car, track=track, laps=laps, ai_driver=ai_driver, session_type=session_type,
            status=self.simulator_status, run_timeout_seconds=DEFAULT_RUN_TIMEOUT_S,
        )  # fmt: skip
        steps = [{"kind": "repeat", "run_id": f"repeat-{i + 1}", "configuration": dict(stock)} for i in range(runs)]
        job = {"job_id": job_id, "status": "running", "kind": "repeatability", "car": car, "track": track,
               "ai_driver": ai_driver, "session_type": session_type, "laps": laps, "parameters": [],
               "steps": [], "current": None, "error": None, "created_at": datetime.now(UTC).isoformat(),
               "cancel_requested": False}
        self._calibration_jobs[job_id] = job
        asyncio.create_task(self._calibration_loop(job_id, adapter, steps))
        return {"job_id": job_id, "status": "running", "steps_planned": len(steps)}

    # ------------------------------------------------------------------ automatic recovery
    # Recovery job state is persisted as JSON under ``data_dir/recovery-jobs`` so a restart does not
    # lose the exhausted/replaced bookkeeping or silently report a recovery that never finished.
    @staticmethod
    def _recovery_filename(exp_id: str) -> str:
        return "".join(c if c.isalnum() or c in "-_." else "_" for c in exp_id) + ".json"

    def _recovery_path(self, exp_id: str) -> Path:
        return self._recovery_dir / self._recovery_filename(exp_id)

    @staticmethod
    def _restore_recovery_job(data: dict[str, Any]) -> dict[str, Any]:
        job = dict(data)
        job["exhausted"] = set(job.get("exhausted") or [])
        job["replaced"] = set(job.get("replaced") or [])
        job.setdefault("actions", [])
        job.setdefault("consecutive_infra", 0)
        job.setdefault("cancel_requested", False)
        job.setdefault("recovery_budget", 0)
        job.setdefault("recovery_replacements", 0)
        job.setdefault("base_budget", None)  # run_budget before this job's approved extension
        job.setdefault("budget_blocked", False)
        job.setdefault("summary", None)
        job.setdefault("error", None)
        job.setdefault("finished_at", None)
        return job

    def _save_recovery(self, job: dict[str, Any]) -> None:
        try:
            self._recovery_dir.mkdir(parents=True, exist_ok=True)
            public = {k: v for k, v in job.items() if k != "cancel_requested"}
            public["exhausted"] = sorted(job.get("exhausted") or [])
            public["replaced"] = sorted(job.get("replaced") or [])
            path = self._recovery_path(job["experiment_id"])
            tmp = path.with_name(path.name + ".tmp")
            tmp.write_text(json.dumps(public, indent=2, default=str) + "\n", encoding="utf-8")
            tmp.replace(path)
        except OSError:
            log.warning("could not persist the recovery job of %s", job.get("experiment_id"), exc_info=True)

    def _load_recovery(self, exp_id: str) -> dict[str, Any] | None:
        try:
            data = json.loads(self._recovery_path(exp_id).read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return None
        return self._restore_recovery_job(data) if isinstance(data, dict) and data.get("experiment_id") else None

    def _stored_recovery_jobs(self) -> list[dict[str, Any]]:
        if not self._recovery_dir.is_dir():
            return []
        out = []
        for path in sorted(self._recovery_dir.glob("*.json")):
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            if isinstance(data, dict) and data.get("experiment_id"):
                out.append(self._restore_recovery_job(data))
        return out

    def recovery_start(self, exp_id: str, recovery_budget: int = 0) -> dict[str, Any]:
        """Start the bounded recovery controller for an experiment with failed runs.

        ``recovery_budget`` is the number of *additional* run slots explicitly approved for
        replacements, on top of the experiment's ``run_budget``. Leftover design slots may still be
        used first; the extra slots are only consumed once the original budget is full."""
        res = self._result(exp_id)
        if isinstance(recovery_budget, bool) or not isinstance(recovery_budget, int) or not 0 <= recovery_budget <= auto_recovery.MAX_RECOVERY_BUDGET:
            raise ValueError(f"recovery_budget must be a whole number from 0 to {auto_recovery.MAX_RECOVERY_BUDGET}")
        existing = self._recovery_jobs.get(exp_id) or self._load_recovery(exp_id)
        if existing is not None and existing.get("status") == "running":
            raise Conflict("a recovery controller is already active for this experiment")
        failed = [r for r in res.runs if r.status == RunStatus.FAILED]
        if not failed:
            raise Conflict("no failed runs to recover")
        if any(r.status in (RunStatus.QUEUED, RunStatus.RUNNING, RunStatus.CREATED, RunStatus.WAITING_FOR_MEASUREMENTS) for r in res.runs):
            raise Conflict("wait for the current runs to finish before recovering")
        self._register_adapter(res.spec)
        base_budget = res.spec.run_budget
        if recovery_budget:
            self._extend_run_budget(exp_id, recovery_budget)
        job = {"experiment_id": exp_id, "status": "running", "actions": [], "consecutive_infra": 0,
               "error": None, "started_at": datetime.now(UTC).isoformat(), "finished_at": None,
               "summary": None, "cancel_requested": False,
               "exhausted": set(), "replaced": set(),
               "recovery_budget": recovery_budget, "recovery_replacements": 0,
               "base_budget": base_budget, "budget_blocked": False}
        self._recovery_jobs[exp_id] = job
        self._save_recovery(job)
        self._launch_recovery(exp_id)
        return {"status": "running", "experiment_id": exp_id, "failed": len(failed), "recovery_budget": recovery_budget}

    def _launch_recovery(self, exp_id: str) -> None:
        task = asyncio.create_task(self._recovery_loop(exp_id))
        self._recovery_tasks[exp_id] = task
        task.add_done_callback(lambda _t, e=exp_id: self._recovery_tasks.pop(e, None))

    def _recovery_alive(self, exp_id: str) -> bool:
        job = self._recovery_jobs.get(exp_id)
        return bool(job and job["status"] == "running")

    def recovery_status(self, exp_id: str) -> dict[str, Any]:
        job = self._recovery_jobs.get(exp_id) or self._load_recovery(exp_id)
        if job is None:
            raise NotFound(exp_id)
        return {k: v for k, v in job.items() if k not in ("cancel_requested", "exhausted", "replaced")}

    def recovery_cancel(self, exp_id: str) -> dict[str, Any]:
        job = self._recovery_jobs.get(exp_id)
        if job is None:
            job = self._load_recovery(exp_id)
            if job is None:
                raise NotFound(exp_id)
            if job.get("status") == "running":  # no live controller (e.g. resume failed): close it out
                job["status"] = "cancelled"
                job["finished_at"] = datetime.now(UTC).isoformat()
                self._save_recovery(job)
            return self.recovery_status(exp_id)
        job["cancel_requested"] = True
        return self.recovery_status(exp_id)

    @staticmethod
    def _recovery_outcome(res: ExperimentResult, job: dict[str, Any]) -> str:
        """Terminal status of a recovery controller, computed from the *remaining* failed runs.

        ``completed`` only when no failed run is left. A failed run marked ``recovery=infeasible`` is a
        preserved experimental observation (e.g. a genuine no-completed-lap result), not an unresolved
        fault. Anything else still FAILED means the recovery did not finish its job: ``partial`` for
        unresolved non-infeasible failures, ``budget_exhausted`` when the only thing missing was
        approved replacement budget."""
        failed_runs = [r for r in res.runs if r.status == RunStatus.FAILED]
        if not failed_runs:
            return "completed"
        unresolved = [r for r in failed_runs if (r.metadata or {}).get("recovery") != "infeasible"]
        if unresolved:
            return "partial"
        budget_blocked = job.get("budget_blocked") or any(
            a.get("action") == "infeasible_no_replacement" and "budget" in str(a.get("reason", ""))
            for a in job.get("actions", [])
        )
        return "budget_exhausted" if budget_blocked else "completed_with_infeasible_runs"

    async def _replacement_pool(self, spec: ExperimentSpec, res: ExperimentResult,
                                adapter, seed: int) -> list[dict[str, Any]]:
        """Simulator-valid replacement candidates, largest pool first (a saturated design space
        legitimately yields fewer unseen configurations)."""
        pool: list[dict[str, Any]] = []
        for count in (8, 4, 2, 1):
            try:
                pool = self.svc.designer.random_extension(spec, res.runs, count, seed)
                break
            except Exception:  # noqa: BLE001 - DesignError when the unseen space is exhausted
                continue
        valid: list[dict[str, Any]] = []
        for cfg in pool:
            try:
                await adapter.validate(cfg)
            except Exception:  # noqa: BLE001
                continue
            valid.append(cfg)
        return valid

    @staticmethod
    def _max_abs_coded(spec: ExperimentSpec, cfg: dict[str, Any]) -> float:
        vals = []
        for f in spec.treatment_factors:
            if f.is_numeric:
                try:
                    vals.append(abs(f.encode(cfg[f.name])))
                except (KeyError, TypeError, ValueError, ZeroDivisionError):
                    pass
        return max(vals, default=1.0)

    def _balanced_pick(self, spec: ExperimentSpec, res: ExperimentResult,
                       candidates: list[dict[str, Any]]) -> dict[str, Any]:
        """Screening designs (factorial / fractional / OFAT): pick the candidate that best preserves
        factor balance — the signed sums of every main effect and every two-factor product over the
        existing design plus the candidate stay as close to zero as possible, which keeps the
        fraction's coverage and estimability intact."""
        tf = [f for f in spec.treatment_factors if f.is_numeric]
        if not tf:
            return candidates[0]

        def xvec(cfg: dict[str, Any]) -> dict[str, float]:
            out = {}
            for f in tf:
                try:
                    out[f.name] = f.encode(cfg[f.name])
                except (KeyError, TypeError, ValueError, ZeroDivisionError):
                    return {}
            return out

        mains = {f.name: 0.0 for f in tf}
        pairs = {(a.name, b.name): 0.0 for a, b in itertools.combinations(tf, 2)}
        for r in res.runs:
            x = xvec(r.configuration)
            if not x:
                continue
            for n in mains:
                mains[n] += x[n]
            for (a, b), _ in pairs.items():
                pairs[(a, b)] += x[a] * x[b]

        def score(cfg: dict[str, Any]) -> float:
            x = xvec(cfg)
            if not x:
                return float("inf")
            s = sum(abs(mains[n] + x[n]) for n in mains)
            s += sum(abs(pairs[k] + x[k[0]] * x[k[1]]) for k in pairs)
            return s

        return min(candidates, key=score)

    def _d_optimal_pick(self, spec: ExperimentSpec, res: ExperimentResult,
                        candidates: list[dict[str, Any]]) -> dict[str, Any]:
        """Response-surface designs (CCD / Box-Behnken): pick the candidate maximising the D-optimality
        criterion ``x'(X'X)^-1 x`` of the full quadratic model matrix — the greedy step of a
        D-optimal augmentation."""
        from trialforge.analysis.design_matrix import quadratic_columns

        configs = [r.configuration for r in res.runs]
        if not configs:
            return candidates[0]
        X, _ = quadratic_columns(spec, configs)
        if X.size == 0:
            return candidates[0]
        try:
            a_inv = np.linalg.pinv(X.T @ X)
        except np.linalg.LinAlgError:
            return candidates[0]
        best, best_score = candidates[0], -float("inf")
        for cfg in candidates:
            xc, _ = quadratic_columns(spec, [cfg])
            if xc.size == 0:
                continue
            score = float(xc @ a_inv @ xc.T)
            if score > best_score:
                best, best_score = cfg, score
        return best

    def _choose_replacement(self, spec: ExperimentSpec, res: ExperimentResult,
                            candidates: list[dict[str, Any]], *, prefer_center: bool = False) -> dict[str, Any] | None:
        """Design-aware choice of one replacement configuration from simulator-valid candidates.

        A failed centre point is replaced by a centre-ish candidate when the pool has one, so pure
        error stays estimable. Screening designs keep factor/interaction balance; response-surface
        designs use D-optimal selection; other designs take the first unseen feasible candidate."""
        if not candidates:
            return None
        pool = candidates
        if prefer_center:
            centred = [c for c in candidates if self._max_abs_coded(spec, c) <= 0.25]
            if centred:
                pool = centred
        method = getattr(res.plan, "method", "") or ""
        if method in ("central_composite", "box_behnken"):
            return self._d_optimal_pick(spec, res, pool)
        if method in ("factorial", "fractional_factorial", "ofat"):
            return self._balanced_pick(spec, res, pool)
        return pool[0]

    def _extend_run_budget(self, exp_id: str, extra: int) -> None:
        """Persist an explicitly approved run-budget extension for auto-recovery replacements.

        ``save_experiment`` refuses spec changes once runs exist, so the amended spec is written
        directly and ``spec_hash`` recomputed so integrity checks stay consistent. The extension is
        recorded in ``metadata['recovery_budget_total']``; the design plan and existing runs are
        untouched — only the ceiling on future runs grows."""
        spec = self.repo.get_spec(exp_id)
        spec.run_budget += extra
        meta = dict(spec.metadata or {})
        meta["recovery_budget_total"] = int(meta.get("recovery_budget_total") or 0) + extra
        spec.metadata = meta
        with Session(self.repo.engine) as s, s.begin():
            rec = s.get(ExperimentRecord, exp_id)
            if rec is None:
                raise NotFound(exp_id)
            rec.spec_json, rec.spec_hash = spec.model_dump_json(), spec_hash(spec)
            rec.updated_at = datetime.now(UTC)
        self.svc._spec_overrides[exp_id] = spec

    def _add_recovery_runs(self, exp_id: str, configurations: list[dict[str, Any]], job: dict[str, Any],
                           res: ExperimentResult, *, replaces_run_id: str, failure_class: str | None) -> list:
        """Append replacement runs. The spec's ``run_budget`` already includes this job's approved
        ``recovery_budget`` (persisted by ``_extend_run_budget``); per-job accounting in the loop
        keeps this job inside its own approval."""
        return self.svc.add_runs(
            exp_id, configurations, iteration=self._next_iteration(res), source="auto_recovery",
            record_in_plan=False,
            extra_metadata={"recovery_replaces": replaces_run_id, "failure_class": failure_class})

    async def _recovery_loop(self, exp_id: str) -> None:
        """Drive failed runs through retry / replace / pause until nothing actionable remains."""
        job = self._recovery_jobs[exp_id]
        exhausted: set[str] = job["exhausted"]
        replaced: set[str] = job["replaced"]
        try:
            while True:
                if job["cancel_requested"]:
                    job["status"] = "cancelled"
                    job["finished_at"] = datetime.now(UTC).isoformat()
                    self._save_recovery(job)
                    return
                res = self._result(exp_id)
                spec = res.spec
                active = [r for r in res.runs if r.status in (RunStatus.QUEUED, RunStatus.RUNNING, RunStatus.CREATED, RunStatus.WAITING_FOR_MEASUREMENTS)]
                if active:
                    if any(r.status in (RunStatus.QUEUED, RunStatus.CREATED) for r in active):
                        self.runner.submit(exp_id)
                    try:
                        await self.runner.wait(exp_id)
                    except Exception:  # noqa: BLE001
                        pass
                    continue
                failed = [r for r in res.runs if r.status == RunStatus.FAILED and r.run_id not in exhausted]
                if not failed:
                    job["status"] = self._recovery_outcome(res, job)
                    job["summary"] = self._summary(res)["counts"]
                    job["finished_at"] = datetime.now(UTC).isoformat()
                    self._save_recovery(job)
                    return
                run = failed[0]
                cls = failure_class(run.error)
                action = auto_recovery.decide(cls, run.attempts)
                if cls == "infrastructure":
                    job["consecutive_infra"] = job["consecutive_infra"] + 1 if action == "retry" else 0
                    if job["consecutive_infra"] >= auto_recovery.MAX_CONSECUTIVE_INFRA_FAILURES:
                        action = "pause"
                else:
                    job["consecutive_infra"] = 0
                if action == "exhausted":
                    exhausted.add(run.run_id)
                    job["actions"].append({"run_id": run.run_id, "failure_class": cls, "action": "exhausted", "attempts": run.attempts})
                    self._save_recovery(job)
                    continue
                if action == "pause":
                    job["status"] = "paused"
                    job["error"] = (f"paused at run {run.run_id} ({cls or 'unknown'}): "
                                    f"{(run.error or '')[:300]} — inspect diagnostics before continuing")
                    job["summary"] = self._summary(res)["counts"]
                    job["finished_at"] = datetime.now(UTC).isoformat()
                    self._save_recovery(job)
                    return
                if action == "retry":
                    self.svc.retry_run(exp_id, run.run_id)
                    self.runner.submit(exp_id)
                    job["actions"].append({"run_id": run.run_id, "failure_class": cls, "action": "retry", "attempts": run.attempts})
                    self._save_recovery(job)
                    continue
                # action == "replace": the failure is a property of the configuration; preserve it as an
                # infeasible observation and queue one design-aware replacement candidate.
                stored = next((r for r in self.repo.list_runs(exp_id) if r.run_id == run.run_id), None)
                if stored is not None:
                    stored.metadata = {**stored.metadata, "recovery": "infeasible", "failure_class": cls}
                    self.repo.save_run(stored)
                # Slots under the pre-extension budget are design slots; beyond it only this job's
                # approved recovery_budget may be spent (already persisted into spec.run_budget).
                base = job.get("base_budget")
                if base is None:
                    base = spec.run_budget - int(job.get("recovery_budget") or 0)
                design_left = int(base) - len(res.runs)
                recovery_left = int(job.get("recovery_budget") or 0) - int(job.get("recovery_replacements") or 0)
                can_replace = run.run_id not in replaced and (design_left > 0 or recovery_left > 0)
                replacement = None
                if can_replace:
                    replaced.add(run.run_id)
                    _name, adapter = self.registry.select(spec)
                    seed = (spec.random_seed or 0) + len(res.runs) * 7919 + int(job.get("recovery_replacements") or 0) * 104729
                    pool = await self._replacement_pool(spec, res, adapter, seed)
                    replacement = self._choose_replacement(
                        spec, res, pool,
                        prefer_center=bool((run.metadata or {}).get("center_point")))
                if replacement is None:
                    over_budget = design_left <= 0 and recovery_left <= 0
                    if over_budget:
                        job["budget_blocked"] = True
                    job["actions"].append({"run_id": run.run_id, "failure_class": cls, "action": "infeasible_no_replacement",
                                           "reason": "run budget exhausted" if over_budget else "no valid candidate"})
                    exhausted.add(run.run_id)
                    self._save_recovery(job)
                    continue
                self._add_recovery_runs(exp_id, [replacement], job, res,
                                        replaces_run_id=run.run_id, failure_class=cls)
                if design_left <= 0:
                    job["recovery_replacements"] = int(job.get("recovery_replacements") or 0) + 1
                # the original failure is accounted for by its replacement: do not reprocess it
                exhausted.add(run.run_id)
                job["actions"].append({"run_id": run.run_id, "failure_class": cls, "action": "replace",
                                       "replacement": replacement})
                self.runner.submit(exp_id)
                self._save_recovery(job)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001
            log.exception("auto recovery failed for %s", exp_id)
            job["status"] = "failed"
            job["error"] = f"{type(exc).__name__}: {exc}"
            job["finished_at"] = datetime.now(UTC).isoformat()
            self._save_recovery(job)

    def calibration_status(self, job_id: str) -> dict[str, Any]:
        job = self._calibration_jobs.get(job_id)
        if job is None:
            raise NotFound(job_id)
        return {k: v for k, v in job.items() if k != "cancel_requested"}

    def calibration_cancel(self, job_id: str) -> dict[str, Any]:
        job = self._calibration_jobs.get(job_id)
        if job is None:
            raise NotFound(job_id)
        job["cancel_requested"] = True
        return self.calibration_status(job_id)

    def calibration_proposal(self, job_id: str) -> dict[str, Any]:
        """Proposed safe experimental ranges derived from a finished calibration job.

        For every calibrated parameter the proposal is the tested [low, high] interval when both
        bounds completed a lap; when only one bound produced a measurement the proposal shrinks to
        the interval between the stock value and that bound; a parameter whose bounds both failed
        gets no proposal. Lap-time deltas against the stock baseline are included so the reviewer
        can see what each extreme costs before approving the range."""
        job = self._calibration_jobs.get(job_id)
        if job is None:
            raise NotFound(job_id)
        if job.get("status") != "done":
            raise Conflict("the calibration job has not finished; wait for it to complete")
        steps = job.get("steps") or []
        baseline = next((s for s in steps if s.get("kind") == "baseline" and s.get("status") == "completed"), None)
        base_lt = baseline.get("best_lap_time") if baseline else None
        stock_cfg = (baseline or {}).get("configuration") or {}
        known = self.setup_profile_view(job["car"]).get("parameters", {})

        def pick(name: str, bound: str) -> dict[str, Any] | None:
            return next((s for s in steps if s.get("parameter") == name and s.get("bound") == bound
                         and s.get("status") == "completed" and s.get("best_lap_time") is not None), None)

        parameters: dict[str, Any] = {}
        for name in job.get("parameters") or []:
            low, high = pick(name, "low"), pick(name, "high")
            info = known.get(name) or {}
            lo_v = (low or {}).get("configuration", {}).get(name)
            hi_v = (high or {}).get("configuration", {}).get(name)
            stock = stock_cfg.get(name)
            if lo_v is not None and hi_v is not None:
                smin, smax = min(lo_v, hi_v), max(lo_v, hi_v)
            elif lo_v is not None and stock is not None:
                smin, smax = min(stock, lo_v), max(stock, lo_v)
            elif hi_v is not None and stock is not None:
                smin, smax = min(stock, hi_v), max(stock, hi_v)
            else:
                smin = smax = None
            lo_lt = (low or {}).get("best_lap_time")
            hi_lt = (high or {}).get("best_lap_time")
            parameters[name] = {
                "unit": info.get("unit"), "sim_low": info.get("sim_low"), "sim_high": info.get("sim_high"),
                "tested_low": lo_v, "tested_high": hi_v,
                "low_lap_time": lo_lt, "high_lap_time": hi_lt, "baseline_lap_time": base_lt,
                "low_delta": round(lo_lt - base_lt, 4) if lo_lt is not None and base_lt is not None else None,
                "high_delta": round(hi_lt - base_lt, 4) if hi_lt is not None and base_lt is not None else None,
                "safe_min": smin, "safe_max": smax, "proposed": smin is not None,
            }
        return {"job_id": job_id, "car": job.get("car"), "baseline_lap_time": base_lt, "parameters": parameters}

    # ------------------------------------------------------------------ analysis & optimisation
    def _completed(self, exp_id: str) -> ExperimentResult:
        res = self._result(exp_id)
        if not any(r.status == RunStatus.COMPLETED for r in res.runs):
            raise Conflict("no completed runs yet: execute the experiment first")
        return res

    async def analyse(self, exp_id: str, alpha: float = 0.05, bootstrap: bool = False, model: str = "auto") -> dict:
        res = self._completed(exp_id)
        analysis = await asyncio.to_thread(self.svc.analyse, res, alpha=alpha, bootstrap=bootstrap, model=model)
        fx = narrative.factor_effects(analysis, alpha)
        rec = narrative.recommendation(res, analysis, alpha)
        rows = {r["run_id"]: r for r in self.runs(exp_id)}
        return {
            "alpha": alpha, "summary": self._summary(res), "effects": fx, "recommendation": rec,
            "main_effects": [e.model_dump(mode="json") for e in analysis.main_effects if e.metric == "lap_time"],
            "comparisons": [e.model_dump(mode="json") for e in analysis.effects if e.metric == "lap_time"][:60],
            "interaction_tests": [i.model_dump(mode="json") for i in analysis.interactions if i.metric == "lap_time"],
            "descriptive": analysis.descriptive, "sample_sizes": analysis.sample_sizes, "warnings": analysis.warnings,
            "limitations": [], "assumptions": [],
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
        iteration = self._next_iteration(res)
        if method == "quadratic":
            # confirmation runs: validate each candidate with the simulator and tag it with its prediction
            adapter = self.registry.select(res.spec)[1]
            runs = []
            kept = []
            for rec in recs:
                try:
                    await adapter.validate(rec["configuration"])
                except Exception:  # noqa: BLE001
                    continue
                kept.append(rec)
                runs.extend(self.svc.add_runs(
                    exp_id, [rec["configuration"]], iteration=iteration, source="optimizer:quadratic",
                    record_in_plan=False,
                    extra_metadata={"quadratic_confirmation": True, "predicted_lap_time": rec.get("predicted_value")},
                ))  # fmt: skip
            if not runs:
                raise Conflict("every quadratic recommendation failed simulator validation")
            recs = kept
        else:
            runs = self.svc.add_runs(exp_id, [r["configuration"] for r in recs], iteration=iteration, source=f"optimizer:{method}")
        self._register_adapter(res.spec)
        self.runner.submit(exp_id)
        return {"iteration": iteration, "added_runs": [r.run_id for r in runs], "recommendations": recs}

    # ------------------------------------------------------------------ run extra (append-only statistical augmentation)
    @staticmethod
    def _next_iteration(res: ExperimentResult) -> int:
        """Next sequential iteration number across optimiser and Run-extra additions."""
        return max((r.metadata.get("sequential_iteration") or 0 for r in res.runs), default=0) + 1

    async def _extra_assess(self, res: ExperimentResult, required_df: int | None, target_model: str = "pairwise",
                            require_pure_error: bool = True) -> dict:
        k = len(res.spec.treatment_factors)
        if target_model == "quadratic":
            try:
                analysis = await asyncio.to_thread(self.svc.analysis_engine.analyse, res, model="quadratic")
            except TFValidationError:
                # under-designed: fall back to auto so the assessment can report what is missing
                analysis = await asyncio.to_thread(self.svc.analysis_engine.analyse, res, model="auto")
            fx = narrative.factor_effects(analysis, 0.05)
            return sufficiency.assess_quadratic(fx["model_info"], fx["diagnostics"], k, require_pure_error=require_pure_error)
        analysis = await asyncio.to_thread(self.svc.analysis_engine.analyse, res)
        fx = narrative.factor_effects(analysis, 0.05)
        return sufficiency.assess(fx["model_info"], fx["diagnostics"], k, required_df)

    def _fingerprint(self, exp_id: str) -> dict[str, str]:
        return {"spec": spec_hash(self.repo.get_spec(exp_id)), "plan": self.repo.plan_hash(exp_id),
                "original_runs": self.repo.original_runs_hash(exp_id)}  # fmt: skip

    def _extra_alive(self, exp_id: str) -> bool:
        t = self._extra_tasks.get(exp_id)
        return bool(t and not t.done())

    def _launch_extra(self, exp_id: str, ext_id: str) -> None:
        self._extra_cancel.discard(ext_id)
        job = next((j for j in self.repo.list_extensions(exp_id) if j["extension_id"] == ext_id), {})
        loop = self._run_surface_loop if job.get("target_model") == "quadratic" else self._run_extra_loop
        self._extra_tasks[exp_id] = asyncio.create_task(loop(exp_id, ext_id))

    def _environment_fingerprint(self, spec: ExperimentSpec) -> dict[str, Any]:
        """Simulator/car/track/session settings a response-surface job depends on; a change invalidates it."""
        md = spec.metadata
        return {"car": md.get("car"), "track": md.get("track"), "ai_driver": md.get("ai_driver"),
                "session_type": md.get("session_type"), "laps": md.get("laps"),
                "simulator_version": getattr(self.simulator_status, "version", None)}  # fmt: skip

    async def response_surface_start(self, exp_id: str, batch_size: int = 4, seed: int | None = None,
                                     center_replicates: int = 6) -> dict:
        """Start a quadratic (curvature) augmentation: thin wrapper over ``run_extra_start``."""
        return await self.run_extra_start(exp_id, batch_size=batch_size, seed=seed,
                                          target_model="quadratic", center_replicates=center_replicates)

    async def _surface_start(self, exp_id: str, batch_size: int, seed: int | None, center_replicates: int) -> dict:
        res = self._completed(exp_id)
        if self._extra_alive(exp_id):
            raise Conflict("an augmentation job is already active for this experiment")
        for stale in self.repo.list_extensions(exp_id):
            if stale["status"] == "running":
                self.repo.update_extension(stale["extension_id"], "failed", error="controller not running")
        if any(r.status in (RunStatus.CREATED, RunStatus.QUEUED, RunStatus.RUNNING, RunStatus.WAITING_FOR_MEASUREMENTS) for r in res.runs):
            raise Conflict("wait for the current runs to finish before running extra setups")
        spec = res.spec
        tf = spec.treatment_factors
        if spec.block_factors or not tf or any(f.factor_type != "continuous" for f in tf):
            raise Conflict("curvature analysis requires continuous treatment factors and no block factors")
        remaining = spec.run_budget - len(res.runs)  # failed runs consume budget too
        a = await self._extra_assess(res, None, "quadratic")
        if a["sufficient"]:
            raise Conflict("the experiment already supports the quadratic model")
        needed = max(a["runs_needed"], 1)
        reserve = max(2, needed // 4)
        if remaining < needed + reserve:
            raise Conflict(f"run budget cannot cover the plan: {remaining} slot(s) left (failed runs count), "
                           f"{needed} needed plus a reserve of {reserve} for failures")
        self.require_simulator_available()
        self._register_adapter(spec)
        seed = seed if seed is not None else random.SystemRandom().randrange(2**31)
        count = min(needed + reserve, remaining)
        try:
            points = await asyncio.to_thread(
                self.svc.designer.response_surface_augmentation, spec, res.runs, count, seed, center_replicates)
        except Exception as exc:
            raise Conflict(f"could not build a curvature augmentation plan: {exc}") from exc
        # simulator validation of every planned point before any run is created
        adapter = self.registry.select(spec)[1]
        valid_points = []
        for pt in points:
            try:
                await adapter.validate(pt["configuration"])
            except Exception:  # noqa: BLE001
                continue
            valid_points.append(pt)
        if len(valid_points) < needed:
            raise Conflict(f"only {len(valid_points)} of {len(points)} planned setups passed the simulator's range validation")
        # the combined model matrix must be full rank and well conditioned
        from trialforge.analysis.design_matrix import quadratic_columns
        X, _ = quadratic_columns(spec, [r.configuration for r in res.runs] + [p["configuration"] for p in valid_points])
        rank = int(np.linalg.matrix_rank(X, tol=1e-9)) if X.size else 0
        cond = float(np.linalg.cond(X)) if X.size else np.inf
        if rank < X.shape[1] or not np.isfinite(cond) or cond > 30.0:
            raise Conflict(f"the augmented design is not estimable (rank {rank}/{X.shape[1]}, condition {cond:.1f})")
        ext_id = uuid.uuid4().hex[:12]
        self.repo.create_extension(exp_id, ext_id, {
            "target_model": "quadratic", "required_residual_df": None, "target_observations": a["target_observations"],
            "batch_size": batch_size, "initial_observations": a["valid_observations"], "random_seed": seed, "batches": 0,
            "run_ids": [], "base": self._fingerprint(exp_id), "environment": self._environment_fingerprint(spec),
            "planned_configurations": [{"configuration": p["configuration"], "augmentation_type": p["augmentation_type"],
                                        "centre": p["centre"]} for p in valid_points],
            "next_index": 0, "needed_observations": a["target_observations"], "require_pure_error": True,
            "assessment": a, "error": None,
        })  # fmt: skip
        self._launch_extra(exp_id, ext_id)
        return {"status": "running", "extension_id": ext_id, "current_observations": a["valid_observations"],
                "target_observations": a["target_observations"], "planned_runs": len(valid_points),
                "remaining_budget": remaining, "batch_size": batch_size, "random_seed": seed,
                "augmentation_type": "response_surface"}  # fmt: skip

    async def run_extra_start(self, exp_id: str, min_residual_df: int | None = None, batch_size: int = 4,
                              seed: int | None = None, target_model: str = "pairwise",
                              center_replicates: int = 6) -> dict:
        if target_model == "quadratic":
            return await self._surface_start(exp_id, batch_size, seed, center_replicates)
        res = self._completed(exp_id)
        if self._extra_alive(exp_id):
            raise Conflict("a Run extra job is already active for this experiment")
        for stale in self.repo.list_extensions(exp_id):
            if stale["status"] == "running":  # recorded as running but no live controller: it cannot be resumed any more
                self.repo.update_extension(stale["extension_id"], "failed", error="controller not running")
        if any(r.status in (RunStatus.CREATED, RunStatus.QUEUED, RunStatus.RUNNING, RunStatus.WAITING_FOR_MEASUREMENTS) for r in res.runs):
            raise Conflict("wait for the current runs to finish before running extra setups")
        remaining = res.spec.run_budget - len(res.runs)
        if remaining <= 0:
            raise Conflict("run budget exhausted: Run extra never increases the budget")
        a = await self._extra_assess(res, min_residual_df)
        if a["sufficient"]:
            raise Conflict("the experiment already has enough valid observations for the pairwise model")
        self.require_simulator_available()
        self._register_adapter(res.spec)
        ext_id = uuid.uuid4().hex[:12]
        seed = seed if seed is not None else random.SystemRandom().randrange(2**31)
        self.repo.create_extension(exp_id, ext_id, {
            "target_model": "pairwise", "required_residual_df": a["required_residual_df"], "target_observations": a["target_observations"],
            "batch_size": batch_size, "initial_observations": a["valid_observations"], "random_seed": seed, "batches": 0,
            "run_ids": [], "base": self._fingerprint(exp_id), "assessment": a, "error": None,
        })  # fmt: skip
        self._launch_extra(exp_id, ext_id)
        return {"status": "running", "extension_id": ext_id, "current_observations": a["valid_observations"],
                "target_observations": a["target_observations"], "runs_to_add": min(a["runs_needed"], remaining),
                "remaining_budget": remaining, "batch_size": batch_size, "random_seed": seed}  # fmt: skip

    async def _extra_finish(self, exp_id: str, ext_id: str, status: str, **kw) -> None:
        try:
            res = self._result(exp_id)
            if any(r.status == RunStatus.COMPLETED for r in res.runs):
                job = next((j for j in self.repo.list_extensions(exp_id) if j["extension_id"] == ext_id), {})
                model = "quadratic" if job.get("target_model") == "quadratic" else "auto"
                await asyncio.to_thread(self.svc.analyse, res, model=model)  # appends a new analysis version
        except Exception:  # noqa: BLE001
            log.exception("final analysis after Run extra failed")
        self.repo.update_extension(ext_id, status, **kw)

    @staticmethod
    def _centre_runs_deterministic(res: ExperimentResult) -> bool | None:
        """True when the completed centre replicates all report the same lap time (deterministic simulator)."""
        vals = []
        for r in res.runs:
            if r.status == RunStatus.COMPLETED and (r.metadata or {}).get("augmentation_type") == "center_replicate":
                o = narrative.run_outcomes(r)
                if "lap_time" in o:
                    vals.append(o["lap_time"])
        if len(vals) < 2:
            return None
        return max(vals) - min(vals) <= 1e-12

    async def _run_surface_loop(self, exp_id: str, ext_id: str) -> None:
        """Quadratic augmentation: execute the persisted plan in batches until the model is sufficient."""
        try:
            while True:
                job = next(j for j in self.repo.list_extensions(exp_id) if j["extension_id"] == ext_id)
                if self.runner.is_running(exp_id):
                    try:
                        await self.runner.wait(exp_id)
                    except Exception:  # noqa: BLE001
                        pass
                if ext_id in self._extra_cancel:
                    return await self._extra_finish(exp_id, ext_id, "cancelled")
                res = self._result(exp_id)
                if any(r.status in (RunStatus.QUEUED, RunStatus.CREATED) for r in res.runs):
                    self.runner.submit(exp_id)
                    continue
                if self._fingerprint(exp_id) != job["base"]:
                    return await self._extra_finish(exp_id, ext_id, "integrity_error",
                                                    error="original experiment data changed during curvature analysis")
                spec = res.spec
                if self._environment_fingerprint(spec) != job.get("environment"):
                    return await self._extra_finish(exp_id, ext_id, "environment_changed",
                                                    error="simulator or session settings changed since the plan was made")
                plan = list(job.get("planned_configurations") or [])
                next_index = int(job.get("next_index", 0))
                # deterministic simulator: zero centre variance -> LOF not estimable, drop remaining replicates
                det = self._centre_runs_deterministic(res)
                if det is True and job.get("require_pure_error", True):
                    plan = [p for i, p in enumerate(plan) if i < next_index or p.get("augmentation_type") != "center_replicate"]
                    job = {**job, "planned_configurations": plan, "require_pure_error": False}
                    self.repo.update_extension(ext_id, planned_configurations=plan, require_pure_error=False)
                a = await self._extra_assess(res, None, "quadratic", require_pure_error=job.get("require_pure_error", True))
                self.repo.update_extension(ext_id, assessment=a)
                if a["sufficient"]:
                    return await self._extra_finish(exp_id, ext_id, "completed")
                remaining = spec.run_budget - len(res.runs)
                if remaining <= 0:
                    return await self._extra_finish(exp_id, ext_id, "budget_exhausted")
                take = plan[next_index:next_index + int(job.get("batch_size", 4))]
                if not take:
                    return await self._extra_finish(exp_id, ext_id, "budget_exhausted",
                                                    error="augmentation plan exhausted before the model became estimable")
                iteration = self._next_iteration(res)
                new_runs = self.svc.add_runs(
                    exp_id, [pt["configuration"] for pt in take], iteration=iteration,
                    source="response_surface_augmentation", record_in_plan=False,
                    extra_metadata=[{"extension_id": ext_id, "augmentation_type": pt["augmentation_type"],
                                     "centre": pt["centre"], "planned_index": next_index + i,
                                     "extension_seed": job["random_seed"]} for i, pt in enumerate(take)],
                )
                self.repo.update_extension(ext_id, next_index=next_index + len(take),
                                           run_ids=job["run_ids"] + [r.run_id for r in new_runs])
                self._register_adapter(spec)
                self.runner.submit(exp_id)
                await self.runner.wait(exp_id)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001
            log.exception("Curvature analysis failed for %s", exp_id)
            self.repo.update_extension(ext_id, "failed", error=str(exc))

    async def _run_extra_loop(self, exp_id: str, ext_id: str) -> None:
        try:
            while True:
                job = next(j for j in self.repo.list_extensions(exp_id) if j["extension_id"] == ext_id)
                if self.runner.is_running(exp_id):  # recovered or in-flight runs must finish before anything is added
                    try:
                        await self.runner.wait(exp_id)
                    except Exception:  # noqa: BLE001
                        pass
                if ext_id in self._extra_cancel:
                    return await self._extra_finish(exp_id, ext_id, "cancelled")
                res = self._result(exp_id)
                if any(r.status in (RunStatus.QUEUED, RunStatus.CREATED) for r in res.runs):
                    self.runner.submit(exp_id)
                    continue
                if self._fingerprint(exp_id) != job["base"]:
                    return await self._extra_finish(exp_id, ext_id, "integrity_error", error="original experiment data changed during Run extra")
                a = await self._extra_assess(res, job["required_residual_df"])
                self.repo.update_extension(ext_id, assessment=a)
                if a["sufficient"]:
                    return await self._extra_finish(exp_id, ext_id, "completed")
                remaining = res.spec.run_budget - len(res.runs)
                if remaining <= 0:
                    return await self._extra_finish(exp_id, ext_id, "budget_exhausted")
                n = min(job["batch_size"], remaining, max(a["runs_needed"], 1))
                batch_seed = job["random_seed"] + job["batches"]
                pool = self.svc.designer.random_extension(res.spec, res.runs, n * 3, batch_seed)
                adapter = self.registry.select(res.spec)[1]
                valid: list[dict] = []
                for cfg in pool:  # the car's own setup-file ranges, checked before any run is created
                    try:
                        await adapter.validate(cfg)
                    except Exception:  # noqa: BLE001
                        continue
                    valid.append(cfg)
                    if len(valid) == n:
                        break
                if len(valid) < n:
                    return await self._extra_finish(exp_id, ext_id, "failed", error=f"only {len(valid)} of {n} candidate setups passed the simulator's range validation")
                runs = self.svc.add_runs(
                    exp_id, valid, iteration=self._next_iteration(res), source="run_extra", record_in_plan=False,
                    extra_metadata={"extension_id": ext_id, "extension_seed": batch_seed, "sampling_method": "uniform_random"},
                )  # fmt: skip
                self.repo.update_extension(ext_id, batches=job["batches"] + 1, run_ids=job["run_ids"] + [r.run_id for r in runs])
                self._register_adapter(res.spec)
                self.runner.submit(exp_id)
                await self.runner.wait(exp_id)
        except asyncio.CancelledError:
            raise  # shutdown: the job stays 'running' in the database and resumes at the next startup
        except Exception as exc:  # noqa: BLE001
            log.exception("Run extra failed for %s", exp_id)
            self.repo.update_extension(ext_id, "failed", error=str(exc))

    async def run_extra_status(self, exp_id: str, target_model: str | None = None) -> dict:
        res = self._result(exp_id)
        jobs = self.repo.list_extensions(exp_id)
        if target_model is not None:
            jobs = [j for j in jobs if j.get("target_model", "pairwise") == target_model]
        job = jobs[-1] if jobs else None
        runs = res.runs
        extra = [r for r in runs if is_extension_run(r.metadata) and (job is None or r.metadata.get("extension_id") == job["extension_id"])]
        k = len(res.spec.treatment_factors)
        tm = (job or {}).get("target_model") or target_model or "pairwise"
        a = (job or {}).get("assessment") if job and job["status"] == "running" else None
        if a is None and any(r.status == RunStatus.COMPLETED for r in runs):
            a = await self._extra_assess(res, (job or {}).get("required_residual_df"), tm,
                                         require_pure_error=(job or {}).get("require_pure_error", True))
        if a is None:
            a = (sufficiency.assess_quadratic(None, None, k) if tm == "quadratic"
                 else sufficiency.assess(None, None, k, (job or {}).get("required_residual_df")))
        valid = sum(r.status == RunStatus.COMPLETED for r in runs)
        remaining = res.spec.run_budget - len(runs)
        busy = any(r.status in (RunStatus.QUEUED, RunStatus.RUNNING, RunStatus.WAITING_FOR_MEASUREMENTS) for r in runs)
        status = job["status"] if job else "idle"
        return {
            "status": status, "extension_id": job["extension_id"] if job else None, "error": (job or {}).get("error"),
            "target_model": tm,
            "target_observations": a["target_observations"], "model_parameters": a["model_parameters"],
            "required_residual_df": a["required_residual_df"], "valid_observations": valid,
            "initial_observations": (job or {}).get("initial_observations", valid),
            "completed_extra_runs": sum(r.status == RunStatus.COMPLETED for r in extra),
            "failed_extra_runs": sum(r.status in (RunStatus.FAILED, RunStatus.CANCELLED) for r in extra),
            "queued_runs": sum(r.status in (RunStatus.QUEUED, RunStatus.CREATED) for r in runs),
            "batch": (job or {}).get("batches", 0), "batch_size": (job or {}).get("batch_size", 4),
            "remaining_budget": remaining, "sufficient": a["sufficient"], "missing": a["missing"],
            "residual_df": a["residual_df"], "rank": a["rank"], "n_parameters": a["n_parameters"],
            "condition_number": a["condition_number"], "interactions_included": a["interactions_included"],
            "can_run_extra": status != "running" and not busy and remaining > 0 and not a["sufficient"] and valid > 0,
            "integrity_ok": status != "integrity_error",
        }  # fmt: skip

    async def run_extra_cancel(self, exp_id: str) -> dict:
        self._result(exp_id)
        for job in self.repo.list_extensions(exp_id):
            if job["status"] == "running":
                self._extra_cancel.add(job["extension_id"])
                if not self._extra_alive(exp_id):
                    self.repo.update_extension(job["extension_id"], "cancelled")
        if self._extra_alive(exp_id):
            await self.svc.cancel(exp_id)  # queued and in-flight runs stop; completed runs are kept
        return await self.run_extra_status(exp_id)

    def optimisation_history(self, exp_id: str) -> list[dict]:
        self._result(exp_id)
        return [r.model_dump(mode="json") for r in self.repo.list_recommendations(exp_id)]

    async def recommendation(self, exp_id: str) -> dict:
        res = self._completed(exp_id)
        analysis = await asyncio.to_thread(self.svc.analysis_engine.analyse, res)
        return narrative.recommendation(res, analysis)

    # ------------------------------------------------------------------ reports
    @staticmethod
    def _quadratic_section(res: ExperimentResult, analysis) -> dict | None:
        """Stationary point, curvature diagnostics and confirmation-run errors for a quadratic analysis."""
        reg = next((r for r in analysis.regression if any(t.endswith("^2") for t in r.terms)), None)
        if reg is None:
            return None
        tf = [f for f in res.spec.treatment_factors if f.factor_type == "continuous"]
        coef = {c.term: c.estimate for c in reg.coefficients}
        k = len(tf)
        b = np.array([coef.get(f.name, 0.0) for f in tf])
        B = np.zeros((k, k))
        for i, f in enumerate(tf):
            B[i, i] = coef.get(f"{f.name}^2", 0.0)
        for i, a in enumerate(tf):
            for j, c in enumerate(tf):
                if j > i:
                    B[i, j] = B[j, i] = coef.get(f"{a.name}:{c.name}", coef.get(f"{c.name}:{a.name}", 0.0)) / 2.0
        stationary, classification = None, "not_applicable"
        if k and np.all(np.abs(np.linalg.eigvalsh(B)) > 1e-12):
            try:
                xs = np.linalg.solve(2.0 * B, -b)
                if np.all(np.abs(xs) <= 1.0 + 1e-9):
                    xs = np.clip(xs, -1.0, 1.0)
                    ev = np.linalg.eigvalsh(B)
                    classification = "minimum" if ev.min() > 1e-9 else ("maximum" if ev.max() < -1e-9 else "saddle")
                    stationary = {"coded": {f.name: float(xs[i]) for i, f in enumerate(tf)},
                                  "real": {f.name: float(f.decode(float(xs[i]))) for i, f in enumerate(tf)},
                                  "classification": classification, "inside_bounds": True}
                else:
                    stationary = {"coded": {f.name: float(np.clip(xs[i], -1, 1)) for i, f in enumerate(tf)},
                                  "real": {f.name: float(f.decode(float(np.clip(xs[i], -1, 1)))) for i, f in enumerate(tf)},
                                  "classification": "outside_bounds", "inside_bounds": False}
            except np.linalg.LinAlgError:
                pass
        mi = reg.diagnostics.get("model_info") or {}
        confirmations = []
        for r in res.runs:
            if r.status == RunStatus.COMPLETED and r.metadata.get("predicted_lap_time") is not None:
                o = narrative.run_outcomes(r)
                if "lap_time" in o:
                    confirmations.append({"run_id": r.run_id, "predicted": r.metadata["predicted_lap_time"],
                                          "measured": o["lap_time"], "error": o["lap_time"] - r.metadata["predicted_lap_time"]})
        return {"metric": reg.metric, "stationary_point": stationary, "model_info": mi,
                "diagnostics": {k2: reg.diagnostics.get(k2) for k2 in ("r_squared", "adjusted_r_squared", "condition_number", "residual_df")},
                "confirmations": confirmations}  # fmt: skip

    async def report(self, exp_id: str) -> dict:
        res = self._completed(exp_id)
        # reports reuse the model of the latest analysis version; they never silently revert to "auto"
        analyses = self.repo.list_analyses(exp_id)
        model = getattr(analyses[-1], "analysis_model", "auto") if analyses else "auto"
        analysis = await asyncio.to_thread(self.svc.analyse, res, model=model or "auto")
        report = await asyncio.to_thread(self.svc.report, res, analysis)
        rec = narrative.recommendation(res, analysis)
        report_json = report.model_dump(mode="json")
        report_json.pop("limitations", None)
        report_json.pop("assumptions", None)
        return {
            "report": report_json,
            "recommendation": rec,
            "effects": rec["effects"],
            "synthetic_notice": notice_for(mode_of(res.spec)),
            "notice": notice_for(mode_of(res.spec)),
            "source_label": self._provenance(res),
            "analysis_model": analysis.analysis_model,
            "quadratic": self._quadratic_section(res, analysis),
        }

    async def report_html(self, exp_id: str) -> str:
        data = await self.report(exp_id)
        res = self._result(exp_id)
        runs = self.runs(exp_id)
        design = self.design_view(res)
        return report_html.render(res.spec.name, res.spec.hypothesis, data["recommendation"], design, runs, data["effects"], data["report"], mode_of(res.spec), quad=data.get("quadratic"))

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

    async def delete(self, exp_id: str) -> dict:
        """Permanently delete an experiment: cancel any active work, unregister its adapter, remove every stored row
        and its Speed Dreams run directory. An unknown or foreign id is a 404 (``NotFound``)."""
        res = self._result(exp_id)
        spec = res.spec
        await self.runner.cancel(exp_id)  # idempotent: marks non-terminal runs cancelled and waits for the task
        rec_task = self._recovery_tasks.pop(exp_id, None)
        if rec_task is not None:
            rec_task.cancel()  # a live recovery controller must not rewrite the job file after deletion
        if spec.adapter_name:
            self.registry.unregister(spec.adapter_name)
            self._sd_adapters = [a for a in self._sd_adapters if a.metadata.name != spec.adapter_name]
        self.repo.delete_experiment(exp_id, adapter_name=spec.adapter_name)
        self._recovery_jobs.pop(exp_id, None)
        self._recovery_path(exp_id).unlink(missing_ok=True)
        shutil.rmtree(self.data_dir / "speed-dreams-runs" / exp_id, ignore_errors=True)
        return {"deleted": exp_id}

    def delete_supported(self) -> bool:
        return True

    @staticmethod
    def is_active(status: str) -> bool:
        return status in (ExperimentStatus.RUNNING.value, ExperimentStatus.QUEUED.value)
