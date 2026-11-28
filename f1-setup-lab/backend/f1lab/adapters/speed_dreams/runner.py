"""Runner abstraction for the Speed Dreams adapter (Requirements 11.1, 7.6).

``Runner`` is the small protocol the adapter depends on: ``start``, ``wait``, ``cancel``, ``kill``.
``FakeRunner`` implements it without a subprocess, display or network. It writes the files a real
Speed Dreams v2.4.2 text-only practice session writes (Discovery 2.6):

* ``<run_dir>/localdir/results/practice/results-<date>-<time>.xml``, shaped like the captured fixture
  ``result_practice_jarama_3laps.xml`` (``Results/<Track>/Results/Practice/<lap>/{time, best lap time,
  top speed, bottom speed, damages}``);
* ``<run_dir>/stdout.log`` and ``<run_dir>/stderr.log``.

Failure behaviour follows the findings: a failed session exits 0 and writes no result file, so
``crash=True`` writes no result file and an error line in the log, and returns the configured exit code
(default 0). A delay longer than the timeout reports ``timed_out`` and writes no result file.

``RealRunner`` starts the real executable (Requirements 7.1 to 7.7, 4.10) with the command line measured in
Discovery 2.3::

    speed-dreams-2 -lc <run_dir>/localdir -s <raceman> -x -tl 3 -ts stdout   [-dd <datadir>]

It needs no display and no ``xvfb-run`` (the text-only session ran with no X server). Findings it relies on:
a failed session also exits 0 and a session can hang, so the exit code alone says nothing about success (the
adapter checks the result file) and the per-run timeout always kills the whole process group.
"""
from __future__ import annotations

import asyncio
import contextlib
import os
import shutil
import signal
import time
import xml.etree.ElementTree as ET
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Protocol, runtime_checkable
from xml.sax.saxutils import quoteattr

from trialforge import AdapterError

ENV_BIN = "SPEED_DREAMS_BIN"
DEFAULT_TIMEOUT_S = 600.0
MIN_TIMEOUT_S = 10.0
MAX_TIMEOUT_S = 3600.0
GRACE_S = 10.0  # graceful stop, then kill the process group
SHUTDOWN_REAP_S = 3.0  # time allowed to reap after the final SIGKILL (10 + 3 < 15 s)

# Values measured in the captured baseline run (car sc-cavallo-360, track jarama, simplix robot).
_BASE_LAP_TIMES = (108.884, 104.552, 104.538)
_BASE_TOP_SPEEDS = (65.1216, 67.0674, 67.085)
_BASE_BOTTOM_SPEEDS = (10.3848, 14.6066, 14.6071)


@dataclass(frozen=True)
class RunHandle:
    """Opaque reference to a started run."""

    run_dir: Path
    raceman: str
    timeout_s: float
    started_at: float = field(default_factory=time.monotonic)
    run_token: int = 0


@dataclass(frozen=True)
class RunOutcome:
    """What a finished run left behind. ``exit_code`` is -9 when the run was killed."""

    exit_code: int
    duration_s: float
    stdout_path: Path
    stderr_path: Path
    timed_out: bool = False
    cancelled: bool = False


@runtime_checkable
class Runner(Protocol):
    async def start(self, run_dir: Path, raceman: str, timeout_s: float) -> RunHandle: ...

    async def wait(self, handle: RunHandle) -> RunOutcome: ...

    async def cancel(self, handle: RunHandle) -> None: ...

    async def kill(self, handle: RunHandle) -> None: ...


def _pad(values: Sequence[float], laps: int) -> list[float]:
    out = list(values)[:laps]
    while len(out) < laps:
        out.append(out[-1])
    return out


def _laps_from_raceman(run_dir: Path, raceman: str) -> int | None:
    """Read ``Practice/laps`` from the Session_Config in the run's localdir, when one was written."""
    name = Path(raceman).name
    path = Path(raceman) if Path(raceman).suffix == ".xml" and Path(raceman).is_file() else (
        run_dir / "localdir" / "config" / "raceman" / (name if name.endswith(".xml") else f"{name}.xml")
    )
    try:
        root = ET.parse(path).getroot()
    except (OSError, ET.ParseError):
        return None
    for section in root.iter("section"):
        if section.get("name") == "Practice":
            for att in section.findall("attnum"):
                if att.get("name") == "laps":
                    try:
                        return max(1, int(float(att.get("val", ""))))
                    except ValueError:
                        return None
    return None


class FakeRunner:
    """Runner that writes fixture-shaped result and log files; no subprocess, display or network."""

    def __init__(
        self,
        *,
        delay_s: float = 0.0,
        exit_code: int = 0,
        crash: bool = False,
        laps: int = 3,
        track: str = "Jarama",
        car: str = "Cavallo 360",
        driver: str = "Hinato Yamamoto",
        lap_times: Sequence[float] = _BASE_LAP_TIMES,
        top_speeds: Sequence[float] = _BASE_TOP_SPEEDS,
        damages: Sequence[float] = (0,),
        race_type: str = "practice",
    ) -> None:
        if delay_s < 0 or laps < 1 or not lap_times or not top_speeds or not damages:
            raise ValueError("delay_s must be >= 0, laps >= 1 and value sequences non-empty")
        self.delay_s = delay_s
        self.exit_code = exit_code
        self.crash = crash
        self.laps = laps
        self.track = track
        self.car = car
        self.driver = driver
        self.lap_times = tuple(lap_times)
        self.top_speeds = tuple(top_speeds)
        self.damages = tuple(damages)
        self.race_type = race_type
        self.started: list[RunHandle] = []
        self._counter = 0
        self._stop: dict[int, asyncio.Event] = {}
        self._killed: dict[int, bool] = {}

    async def start(self, run_dir: Path, raceman: str, timeout_s: float) -> RunHandle:
        run_dir = Path(run_dir)
        run_dir.mkdir(parents=True, exist_ok=True)
        self._counter += 1
        handle = RunHandle(run_dir=run_dir, raceman=raceman, timeout_s=timeout_s, run_token=self._counter)
        self._stop[handle.run_token] = asyncio.Event()
        self._killed[handle.run_token] = False
        (run_dir / "stdout.log").write_text(
            f"00:00:00.000 Default  Info    Fake Speed Dreams session '{raceman}' started\n", encoding="utf-8"
        )
        (run_dir / "stderr.log").write_text("", encoding="utf-8")
        self.started.append(handle)
        return handle

    async def wait(self, handle: RunHandle) -> RunOutcome:
        stop = self._stop[handle.run_token]
        stdout, stderr = handle.run_dir / "stdout.log", handle.run_dir / "stderr.log"
        timed_out = self.delay_s > handle.timeout_s
        sleep_for = handle.timeout_s if timed_out else self.delay_s
        interrupted = False
        try:
            await asyncio.wait_for(stop.wait(), timeout=sleep_for)
            interrupted = True
        except TimeoutError:
            interrupted = False
        duration = max(0.0, time.monotonic() - handle.started_at)
        if interrupted:
            self._append(stdout, "Session interrupted\n")
            code = -9 if self._killed[handle.run_token] else -15
            return RunOutcome(code, duration, stdout, stderr, cancelled=True)
        if timed_out:
            self._append(stdout, "Session did not end before the timeout\n")
            return RunOutcome(-9, duration, stdout, stderr, timed_out=True)
        if self.crash:
            self._append(stdout, "Default  Error   No competitor in this race : cancelled\n")
            self._append(stderr, "fake crash\n")
            return RunOutcome(self.exit_code, duration, stdout, stderr)
        laps = _laps_from_raceman(handle.run_dir, handle.raceman) or self.laps
        out_dir = handle.run_dir / "localdir" / "results" / self.race_type
        out_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y-%m-%d-%H-%M")
        (out_dir / f"results-{stamp}.xml").write_text(self._result_xml(laps), encoding="utf-8")
        self._append(stdout, "Exiting normally from Speed Dreams.\n")
        return RunOutcome(self.exit_code, duration, stdout, stderr)

    async def cancel(self, handle: RunHandle) -> None:
        self._stop[handle.run_token].set()

    async def kill(self, handle: RunHandle) -> None:
        self._killed[handle.run_token] = True
        self._stop[handle.run_token].set()

    @staticmethod
    def _append(path: Path, text: str) -> None:
        with path.open("a", encoding="utf-8") as fh:
            fh.write(text)

    def _result_xml(self, laps: int) -> str:
        times = _pad(self.lap_times, laps)
        tops = _pad(self.top_speeds, laps)
        bottoms = _pad(_BASE_BOTTOM_SPEEDS, laps)
        dmg = _pad(self.damages, laps)
        rows = []
        for i in range(laps):
            rows.append(
                f'        <section name="{i + 1}">\n'
                f'          <attnum name="time" val="{times[i]:g}"/>\n'
                f'          <attnum name="best lap time" val="{min(times[: i + 1]):g}"/>\n'
                f'          <attnum name="top speed" val="{tops[i]:g}"/>\n'
                f'          <attnum name="bottom speed" val="{bottoms[i]:g}"/>\n'
                f'          <attnum name="damages" val="{dmg[i]:g}"/>\n'
                "        </section>\n"
            )
        return (
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            '<params name="Results">\n'
            '  <section name="Header">\n'
            f'    <attnum name="date" val="{time.time():g}"/>\n'
            "  </section>\n"
            '  <section name="Current">\n'
            '    <attnum name="current track" val="1"/>\n'
            '    <attnum name="current race" val="1"/>\n'
            '    <attnum name="current driver" val="1"/>\n'
            "  </section>\n"
            f"  <section name={quoteattr(self.track)}>\n"
            '    <section name="Drivers">\n'
            '      <section name="1">\n'
            '        <attstr name="dll name" val="simplix"/>\n'
            '        <attnum name="index" val="0"/>\n'
            '        <attnum name="extended" val="0"/>\n'
            "      </section>\n"
            "    </section>\n"
            '    <section name="Results">\n'
            f"      <section name={quoteattr(self.race_type.capitalize())}>\n"
            f"        <attstr name=\"driver name\" val={quoteattr(self.driver)}/>\n"
            f"        <attstr name=\"car\" val={quoteattr(self.car)}/>\n"
            + "".join(rows)
            + "      </section>\n"
            "    </section>\n"
            "  </section>\n"
            "</params>\n"
        )


@dataclass
class _Live:
    proc: asyncio.subprocess.Process
    pgid: int
    stopped: bool = False  # cancel, kill or shutdown was requested
    outcome: RunOutcome | None = None
    reaper: asyncio.Task[None] | None = None


class RealRunner:
    """Runs the real Speed Dreams executable in its own process group, one localdir per run.

    ``executable`` is the settings field; a non-empty ``SPEED_DREAMS_BIN`` environment variable wins over it
    (Requirement 7.1). ``datadir`` is passed as ``-dd`` when given. ``grace_s`` is the time between the
    graceful stop (SIGTERM) and the kill (SIGKILL) of the process group (Requirements 7.3, 7.4); the timeout
    range is 10 to 3600 seconds (Requirement 7.2) and ``min_timeout_s`` exists so tests can use short runs.
    """

    def __init__(
        self,
        executable: str | os.PathLike[str] | None = None,
        *,
        datadir: str | os.PathLike[str] | None = None,
        grace_s: float = GRACE_S,
        min_timeout_s: float = MIN_TIMEOUT_S,
        max_timeout_s: float = MAX_TIMEOUT_S,
    ) -> None:
        self.executable = str(executable) if executable else ""
        self.datadir = Path(datadir) if datadir else None
        self.grace_s = grace_s
        self.min_timeout_s = min_timeout_s
        self.max_timeout_s = max_timeout_s
        self._counter = 0
        self._live: dict[int, _Live] = {}

    # -- configuration ---------------------------------------------------------------------
    def configured_path(self) -> str:
        env = os.environ.get(ENV_BIN, "")
        return env if env.strip() else self.executable

    def resolve_executable(self) -> str:
        """Return the executable to run, or raise ``AdapterError`` 'Speed Dreams is not installed: <path>'."""
        configured = self.configured_path()
        found = None
        if configured:
            if os.sep in configured or (os.altsep and os.altsep in configured):
                found = configured if os.path.isfile(configured) and os.access(configured, os.X_OK) else None
            else:
                found = shutil.which(configured)
        if found is None:
            raise AdapterError(f"Speed Dreams is not installed: {configured or '(no path configured)'}")
        return found

    def command(self, exe: str, run_dir: Path, raceman: str) -> list[str]:
        cmd = [exe, "-lc", str(run_dir / "localdir"), "-s", raceman, "-x", "-tl", "3", "-ts", "stdout"]
        private = run_dir / "datadir"  # a run's private data tree (the adapter writes the car setup there)
        datadir = private if private.is_dir() else self.datadir
        if datadir is not None:
            cmd += ["-dd", str(datadir)]
        return cmd

    # -- Runner protocol -------------------------------------------------------------------
    async def start(self, run_dir: Path, raceman: str, timeout_s: float) -> RunHandle:
        if isinstance(timeout_s, bool) or not (self.min_timeout_s <= timeout_s <= self.max_timeout_s):
            raise AdapterError(
                f"run timeout {timeout_s} s is outside the allowed range {self.min_timeout_s:g} to "
                f"{self.max_timeout_s:g} seconds"
            )
        exe = self.resolve_executable()
        run_dir = Path(run_dir)
        (run_dir / "localdir").mkdir(parents=True, exist_ok=True)
        cmd = self.command(exe, run_dir, raceman)
        try:
            with (run_dir / "stdout.log").open("wb") as out, (run_dir / "stderr.log").open("wb") as err:
                proc = await asyncio.create_subprocess_exec(
                    *cmd, stdin=asyncio.subprocess.DEVNULL, stdout=out, stderr=err,
                    cwd=run_dir, start_new_session=True,
                )
        except (FileNotFoundError, PermissionError, NotADirectoryError) as exc:
            raise AdapterError(f"Speed Dreams is not installed: {self.configured_path() or exe} ({exc})") from exc
        except OSError as exc:
            raise AdapterError(f"Speed Dreams could not be started: {exe} ({exc})") from exc
        self._counter += 1
        handle = RunHandle(run_dir=run_dir, raceman=raceman, timeout_s=timeout_s, run_token=self._counter)
        self._live[handle.run_token] = _Live(proc=proc, pgid=proc.pid)  # new session: pgid == pid
        return handle

    async def wait(self, handle: RunHandle) -> RunOutcome:
        live = self._live[handle.run_token]
        if live.outcome is not None:
            return live.outcome
        remaining = max(0.0, handle.timeout_s - (time.monotonic() - handle.started_at))
        timed_out = False
        try:
            await asyncio.wait_for(asyncio.shield(live.proc.wait()), timeout=remaining)
        except TimeoutError:
            if live.proc.returncode is None and not live.stopped:
                timed_out = True
                live.stopped = True
                self._signal(live, signal.SIGTERM)
                await self._reap(live, self.grace_s)
            else:  # stopped by cancel or kill just as the timeout fired
                await live.proc.wait()
        except asyncio.CancelledError:
            self._signal(live, signal.SIGKILL)  # the waiting task is gone: leave no orphan behind
            raise
        # Sweep survivors of the group (children of a leader that exited on its own).
        self._signal(live, signal.SIGKILL)
        if live.reaper is not None:
            live.reaper.cancel()
        code = live.proc.returncode if live.proc.returncode is not None else -9
        live.outcome = RunOutcome(
            exit_code=code,
            duration_s=max(0.0, time.monotonic() - handle.started_at),
            stdout_path=handle.run_dir / "stdout.log",
            stderr_path=handle.run_dir / "stderr.log",
            timed_out=timed_out,
            cancelled=live.stopped and not timed_out,
        )
        return live.outcome

    async def cancel(self, handle: RunHandle) -> None:
        """Graceful stop now; kill the process group ``grace_s`` seconds later (Requirement 7.4)."""
        live = self._live.get(handle.run_token)
        if live is None or live.outcome is not None:
            return
        live.stopped = True
        self._signal(live, signal.SIGTERM)
        if live.reaper is None:
            live.reaper = asyncio.ensure_future(self._reap(live, self.grace_s))

    async def kill(self, handle: RunHandle) -> None:
        live = self._live.get(handle.run_token)
        if live is None or live.outcome is not None:
            return
        live.stopped = True
        self._signal(live, signal.SIGKILL)

    async def shutdown(self) -> None:
        """Terminate every started process and its children, in under 15 seconds (Requirement 7.5)."""
        lives = [lv for lv in self._live.values() if lv.outcome is None]
        for lv in lives:
            lv.stopped = True
            self._signal(lv, signal.SIGTERM)
        await asyncio.gather(*(self._reap(lv, min(self.grace_s, 10.0), SHUTDOWN_REAP_S) for lv in lives))

    # -- internals -------------------------------------------------------------------------
    @staticmethod
    def _signal(live: _Live, sig: signal.Signals) -> None:
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.killpg(live.pgid, sig)

    async def _reap(self, live: _Live, grace_s: float, final_s: float = SHUTDOWN_REAP_S) -> None:
        """Wait up to ``grace_s`` for the leader, then SIGKILL the whole group and reap the leader."""
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(asyncio.shield(live.proc.wait()), timeout=grace_s)
        self._signal(live, signal.SIGKILL)
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(asyncio.shield(live.proc.wait()), timeout=final_s)
