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
NON_ROBOT_MODULES = frozenset({"human", "networkhuman"})  # cannot compete in a solo session
WARMUP_ATTEMPTS = 5  # roster generation is flaky (~4 of 9 fresh localdirs stay empty, Discovery 3.3);
                    # an empty roster file blocks regeneration, so it is deleted before each retry
WARMUP_TIMEOUT_S = 90.0


class DriverPreparationError(AdapterError):
    """The AI-driver roster could not be resolved before the real session; a fresh run directory can help."""

    retryable = True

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
    async def start(self, run_dir: Path, raceman: str, timeout_s: float, car: str | None = None) -> RunHandle: ...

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

    async def start(self, run_dir: Path, raceman: str, timeout_s: float, car: str | None = None) -> RunHandle:
        run_dir = Path(run_dir)
        run_dir.mkdir(parents=True, exist_ok=True)
        self._counter += 1
        handle = RunHandle(run_dir=run_dir, raceman=raceman, timeout_s=timeout_s, run_token=self._counter)
        self._stop[handle.run_token] = asyncio.Event()
        self._killed[handle.run_token] = False
        (run_dir / "stdout.log").write_text(
            f"00:00:00.000 Default  Info    Fake session '{raceman}' started\n", encoding="utf-8"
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
        self._append(stdout, "Exiting normally.\n")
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
        template_dir: str | os.PathLike[str] | None = None,
        grace_s: float = GRACE_S,
        min_timeout_s: float = MIN_TIMEOUT_S,
        max_timeout_s: float = MAX_TIMEOUT_S,
    ) -> None:
        self.executable = str(executable) if executable else ""
        self.datadir = Path(datadir) if datadir else None
        self.template_dir = Path(template_dir) if template_dir else None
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
        """Return the executable to run, or raise ``AdapterError`` 'engine is not installed: <path>'."""
        configured = self.configured_path()
        found = None
        if configured:
            if os.sep in configured or (os.altsep and os.altsep in configured):
                found = configured if os.path.isfile(configured) and os.access(configured, os.X_OK) else None
            else:
                found = shutil.which(configured)
        if found is None:
            raise AdapterError(f"engine is not installed: {configured or '(no path configured)'}")
        return found

    def command(self, exe: str, run_dir: Path, raceman: str) -> list[str]:
        cmd = [exe, "-lc", str(run_dir / "localdir"), "-s", raceman, "-x", "-tl", "3", "-ts", "stdout"]
        private = run_dir / "datadir"  # a run's private data tree (the adapter writes the car setup there)
        datadir = private if private.is_dir() else self.datadir
        if datadir is not None:
            cmd += ["-dd", str(datadir)]
        return cmd

    # -- robot driver preparation ---------------------------------------------------------
    # A robot's name is generated per localdir (<localdir>/drivers/<module>/<module>.xml,
    # "Robots/index/<idx>") and the session config needs it as "driver name"; the stock
    # value ("Player") makes the session fail with "Driver not found". A fresh localdir
    # only gets the roster after warm-up launches at the default trace level (with -tl 3
    # it stays empty, Discovery 2.6), so start() warms the localdir and patches the name.
    @staticmethod
    def _session_config(run_dir: Path, raceman: str) -> Path:
        name = Path(raceman).name
        return run_dir / "localdir" / "config" / "raceman" / (name if name.endswith(".xml") else f"{name}.xml")

    @staticmethod
    def _att(section: ET.Element, tag: str, name: str) -> str | None:
        for el in section.findall(tag):
            if el.get("name") == name:
                return el.get("val")
        return None

    @staticmethod
    def _robot_needs(root: ET.Element) -> list[dict[str, str | None]]:
        """Driver entries whose module is a robot: {"section", "module", "idx"}."""
        needs: list[dict[str, str | None]] = []
        for dsec in root.iter("section"):
            if dsec.get("name") != "Drivers":
                continue
            for drv in dsec.findall("section"):
                module = RealRunner._att(drv, "attstr", "module")
                if not module or module in NON_ROBOT_MODULES:
                    continue
                needs.append({"section": drv.get("name"), "module": module,
                              "idx": RealRunner._att(drv, "attnum", "idx") or "0"})
        return needs

    @staticmethod
    def _roster_name_in(path: Path, idx: str) -> str | None:
        try:
            root = ET.parse(path).getroot()
        except (OSError, ET.ParseError):
            return None
        for robots in root.iter("section"):
            if robots.get("name") != "Robots":
                continue
            for index in robots.findall("section"):
                if index.get("name") != "index":
                    continue
                for cand in index.findall("section"):
                    if cand.get("name") == idx:
                        name = RealRunner._att(cand, "attstr", "name")
                        if name:
                            return name
        return None

    def _roster_name(self, localdir: Path, module: str, idx: str) -> str | None:
        return self._roster_name_in(localdir / "drivers" / module / f"{module}.xml", idx)

    def _template_driver_dir(self, module: str, idx: str) -> Path | None:
        """A known-good ``drivers/<module>/`` tree (roster plus per-robot files) captured
        from an earlier warm-up, if any. Driver resolution needs the whole tree, not only
        the roster xml."""
        if self.template_dir is None:
            return None
        path = self.template_dir / module
        roster = path / f"{module}.xml"
        return path if roster.is_file() and self._roster_name_in(roster, idx) is not None else None

    def _install_driver_tree(self, localdir: Path, module: str, idx: str) -> bool:
        """Replace the run's ``drivers/<module>/`` with the template tree after warm-up.
        Seeding before the first launch does not work: the simulator regenerates the
        roster on a localdir's first launch and discards what was put there."""
        template = self._template_driver_dir(module, idx)
        if template is None:
            return False
        dst = localdir / "drivers" / module
        try:
            if dst.exists():
                shutil.rmtree(dst)
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copytree(template, dst)
        except OSError:
            return False
        return True

    def _save_driver_tree_template(self, localdir: Path, module: str, idx: str) -> None:
        if self.template_dir is None:
            return
        src = localdir / "drivers" / module
        if not src.is_dir() or self._roster_name(localdir, module, idx) is None:
            return
        try:
            self.template_dir.mkdir(parents=True, exist_ok=True)
            dst = self.template_dir / module
            if dst.exists():
                return  # keep the first captured roster: it is the pinned driver for all later runs
            shutil.copytree(src, dst)
        except OSError:
            pass

    async def _warm_up(self, exe: str, run_dir: Path, raceman: str, attempt: int) -> None:
        """One launch without ``-tl`` (the robot roster is only generated at the default
        trace level). The session itself may fail; the roster is the point."""
        localdir = run_dir / "localdir"
        cmd = [exe, "-lc", str(localdir), "-s", raceman, "-x", "-ts", "stdout"]
        private = run_dir / "datadir"
        datadir = private if private.is_dir() else self.datadir
        if datadir is not None:
            cmd += ["-dd", str(datadir)]
        try:
            with (run_dir / f"warmup-{attempt}.log").open("wb") as out, \
                    (run_dir / f"warmup-{attempt}.err").open("wb") as err:
                proc = await asyncio.create_subprocess_exec(
                    *cmd, stdin=asyncio.subprocess.DEVNULL, stdout=out, stderr=err,
                    cwd=run_dir, start_new_session=True,
                )
        except OSError:
            return
        try:
            await asyncio.wait_for(asyncio.shield(proc.wait()), timeout=WARMUP_TIMEOUT_S)
        except TimeoutError:
            self._signal(_Live(proc=proc, pgid=proc.pid), signal.SIGKILL)
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(asyncio.shield(proc.wait()), timeout=SHUTDOWN_REAP_S)

    async def _prepare_robot_drivers(self, exe: str, run_dir: Path, raceman: str, car: str | None = None) -> None:
        cfg = self._session_config(run_dir, raceman)
        try:
            root = ET.parse(cfg).getroot()
        except (OSError, ET.ParseError):
            return  # no session config (e.g. tests): nothing to prepare
        needs = self._robot_needs(root)
        if not needs:
            return
        localdir = run_dir / "localdir"
        for attempt in range(1, WARMUP_ATTEMPTS + 1):
            pending = [n for n in needs if self._roster_name(localdir, str(n["module"]), str(n["idx"])) is None]
            if not pending:
                break
            for n in pending:  # an empty roster file is never regenerated: remove it first
                with contextlib.suppress(OSError):
                    (localdir / "drivers" / str(n["module"]) / f"{n['module']}.xml").unlink()
            await self._warm_up(exe, run_dir, raceman, attempt)
            for n in needs:  # keep the first good driver tree per module for later runs
                self._save_driver_tree_template(localdir, str(n["module"]), str(n["idx"]))
        # Pin the driver persona: every warm-up generates a fresh random robot roster, so install
        # the roster captured from an earlier run over it. All runs — and all retries of a run —
        # then use the same driver, making sessions comparable. Without a template the generated
        # roster stands; if generation stayed empty the real run reports the failure itself. The
        # real launch is the localdir's second launch, which does not regenerate the roster.
        for n in needs:
            module, idx = str(n["module"]), str(n["idx"])
            if self._template_driver_dir(module, idx) is not None:
                self._install_driver_tree(localdir, module, idx)
        # Fail fast: never launch the real session while a required robot driver is unresolved.
        # The session would exit 0 and leave no result file, which is indistinguishable from a
        # configuration that cannot complete a lap; a retry with a fresh localdir can succeed.
        unresolved = [
            f"{n['module']}[{n['idx']}]"
            for n in needs
            if self._roster_name(localdir, str(n["module"]), str(n["idx"])) is None
        ]
        if unresolved:
            raise DriverPreparationError(
                "Unable to prepare Speed Dreams AI driver roster "
                f"after {WARMUP_ATTEMPTS} warm-up attempts: " + ", ".join(unresolved)
            )
        # The roster assigns each robot index a car ("car name"); without pinning it the session
        # drives whatever car the random roster picked, not the experiment's car. Rewrite it.
        if car:
            mismatched = []
            for n in needs:
                module, idx = str(n["module"]), str(n["idx"])
                self._pin_roster_car(localdir, module, idx, car)
                actual = self._roster_car_name(localdir, module, idx)
                if actual is not None and actual != car:
                    mismatched.append(f"{module}[{idx}]={actual!r}")
            if mismatched:
                raise DriverPreparationError(
                    f"Speed Dreams AI driver roster uses car(s) other than '{car}': " + ", ".join(mismatched)
                )
        # The warm-up launches can rewrite the session config (Speed Dreams drops a driver
        # entry it could not resolve), so re-read it and set every resolved robot name.
        try:
            tree = ET.parse(cfg)
        except (OSError, ET.ParseError):
            return
        root = tree.getroot()
        drivers_el = next((s for s in root.iter("section") if s.get("name") == "Drivers"), None)
        if drivers_el is None:
            return
        resolved = False
        for need in needs:
            name = self._roster_name(localdir, str(need["module"]), str(need["idx"]))
            if name is None:
                continue  # roster never generated: the real run reports the failure
            drv = next((s for s in drivers_el.findall("section") if s.get("name") == need["section"]), None)
            if drv is None:
                drv = ET.SubElement(drivers_el, "section", {"name": str(need["section"])})
            for tag, attr, val in (("attstr", "driver name", name), ("attstr", "module", str(need["module"])),
                                   ("attnum", "idx", str(need["idx"]))):
                el = next((e for e in drv.findall(tag) if e.get("name") == attr), None)
                if el is None:
                    ET.SubElement(drv, tag, {"name": attr, "val": val})
                else:
                    el.set("val", val)
            resolved = True
        if resolved:
            body = ET.tostring(root, encoding="unicode")
            cfg.write_text(
                '<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE params SYSTEM "params.dtd">\n' + body + "\n",
                encoding="utf-8",
            )

    @staticmethod
    def _write_params_xml(path: Path, root: ET.Element) -> None:
        body = ET.tostring(root, encoding="unicode")
        path.write_text(
            '<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE params SYSTEM "params.dtd">\n' + body + "\n",
            encoding="utf-8",
        )

    @staticmethod
    def _set_car_name(root: ET.Element, car: str) -> bool:
        """Set every ``car name`` attstr in the tree; True when at least one was found."""
        found = False
        for el in root.iter("attstr"):
            if el.get("name") == "car name":
                el.set("val", car)
                found = True
        return found

    @staticmethod
    def _roster_car_name(localdir: Path, module: str, idx: str) -> str | None:
        """The ``car name`` the session will actually drive for robot ``idx`` (its per-index driver.xml)."""
        driver = localdir / "drivers" / module / idx / "driver.xml"
        try:
            root = ET.parse(driver).getroot()
        except (OSError, ET.ParseError):
            return None
        for el in root.iter("attstr"):
            if el.get("name") == "car name":
                return el.get("val")
        return None

    @classmethod
    def _pin_roster_car(cls, localdir: Path, module: str, idx: str, car: str) -> None:
        """Pin the experiment's car on robot ``idx``: the roster xml AND the per-index
        ``driver.xml`` both carry a ``car name`` and the session uses the latter."""
        roster = localdir / "drivers" / module / f"{module}.xml"
        try:
            root = ET.parse(roster).getroot()
        except (OSError, ET.ParseError):
            root = None
        if root is not None:
            for robots in root.iter("section"):
                if robots.get("name") != "Robots":
                    continue
                for index in robots.findall("section"):
                    if index.get("name") != "index":
                        continue
                    for cand in index.findall("section"):
                        if cand.get("name") == idx and cls._set_car_name(cand, car):
                            cls._write_params_xml(roster, root)
                            break
        driver = localdir / "drivers" / module / idx / "driver.xml"
        try:
            droot = ET.parse(driver).getroot()
        except (OSError, ET.ParseError):
            return
        if cls._set_car_name(droot, car):
            cls._write_params_xml(driver, droot)

    # -- Runner protocol -------------------------------------------------------------------
    async def start(self, run_dir: Path, raceman: str, timeout_s: float, car: str | None = None) -> RunHandle:
        if isinstance(timeout_s, bool) or not (self.min_timeout_s <= timeout_s <= self.max_timeout_s):
            raise AdapterError(
                f"run timeout {timeout_s} s is outside the allowed range {self.min_timeout_s:g} to "
                f"{self.max_timeout_s:g} seconds"
            )
        exe = self.resolve_executable()
        run_dir = Path(run_dir)
        (run_dir / "localdir").mkdir(parents=True, exist_ok=True)
        await self._prepare_robot_drivers(exe, run_dir, raceman, car)
        cmd = self.command(exe, run_dir, raceman)
        try:
            with (run_dir / "stdout.log").open("wb") as out, (run_dir / "stderr.log").open("wb") as err:
                proc = await asyncio.create_subprocess_exec(
                    *cmd, stdin=asyncio.subprocess.DEVNULL, stdout=out, stderr=err,
                    cwd=run_dir, start_new_session=True,
                )
        except (FileNotFoundError, PermissionError, NotADirectoryError) as exc:
            raise AdapterError(f"engine is not installed: {self.configured_path() or exe} ({exc})") from exc
        except OSError as exc:
            raise AdapterError(f"engine could not be started: {exe} ({exc})") from exc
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
