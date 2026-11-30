"""Simulator status probe for Speed Dreams (Requirements 9.1, 9.4, 9.6, 9.7, 9.9, 7.8).

``SimulatorStatusProbe.check`` answers "is Speed Dreams usable?" without starting a session. The only
process it runs is ``<executable> --version`` (Discovery: prints ``Speed Dreams v2.4.2``), which prints and
exits; it reads the data directory with ``os.scandir`` and writes nothing.

Executable: a non-empty ``SPEED_DREAMS_BIN`` wins over the settings field (Requirement 7.1).
Data directory: the configured one, else derived from the executable by the Flatpak layout of the
Discovery_Findings (``<app>/games/speed-dreams-2`` -> ``<app>/share/games/speed-dreams-2``) and the usual
system locations.

On failure there is exactly one reason, the first that applies in the order ``executable missing``,
``not executable``, ``version unsupported``, ``data directory missing``, and the car, track and AI driver
lists are empty. A check that takes longer than ``timeout_s`` reports ``check timed out`` with the time of
the attempt and keeps the fields of the previous successful result.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime
from pathlib import Path

ENV_BIN = "SPEED_DREAMS_BIN"
DEFAULT_TIMEOUT_S = 5.0
# Discovery_Findings: the only version measured end to end (Speed Dreams v2.4.2, Flathub).
SUPPORTED_VERSIONS: tuple[str, ...] = ("2.4.2",)

REASON_MISSING = "executable missing"
REASON_NOT_EXECUTABLE = "not executable"
REASON_VERSION = "version unsupported"
REASON_DATA_DIR = "data directory missing"
REASON_TIMEOUT = "check timed out"

_VERSION_RE = re.compile(r"v?(\d+(?:\.\d+)+)")
_DATA_SUBPATH = Path("share") / "games" / "speed-dreams-2"
_SYSTEM_DATA_DIRS = (Path("/usr/share/games/speed-dreams-2"), Path("/usr/local/share/games/speed-dreams-2"))


@dataclass(frozen=True)
class SimulatorStatus:
    installed: bool
    version: str | None
    executable_path: str | None
    checked_at: datetime  # ISO 8601 with offset
    reason: str | None  # first applicable reason, or "check timed out"
    cars: list[str] = field(default_factory=list)
    tracks: list[str] = field(default_factory=list)
    ai_drivers: list[str] = field(default_factory=list)

    @property
    def checked_at_iso(self) -> str:
        return self.checked_at.isoformat()


def _now() -> datetime:
    return datetime.now().astimezone()


def _subdirs(path: Path) -> list[str]:
    try:
        with os.scandir(path) as it:
            return sorted(e.name for e in it if e.is_dir() and not e.name.startswith("."))
    except OSError:
        return []


def driver_module_dir(data: Path) -> Path | None:
    """The directory holding the compiled robot modules for a data directory.

    A data directory sits at ``<prefix>/share/games/speed-dreams-2`` while the modules sit at
    ``<prefix>/lib/games/speed-dreams-2/drivers/<module>/<module>.so`` (the Flatpak layout). Some
    ``drivers/`` subdirectories are data only — personas or templates with no ``.so`` — and the
    simulator can never instantiate them ("No competitor in this race"). Returns ``None`` when the
    module directory cannot be located, in which case callers keep the unfiltered listing."""
    candidate = data.parent.parent.parent / "lib" / "games" / "speed-dreams-2" / "drivers"
    return candidate if candidate.is_dir() else None


class SimulatorStatusProbe:
    """Read-only probe; never starts a Speed Dreams session (Requirement 9.9)."""

    def __init__(
        self,
        executable: str | os.PathLike[str] | None = None,
        *,
        datadir: str | os.PathLike[str] | None = None,
        supported_versions: Sequence[str] = SUPPORTED_VERSIONS,
        clock: Callable[[], datetime] = _now,
    ) -> None:
        self.executable = str(executable) if executable else ""
        self.datadir = Path(datadir) if datadir else None
        self.supported_versions = tuple(supported_versions)
        self._clock = clock
        self.last_success: SimulatorStatus | None = None

    # -- configuration ---------------------------------------------------------------------
    def configured_path(self) -> str:
        env = os.environ.get(ENV_BIN, "")
        return env if env.strip() else self.executable

    def _locate(self, configured: str) -> tuple[str | None, str | None]:
        """Return (path, failure reason). Only the first applicable reason is returned."""
        if not configured:
            return None, REASON_MISSING
        if os.sep in configured or (os.altsep and os.altsep in configured):
            if not os.path.exists(configured):
                return None, REASON_MISSING
            if not os.path.isfile(configured) or not os.access(configured, os.X_OK):
                return None, REASON_NOT_EXECUTABLE
            return os.path.abspath(configured), None
        found = shutil.which(configured)
        if found is None:
            return None, REASON_MISSING
        return os.path.abspath(found), None

    def _data_dir(self, exe: str) -> Path | None:
        if self.datadir is not None:
            return self.datadir if self.datadir.is_dir() else None
        candidates: list[Path] = []
        for p in (Path(exe), Path(os.path.realpath(exe))):
            candidates.append(p.parent.parent / _DATA_SUBPATH)
        candidates.extend(_SYSTEM_DATA_DIRS)
        return next((c for c in candidates if c.is_dir()), None)

    @staticmethod
    def _read_version(exe: str, timeout_s: float) -> tuple[str | None, bool, bool]:
        """Run ``exe --version``. Returns (version, timed_out, could_not_execute)."""
        try:
            proc = subprocess.Popen(
                [exe, "--version"],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                errors="replace",
                start_new_session=True,
            )
        except OSError:
            return None, False, True
        try:
            out, _ = proc.communicate(timeout=max(timeout_s, 0.0))
        except subprocess.TimeoutExpired:
            try:
                os.killpg(proc.pid, 9)
            except OSError:
                proc.kill()
            proc.communicate()
            return None, True, False
        match = _VERSION_RE.search(out or "")
        return (match.group(1) if match else None), False, False

    # -- check -----------------------------------------------------------------------------
    def check(self, timeout_s: float = DEFAULT_TIMEOUT_S) -> SimulatorStatus:
        started = time.monotonic()
        attempted_at = self._clock()
        configured = self.configured_path()

        def failure(reason: str, version: str | None = None, path: str | None = None) -> SimulatorStatus:
            return SimulatorStatus(False, version, path or configured or None, attempted_at, reason, [], [], [])

        exe, reason = self._locate(configured)
        if exe is None:
            return failure(reason or REASON_MISSING)

        version, timed_out, cannot_run = self._read_version(exe, timeout_s)
        if timed_out:
            return self._timed_out(attempted_at, configured)
        if cannot_run:
            return failure(REASON_NOT_EXECUTABLE, path=exe)
        if version is None or version not in self.supported_versions:
            return failure(REASON_VERSION, version, exe)

        data = self._data_dir(exe)
        if data is None:
            return failure(REASON_DATA_DIR, version, exe)

        # The simulator ignores a car directory without its <car>/<car>.xml Setup_File
        # (GfCars::list); the selector lists only cars the simulator would accept.
        models = data / "cars" / "models"
        cars = sorted(d for d in _subdirs(models) if (models / d / f"{d}.xml").is_file())
        tracks = sorted(t for cat in _subdirs(data / "tracks") for t in _subdirs(data / "tracks" / cat))
        # Robot modules are the drivers/ subdirectories except the human player and the
        # network driver, which cannot compete in a solo session. When the compiled-module
        # directory is visible, data-only entries (no <module>.so, e.g. 'urbanski') are
        # excluded: the simulator cannot instantiate them. Robot rosters
        # (<module>/<module>.xml) are generated per localdir at runtime, so they are not
        # required to exist in the data directory.
        modules = driver_module_dir(data)
        drivers = [
            d for d in _subdirs(data / "drivers")
            if d not in ("human", "networkhuman")
            and (modules is None or (modules / d / f"{d}.so").is_file())
        ]
        if time.monotonic() - started > timeout_s:
            return self._timed_out(attempted_at, configured)
        status = SimulatorStatus(True, version, exe, attempted_at, None, cars, tracks, drivers)
        self.last_success = status
        return status

    def _timed_out(self, attempted_at: datetime, configured: str) -> SimulatorStatus:
        previous = self.last_success
        if previous is not None:
            return replace(previous, checked_at=attempted_at, reason=REASON_TIMEOUT)
        return SimulatorStatus(False, None, configured or None, attempted_at, REASON_TIMEOUT, [], [], [])
