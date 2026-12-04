"""Parse a result file into raw per-lap and per-run values.

Input: ``<run_dir>/localdir/results/<session>/results-<date>-<time>.xml`` (the newest file by name when
several exist), shaped like the captured fixture ``result_practice_jarama_3laps.xml``::

    params/<Track>/Results/<Session>/<lap>/{time, best lap time, top speed, bottom speed, damages}

``<Track>`` and ``<Session>`` are found in the file, never hard-coded. Nothing is rounded, corrected,
converted or dropped here, except the one per-run conversion documented below.

Only the metrics that the Discovery_Findings (design 2.12) mark as Derivable_Metric are implemented:

``lap_time`` (one per lap)
    ``time`` of lap ``n`` as reported, in seconds. Lap number ``n`` is the section name, counted from 1.
    It must be finite and greater than 0 (Requirement 6.8).

``top_speed`` (one per run)
    ``max over laps of "top speed"``, multiplied by 3.6 to give km/h. Speed Dreams does not state the
    unit; metres per second is inferred from the robot's Statistics file, and ``top_speed_source_unit``
    records ``m/s``. The per-lap ``top speed`` values are returned unconverted in ``m/s``.

``damage`` event flag (per lap)
    ``damages`` of the lap, in Speed Dreams damage points (unit not stated by the file). A lap with
    ``damages > 0`` carries the event ``"damage"``. The result file has no off-track or crash entry, so
    those events are never reported by the parser. The raw ``damages`` value stays on the lap.

Not offered, never estimated: ``sector_1..3`` (no sector entries in the file), ``stability`` and
``tyre_degradation`` (no source data). A ``top speed`` or ``damages`` value that is absent or not
numeric becomes ``None`` on its lap, and the adapter decides whether a requested metric is missing.
"""

from __future__ import annotations

import math
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path

from trialforge import AdapterError

LAP_TIME_UNIT = "s"
SPEED_SOURCE_UNIT = "m/s"
TOP_SPEED_UNIT = "km/h"
DAMAGE_UNIT = "damage points"
MS_TO_KMH = 3.6

_NON_TRACK_SECTIONS = frozenset({"Header", "Current"})


@dataclass(frozen=True)
class ParsedLap:
    """Raw values of one completed lap. Speeds are in ``m/s`` as written by Speed Dreams."""

    lap: int
    time_s: float
    best_lap_time_s: float | None
    top_speed: float | None
    bottom_speed: float | None
    damages: float | None
    events: tuple[str, ...] = ()


@dataclass(frozen=True)
class ParsedResult:
    """Raw per-lap and per-run values of one result file."""

    path: Path
    track: str
    session: str
    car: str | None
    driver: str | None
    laps: tuple[ParsedLap, ...]
    top_speed: float | None = None  # km/h, max over laps of the per-lap top speed
    top_speed_source_unit: str = SPEED_SOURCE_UNIT
    units: dict[str, str] = field(
        default_factory=lambda: {
            "lap_time": LAP_TIME_UNIT,
            "top_speed": TOP_SPEED_UNIT,
            "lap_top_speed": SPEED_SOURCE_UNIT,
            "damages": DAMAGE_UNIT,
        }
    )


class NoCompletedLapError(AdapterError):
    """A result file exists and parses, but records no completed lap.

    Distinct from a missing or unparseable file: the session ran, but the driver never finished a
    lap (e.g. eliminated for "too long to finish the lap"). This is usually a difficult setup, though
    the AI driver can also fail intermittently, so callers should keep the configured retries.
    """


def expected_result_path(run_dir: Path) -> Path:
    """The path named in the error when no result file exists."""
    return Path(run_dir) / "localdir" / "results" / "<session>" / "results-<date>-<time>.xml"


def find_result_file(run_dir: Path) -> Path | None:
    results = Path(run_dir) / "localdir" / "results"
    if not results.is_dir():
        return None
    found = sorted(p for p in results.glob("*/results-*.xml") if p.is_file())
    return found[-1] if found else None


def _attr(section: ET.Element, tag: str, name: str) -> str | None:
    for el in section.findall(tag):
        if el.get("name") == name:
            return el.get("val")
    return None


def _number(raw: str | None) -> float | None:
    if raw is None:
        return None
    try:
        value = float(raw)
    except ValueError:
        return None
    return value if math.isfinite(value) else None


def _sub(section: ET.Element, name: str) -> ET.Element | None:
    for el in section.findall("section"):
        if el.get("name") == name:
            return el
    return None


def _lap_sections(session: ET.Element) -> list[tuple[int, ET.Element]]:
    laps = [(int(s.get("name")), s) for s in session.findall("section") if (s.get("name") or "").isdigit()]
    return sorted(laps, key=lambda item: item[0])


def parse_result(run_dir: Path) -> ParsedResult:
    """Parse the result file of ``run_dir``; raise ``AdapterError`` naming the path or the first error."""
    path = find_result_file(run_dir)
    if path is None:
        raise AdapterError(f"result file not found, expected {expected_result_path(run_dir)}")
    try:
        root = ET.parse(path).getroot()
    except (ET.ParseError, OSError, UnicodeDecodeError) as exc:
        raise AdapterError(f"result file {path} cannot be parsed: {exc}") from exc
    if root.tag != "params":
        raise AdapterError(f"result file {path} cannot be parsed: root element is not 'params'")

    track = next(
        (
            s
            for s in root.findall("section")
            if s.get("name") not in _NON_TRACK_SECTIONS and _sub(s, "Results") is not None
        ),
        None,
    )
    if track is None:
        raise AdapterError(f"result file {path} cannot be parsed: no '<track>/Results' section")
    results = _sub(track, "Results")
    session = next((s for s in results.findall("section") if _lap_sections(s)), None)
    if session is None:
        raise NoCompletedLapError(f"result file {path} has no completed lap under Results/<session>/<lap>")

    laps: list[ParsedLap] = []
    for number, sec in _lap_sections(session):
        time_s = _number(_attr(sec, "attnum", "time"))
        if time_s is None or time_s <= 0:
            raise AdapterError(
                f"result file {path}: metric lap_time of lap {number} is not a finite number "
                f"greater than 0 (value {_attr(sec, 'attnum', 'time')!r})"
            )
        damages = _number(_attr(sec, "attnum", "damages"))
        laps.append(
            ParsedLap(
                lap=number,
                time_s=time_s,
                best_lap_time_s=_number(_attr(sec, "attnum", "best lap time")),
                top_speed=_number(_attr(sec, "attnum", "top speed")),
                bottom_speed=_number(_attr(sec, "attnum", "bottom speed")),
                damages=damages,
                events=("damage",) if damages is not None and damages > 0 else (),
            )
        )

    speeds = [lap.top_speed for lap in laps if lap.top_speed is not None]
    return ParsedResult(
        path=path,
        track=track.get("name") or "",
        session=session.get("name") or "",
        car=_attr(session, "attstr", "car"),
        driver=_attr(session, "attstr", "driver name"),
        laps=tuple(laps),
        top_speed=max(speeds) * MS_TO_KMH if speeds else None,
    )
