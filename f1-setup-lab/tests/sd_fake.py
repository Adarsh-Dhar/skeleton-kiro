"""Test-only Speed Dreams runner whose results depend on the written setup file.

``FakeRunner`` writes fixture-shaped result files with fixed lap times, which is right for the adapter
contract tests but gives every run identical outcomes - useless for workflow, analysis and optimisation
tests. ``ResponsiveFakeRunner`` post-processes the result XML ``FakeRunner`` wrote: it reads the car
Setup_File the adapter wrote into the run's private datadir and derives deterministic lap times and top
speeds from the configured ``tyre_pressure_psi`` and ``suspension`` values, so factor effects behave like
a real (if invented-for-tests) response surface.

It is a test fake: it is never registered by the application and never appears as a production simulator.
"""
from __future__ import annotations

import hashlib
import re
import xml.etree.ElementTree as ET
from pathlib import Path

from f1lab.adapters.speed_dreams.runner import FakeRunner, RunHandle, RunOutcome


def _noise(*parts: object) -> float:
    return int(hashlib.sha256("|".join(map(str, parts)).encode()).hexdigest()[:12], 16) / 16**12


def _setup_value(setup_path: Path, section: str, attribute: str) -> float | None:
    try:
        root = ET.parse(setup_path).getroot()
    except (OSError, ET.ParseError):
        return None
    for sec in root.iter("section"):
        if sec.get("name") == section:
            for att in sec.findall("attnum"):
                if att.get("name") == attribute:
                    try:
                        return float(att.get("val", ""))
                    except ValueError:
                        return None
    return None


def _config(run_dir: Path) -> tuple[float, float]:
    """(tyre pressure PSI, spring kN/m) of the rear-left corner of the written setup file."""
    models = run_dir / "datadir" / "cars" / "models"
    setups = list(models.glob("*/*.xml")) if models.is_dir() else []
    pressure = spring = None
    for path in setups:
        for section, attribute, which in (("Rear Left Wheel", "pressure", "p"), ("Rear Left Suspension", "spring", "s")):
            v = _setup_value(path, section, attribute)
            if which == "p":
                pressure = v if v is not None else pressure
            else:
                spring = v if v is not None else spring
    return (pressure if pressure is not None else 30.0, spring if spring is not None else 55.0)


def configured_lap_times(run_dir: Path, laps: int) -> list[float]:
    """Deterministic per-configuration lap times (seconds) for a run directory."""
    p, s = _config(run_dir)
    # invented test response surface: optimum near the middle of each range, clear but smooth effects
    base = 104.0 + 0.004 * (p - 30.0) ** 2 + 0.0004 * (s - 55.0) ** 2
    seed = _noise(run_dir.name)
    return [round(base + 0.15 * lap + 0.05 * seed, 3) for lap in range(laps)]


def configured_top_speed(run_dir: Path) -> float:
    p, s = _config(run_dir)
    return round(66.0 + 0.01 * (p - 30.0) - 0.0008 * (s - 55.0) ** 2 + 0.02 * _noise(run_dir.name, "top"), 4)


class ResponsiveFakeRunner(FakeRunner):
    """FakeRunner whose result files reflect the run's written car setup (deterministic)."""

    async def wait(self, handle: RunHandle) -> RunOutcome:
        outcome = await super().wait(handle)
        if outcome.cancelled or outcome.timed_out or outcome.exit_code != 0 or self.crash:
            return outcome
        self._rewrite_results(handle.run_dir)
        return outcome

    def _rewrite_results(self, run_dir: Path) -> None:
        results = list((run_dir / "localdir" / "results").rglob("results-*.xml")) if (run_dir / "localdir").is_dir() else []
        if not results:
            return
        path = results[0]
        try:
            lines = path.read_text(encoding="utf-8").splitlines()
        except OSError:
            return
        times = configured_lap_times(run_dir, 100)
        top = configured_top_speed(run_dir)
        lap_i = -1
        for i, line in enumerate(lines):
            m = re.match(r'(\s*<attnum name=")(time|best lap time|top speed)(" val=")[^"]*("/>)', line)
            if not m:
                continue
            kind = m.group(2)
            if kind == "time":
                lap_i += 1
                v = times[min(lap_i, len(times) - 1)]
            elif kind == "best lap time":
                v = min(times[: min(lap_i, len(times) - 1) + 1])
            else:
                v = top + 0.5 * max(lap_i, 0)
            lines[i] = f'{m.group(1)}{kind}{m.group(3)}{v:g}{m.group(4)}'
        try:
            path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        except OSError:
            pass


class ScriptedRunner(ResponsiveFakeRunner):
    """ResponsiveFakeRunner that fails the runs ``fail`` selects (by run-directory name).

    ``fail`` is a callable ``name -> bool``; matching runs exit with status 3 and write no result file,
    exactly like a crashed Speed Dreams session. ``fail_all``/``fail_first_attempt`` cover the common cases.
    """

    def __init__(self, fail=None, *, fail_all: bool = False, fail_first_attempt: bool = False, **kw) -> None:
        super().__init__(**kw)
        self._fail = fail
        self.fail_all = fail_all
        self.fail_first_attempt = fail_first_attempt

    def _should_fail(self, name: str) -> bool:
        return self.fail_all or (self.fail_first_attempt and "-attempt" not in name) or (self._fail is not None and self._fail(name))

    async def wait(self, handle: RunHandle) -> RunOutcome:
        if self._should_fail(handle.run_dir.name):
            saved = (self.crash, self.exit_code)
            self.crash, self.exit_code = True, 3
            try:
                return await super().wait(handle)
            finally:
                self.crash, self.exit_code = saved
        return await super().wait(handle)
