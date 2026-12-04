"""SDK adapter that runs one Speed Dreams practice session per run (an open-source simulator, not Formula 1).

Per run (``execute_run``), in this order:

1. return the cached response when ``run_id`` was already executed (Requirement 3.8, no process is started);
2. validate the configuration against the car's own Setup_File ranges (Requirement 5.5, nothing is written);
3. create a fresh, empty Run_Directory under ``runs_root`` (never under the user's Speed Dreams directory):

   * ``datadir/``: a private data tree. Every entry is a symlink to the install except the one car file
     ``cars/models/<car>/<car>.xml``, which is written with the configuration (Discovery 2.5, ``-dd``);
   * ``localdir/config/raceman/<session>.xml``: the Session_Config, the install's stock ``practice.xml`` with
     track, lap count and robot rewritten (Discovery 2.3: ``-s`` accepts only stock race manager names);

4. start the runner, wait, and turn ``timed_out``, a non-zero exit or a missing or unparseable result file
   into an ``AdapterError`` (the runner does not judge success: a failed session exits 0, Discovery 2.3);
5. parse the result and build the measurements, unmodified (Requirement 3.10).

The Simulation_Seed is a pure function of ``run_id`` (``simulation_seed``). Speed Dreams has no seed
parameter (Discovery 2.8), so the seed is recorded in the response metadata and nothing else.

Retry behaviour. ``validate`` failures (configuration, missing car, track or robot) are never retried by the
SDK. Failures raised from ``execute_run`` are retried by the SDK loop whatever their type, so the error classes
carry a ``retryable`` attribute that states the design's intent (non-zero exit, timeout and a result
with no completed lap: True; missing or unparseable result, missing metric: False).
"""

from __future__ import annotations

import asyncio
import hashlib
import os
import re
import shutil
import signal
import xml.etree.ElementTree as ET
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from trialforge import (
    AdapterCapabilities,
    AdapterError,
    AdapterMetadata,
    ExecutionContext,
    ExecutionResponse,
    ExecutionStatusResponse,
    Measurement,
    MeasurementResponse,
)

from f1lab.adapters.speed_dreams.factor_mapping import FactorMapping
from f1lab.adapters.speed_dreams.result_parser import (
    LAP_TIME_UNIT,
    MS_TO_KMH,
    SPEED_SOURCE_UNIT,
    TOP_SPEED_UNIT,
    NoCompletedLapError,
    ParsedResult,
    parse_result,
)
from f1lab.adapters.speed_dreams.runner import RunHandle, Runner
from f1lab.adapters.speed_dreams.status import REASON_VERSION, SUPPORTED_VERSIONS, SimulatorStatus, driver_module_dir
from f1lab.adapters.speed_dreams.validation import validate_configuration

DEFAULT_RUN_TIMEOUT_S = 120.0  # Discovery 2.9
SUPPORTED_SESSION_TYPES = ("practice",)
_SAFE_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")
_LOG_TAIL_LINES = 20


class SpeedDreamsError(AdapterError):
    """``AdapterError`` that states whether a retry could help (design error table).

    ``failure_kind`` is a stable machine-readable category (``timeout``, ``engine_abort``,
    ``engine_exit``, ``driver_preparation``, ``no_completed_lap``, ``missing_result``,
    ``invalid_result``, ``cancelled``) so callers can tell an infeasible configuration apart from an
    infrastructure fault without parsing the message.
    """

    def __init__(self, message: str, *, retryable: bool = False, failure_kind: str | None = None) -> None:
        super().__init__(message)
        self.retryable = retryable
        self.failure_kind = failure_kind


def simulation_seed(run_id: str) -> int:
    """Pure function of ``run_id`` alone (Requirement 4.5): the first 32 bits of its SHA-256."""
    return int.from_bytes(hashlib.sha256(run_id.encode("utf-8")).digest()[:4], "big")


def _tail(*paths: Path) -> str:
    lines: list[str] = []
    for p in paths:
        try:
            lines += p.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            continue
    return "\n".join(lines[-_LOG_TAIL_LINES:])


def _link(src: Path, dst: Path) -> None:
    dst.symlink_to(src.resolve())


def _linkable(name: str) -> bool:
    """Whether ``name`` can be recreated as a symlink on any filesystem.

    The install directory can accumulate junk entries whose names contain control bytes or undecodable
    characters (``'\\udcba\\'\\r'`` etc.); filesystems behind Docker Desktop's bind mounts reject them
    with EPERM. They are never part of a stock Speed Dreams install, so they are skipped."""
    return name.isprintable()


class SpeedDreamsAdapter:
    """Concurrency-safe, idempotent adapter; one instance per experiment (car, track and laps are fixed)."""

    def __init__(
        self,
        name: str,
        *,
        runner: Runner,
        factor_mapping: FactorMapping,
        runs_root: Path | str,
        car: str,
        track: str,
        laps: int,
        ai_driver: str,
        session_type: str = "practice",
        status: SimulatorStatus | None = None,
        version: str | None = None,
        run_timeout_seconds: float = DEFAULT_RUN_TIMEOUT_S,
        max_concurrency: int | None = None,
    ) -> None:
        if session_type not in SUPPORTED_SESSION_TYPES:
            raise AdapterError(f"unsupported session type '{session_type}'; use one of {SUPPORTED_SESSION_TYPES}")
        if isinstance(laps, bool) or not isinstance(laps, int) or laps < 1:
            raise AdapterError(f"laps must be a whole number of at least 1, got {laps!r}")
        for label, value in (("car", car), ("track", track), ("AI driver", ai_driver)):
            if not isinstance(value, str) or not _SAFE_NAME.fullmatch(value):
                raise AdapterError(f"{label} '{value}' is not a valid name")
        self.runner = runner
        self.mapping = factor_mapping
        self.runs_root = Path(runs_root)
        self.car, self.track, self.laps = car, track, laps
        self.ai_driver, self.session_type = ai_driver, session_type
        self.sim_status = status
        self.version = version or (status.version if status is not None else None) or "unknown"
        self.run_timeout_seconds = run_timeout_seconds
        self.source = f"simulation {self.version}"
        self.metadata = AdapterMetadata(
            name=name,
            version="1.0",
            domain="motorsport setup",
            synthetic=False,
            description="Racing simulation (open source, not Formula 1)",
            tags=("f1lab", "speed_dreams"),
        )
        self.capabilities = AdapterCapabilities(
            immediate_execution=True,
            concurrent=True,
            max_concurrency=max_concurrency if max_concurrency is not None else min(os.cpu_count() or 1, 4),
            cancellation=True,
            retryable=True,
            idempotent=True,
            resumable=False,  # Discovery 2.8: a re-run (2 to 11 s) is cheaper than resuming
        )
        self._cache: dict[str, ExecutionResponse] = {}
        self._locks: dict[str, asyncio.Lock] = {}
        self._active: dict[str, RunHandle] = {}
        self._prepared: ExecutionContext | None = None

    # -- validation ------------------------------------------------------------------------
    def missing_items(self) -> list[str]:
        """Every car, track, robot or installation item the adapter needs and cannot find."""
        data = self.mapping.datadir
        missing: list[str] = []
        if self.sim_status is not None and not self.sim_status.installed:
            missing.append(f"engine installation ({self.sim_status.reason or 'not installed'})")
        if not self.mapping.setup_path(self.car).is_file():
            missing.append(f"car '{self.car}'")
        if self._track_category() is None:
            missing.append(f"track '{self.track}'")
        if not (data / "drivers" / self.ai_driver).is_dir():
            missing.append(f"AI driver '{self.ai_driver}'")
        else:
            modules = driver_module_dir(data)
            if modules is not None and not (modules / self.ai_driver / f"{self.ai_driver}.so").is_file():
                missing.append(f"AI driver '{self.ai_driver}' (no robot module)")
        if not (data / "config" / "raceman" / f"{self.session_type}.xml").is_file():
            missing.append(f"session template config/raceman/{self.session_type}.xml")
        return missing

    def _track_category(self) -> str | None:
        tracks = self.mapping.datadir / "tracks"
        try:
            for cat in sorted(tracks.iterdir()):
                if (cat / self.track).is_dir():
                    return cat.name
        except OSError:
            return None
        return None

    def _check_installation(self) -> None:
        """Requirements 7.7 and 7.8: name the path, or the found and the supported versions."""
        st = self.sim_status
        if st is None or st.installed:
            return
        if st.reason == REASON_VERSION:
            raise SpeedDreamsError(
                f"engine version {st.version or 'unknown'} is not supported; "
                f"supported versions: {', '.join(SUPPORTED_VERSIONS)}"
            )
        if st.reason in ("executable missing", "not executable"):
            raise SpeedDreamsError(f"engine is not installed: {st.executable_path or '(no path configured)'}")
    async def validate(self, config: dict[str, Any]) -> None:
        self._check_installation()
        missing = self.missing_items()
        if missing:
            raise SpeedDreamsError("engine is missing: " + ", ".join(missing))
        validate_configuration(self.car, config, self.mapping)

    # -- protocol: prepare / execute -------------------------------------------------------
    async def prepare(self, context: ExecutionContext) -> None:
        self._prepared = context

    async def execute(self, config: dict[str, Any]) -> ExecutionResponse:
        ctx = self._prepared
        if ctx is None:
            raise SpeedDreamsError("execute() called before prepare()")
        return await self.execute_run(ctx.model_copy(update={"configuration": dict(config)}))

    async def collect_result(self, run_id: str) -> MeasurementResponse:
        raise AdapterError("this adapter completes immediately; nothing to collect")

    async def status(self, handle: str) -> ExecutionStatusResponse:
        if handle in self._active:
            return ExecutionStatusResponse(state="running")
        if handle in self._cache:
            return ExecutionStatusResponse(state="completed")
        return ExecutionStatusResponse(state="unknown", detail="no run in memory for this handle")

    async def cancel(self, run_id: str) -> None:
        handle = self._active.get(run_id)
        if handle is not None:
            await self.runner.cancel(handle)

    async def shutdown(self) -> None:
        for handle in list(self._active.values()):
            await self.runner.cancel(handle)
        hook = getattr(self.runner, "shutdown", None)
        if hook is not None:
            await hook()

    # -- execution -------------------------------------------------------------------------
    def run_directory(self, experiment_id: str, run_id: str, attempt: int = 1) -> Path:
        for label, value in (("experiment id", experiment_id), ("run id", run_id)):
            if not _SAFE_NAME.fullmatch(value):
                raise SpeedDreamsError(f"{label} '{value}' cannot be used as a directory name")
        leaf = run_id if attempt <= 1 else f"{run_id}-attempt{attempt}"
        return self.runs_root / experiment_id / leaf

    async def execute_run(self, ctx: ExecutionContext) -> ExecutionResponse:
        lock = self._locks.setdefault(ctx.run_id, asyncio.Lock())
        async with lock:
            cached = self._cache.get(ctx.run_id)
            if cached is not None:
                return cached.model_copy(deep=True)
            response = await self._run(ctx)
            self._cache[ctx.run_id] = response
            return response.model_copy(deep=True)

    async def _run(self, ctx: ExecutionContext) -> ExecutionResponse:
        await self.validate(ctx.configuration)  # before any directory exists (Requirement 5.5)
        run_dir = self.run_directory(ctx.experiment_id, ctx.run_id, ctx.attempt)
        self._refuse_user_directory(run_dir)
        await asyncio.to_thread(self._build_run_directory, run_dir, ctx.configuration)
        handle = await self.runner.start(run_dir, self.session_type, self.run_timeout_seconds, car=self.car)
        self._active[ctx.run_id] = handle
        try:
            try:
                outcome = await self.runner.wait(handle)
            except asyncio.CancelledError:
                await self.runner.cancel(handle)
                raise
        finally:
            self._active.pop(ctx.run_id, None)
        if outcome.timed_out:
            raise SpeedDreamsError(
                f"run timed out after {self.run_timeout_seconds:g} seconds",
                retryable=True, failure_kind="timeout",
            )
        if outcome.cancelled:
            raise SpeedDreamsError("run was cancelled", retryable=False, failure_kind="cancelled")
        if outcome.exit_code != 0:
            # SIGABRT (-6) is an engine-level abort, usually deterministic for a given setup or
            # installation: capture the diagnostics but do not spend retries on the same configuration.
            abort = outcome.exit_code == -signal.SIGABRT
            raise SpeedDreamsError(
                f"engine exited with status {outcome.exit_code}; last output:\n"
                f"{_tail(outcome.stdout_path, outcome.stderr_path)}",
                retryable=not abort,
                failure_kind="engine_abort" if abort else "engine_exit",
            )
        try:
            parsed = await asyncio.to_thread(parse_result, run_dir)  # AdapterError names the path or parse error
        except AdapterError as exc:
            # The session ran to completion but left no usable result (e.g. the driver was eliminated for
            # "too long to finish the lap", or the engine wrote an empty result file). The cause is in the
            # simulator's own log, so attach its tail. A missing lap is usually a difficult setup, but the
            # AI driver can also fail intermittently, so the configured retries still apply.
            kind = self._result_failure_kind(exc, outcome)
            raise SpeedDreamsError(
                f"{exc}; last output:\n{_tail(outcome.stdout_path, outcome.stderr_path)}",
                retryable=isinstance(exc, NoCompletedLapError),
                failure_kind=kind,
            ) from exc
        requested = ctx.metadata.get("requested_metrics")
        measurements = self._measurements(ctx.run_id, parsed, requested)
        return ExecutionResponse(
            completed=True,
            measurements=measurements,
            metadata={
                "synthetic": False,
                "simulator": self.source,
                "version": self.version,
                "car": self.car,
                "track": self.track,
                "run_dir": str(run_dir),
                "simulation_seed": simulation_seed(ctx.run_id),
            },
        )

    _NO_LAP_SIGNATURES = (
        "too long to finish the lap",
        "did not finish",
        "no completed lap",
        "eliminated",
        "no competitor",
    )

    @classmethod
    def _result_failure_kind(cls, exc: AdapterError, outcome) -> str:
        """Classify a missing/unusable result: a completed session with no lap is a setup problem,
        a missing file with no such evidence is an unexplained simulator fault."""
        if isinstance(exc, NoCompletedLapError):
            return "no_completed_lap"
        if "not found" not in str(exc).lower():
            return "invalid_result"
        tail = _tail(outcome.stdout_path, outcome.stderr_path).lower()
        if any(sig in tail for sig in cls._NO_LAP_SIGNATURES):
            return "no_completed_lap"
        return "missing_result"

    def _refuse_user_directory(self, run_dir: Path) -> None:
        user_dir = (Path.home() / ".speed-dreams-2").resolve()
        resolved = run_dir.resolve()
        if resolved == user_dir or user_dir in resolved.parents:
            raise SpeedDreamsError(f"Run_Directory {run_dir} is inside the user's data directory {user_dir}")

    # -- Run_Directory ---------------------------------------------------------------------
    def _build_run_directory(self, run_dir: Path, config: dict[str, Any]) -> None:
        if run_dir.exists():
            shutil.rmtree(run_dir)  # a Run_Directory always starts empty
        run_dir.mkdir(parents=True)
        self._build_private_datadir(run_dir / "datadir", config)
        self._write_session_config(run_dir)

    def _build_private_datadir(self, private: Path, config: dict[str, Any]) -> None:
        """Symlink every install entry except the one car file, which is written with the configuration."""
        data = self.mapping.datadir
        private.mkdir()
        for entry in data.iterdir():
            if entry.name != "cars" and _linkable(entry.name):
                _link(entry, private / entry.name)
        cars = private / "cars"
        cars.mkdir()
        for entry in (data / "cars").iterdir():
            if entry.name != "models" and _linkable(entry.name):
                _link(entry, cars / entry.name)
        models = cars / "models"
        models.mkdir()
        for entry in (data / "cars" / "models").iterdir():
            if entry.name != self.car and _linkable(entry.name):
                _link(entry, models / entry.name)
        car_dir = models / self.car
        car_dir.mkdir()
        for entry in (data / "cars" / "models" / self.car).iterdir():
            if entry.name != f"{self.car}.xml" and _linkable(entry.name):
                _link(entry, car_dir / entry.name)
        self.mapping.write_setup_file(self.car, dict(config), car_dir / f"{self.car}.xml")

    def _write_session_config(self, run_dir: Path) -> None:
        """Rewrite the stock race manager file in the run's own localdir (Discovery 2.3)."""
        template = self.mapping.datadir / "config" / "raceman" / f"{self.session_type}.xml"
        try:
            tree = ET.parse(template)
        except (ET.ParseError, OSError) as exc:
            raise SpeedDreamsError(f"session template {template} cannot be read: {exc}") from exc
        root = tree.getroot()

        def section(parent: ET.Element, name: str) -> ET.Element:
            for el in parent.findall("section"):
                if el.get("name") == name:
                    return el
            raise SpeedDreamsError(f"session template {template} lacks section '{name}'")

        def set_attr(parent: ET.Element, tag: str, name: str, value: str) -> None:
            for el in parent.findall(tag):
                if el.get("name") == name:
                    el.set("val", value)
                    return
            ET.SubElement(parent, tag, {"name": name, "val": value})

        track = section(section(root, "Tracks"), "1")
        set_attr(track, "attstr", "name", self.track)
        set_attr(track, "attstr", "category", self._track_category() or "")
        set_attr(section(root, "Practice"), "attnum", "laps", str(self.laps))
        driver = section(section(root, "Drivers"), "1")
        set_attr(driver, "attstr", "module", self.ai_driver)
        set_attr(driver, "attnum", "idx", "0")
        path = run_dir / "localdir" / "config" / "raceman" / f"{self.session_type}.xml"
        path.parent.mkdir(parents=True)
        body = ET.tostring(root, encoding="unicode")
        path.write_text(
            '<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE params SYSTEM "params.dtd">\n' + body + "\n",
            encoding="utf-8",
        )

    # -- measurements ----------------------------------------------------------------------
    def _measurements(self, run_id: str, parsed: ParsedResult, requested: list[str] | None) -> list[Measurement]:
        def want(metric: str) -> bool:
            return not requested or metric in requested

        start = datetime.now(UTC)
        out: list[Measurement] = []
        elapsed = 0.0
        for lap in parsed.laps:
            elapsed += lap.time_s
            if lap.damages is None:  # events cannot be recorded honestly without it (Requirement 6.7)
                raise SpeedDreamsError(f"result is missing metric damages for lap {lap.lap}")
            if want("lap_time"):
                out.append(
                    Measurement(
                        run_id=run_id, metric="lap_time", value=lap.time_s, unit=LAP_TIME_UNIT,
                        timestamp=start + timedelta(seconds=elapsed), source=self.source,
                        metadata={
                            "synthetic": False, "lap": lap.lap, "events": list(lap.events),
                            "damages": lap.damages, "damages_unit": "damage points",
                        },
                    )
                )  # fmt: skip
        if want("top_speed"):
            if parsed.top_speed is None:
                raise SpeedDreamsError("result is missing metric top_speed")
            raw = max(lap.top_speed for lap in parsed.laps if lap.top_speed is not None)
            out.append(
                Measurement(
                    run_id=run_id, metric="top_speed", value=parsed.top_speed, unit=TOP_SPEED_UNIT,
                    raw_value=raw, raw_unit=SPEED_SOURCE_UNIT, timestamp=start, source=self.source,
                    metadata={
                        "synthetic": False, "original_unit": SPEED_SOURCE_UNIT, "factor": MS_TO_KMH,
                        "events": sorted({e for lap in parsed.laps for e in lap.events}),
                    },
                )
            )  # fmt: skip
        return out
