"""Factor mapping: app factors <-> Speed Dreams setup parameters, with ranges read from the car's own files.

Structure (measured in Discovery Findings 2.5, car ``sc-cavallo-360``): a car's Setup_File is
``<datadir>/cars/models/<car>/<car>.xml``. Its root ``<params>`` holds top-level ``<section name=...>``
elements, each with ``<attnum name val [unit] [min] [max]/>`` leaves. ``Car/category`` names a category
file, ``<datadir>/cars/categories/<Category>.xml``, with the same layout, which supplies ``min``/``max``
(and a ``unit``) for leaves the model lists without a range.

Range rule (Requirement 5.2, 5.12): the model leaf's own ``min`` and ``max`` if it has both, otherwise
the category's. If neither source gives both, an error naming the car and the item is raised and no
default range is applied. ``vehicle_model.FACTORS`` is never consulted.
"""

from __future__ import annotations

import math
import os
import re
import xml.etree.ElementTree as ET
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from xml.parsers import expat

from trialforge import AdapterError

NO_UNIT = "none"

# ---------------------------------------------------------------------------------------------
# Unit conversion (pure functions)
# ---------------------------------------------------------------------------------------------

# Each group maps a unit to its size in the group's base unit.
_UNIT_GROUPS: tuple[dict[str, float], ...] = (
    {"Pa": 1.0, "kPa": 1e3, "bar": 1e5, "PSI": 6894.757293168},
    {"m": 1.0, "mm": 1e-3, "cm": 1e-2, "in": 0.0254},
    {"N/m": 1.0, "kN/m": 1e3, "lbs/in": 175.12683524647673},  # 1 lbf/in = 4.4482216152605 N / 0.0254 m
    {"N": 1.0, "kN": 1e3},
    {"kg": 1.0, "g": 1e-3},
    {"deg": 1.0, "rad": 57.29577951308232},
    {"m/s": 1.0, "km/h": 1.0 / 3.6},
    {"kN/m/s": 1.0, "N/m/s": 1e-3},
)


def _scale(from_unit: str, to_unit: str) -> float:
    """Multiplier turning a value in ``from_unit`` into ``to_unit``; 1.0 when the units are equal."""
    if from_unit == to_unit:
        return 1.0
    for group in _UNIT_GROUPS:
        if from_unit in group and to_unit in group:
            return group[from_unit] / group[to_unit]
    raise AdapterError(f"no conversion between unit '{from_unit}' and unit '{to_unit}'")


def to_sim_unit(value: float, app_unit: str, sim_unit: str) -> float:
    """Convert ``value`` from the app factor's unit to the Speed Dreams parameter's unit."""
    return value if app_unit == sim_unit else value * _scale(app_unit, sim_unit)


def from_sim_unit(value: float, app_unit: str, sim_unit: str) -> float:
    """Convert ``value`` from the Speed Dreams parameter's unit back to the app factor's unit."""
    return value if app_unit == sim_unit else value / _scale(app_unit, sim_unit)


# ---------------------------------------------------------------------------------------------
# Parameter references and the factor tables
# ---------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class ParameterRef:
    """One Speed Dreams setup parameter: its section and attribute in the Setup_File, unit and real range."""

    section: str
    attribute: str
    unit: str
    min: float
    max: float


@dataclass(frozen=True)
class FactorSpec:
    """Where an app factor lives in the Setup_File.

    ``sections[0]`` is the section of the factor's one ParameterRef. Further sections are the car's other
    corners that receive the same value when the Setup_File is written (design: one value for the four
    wheels or springs), so the factor still has exactly one parameter.

    ``experimental`` is False for fixed vehicle properties (mass, drag and lift coefficients): the car's
    Setup_File accepts values for them, but they are not setup adjustments, so they may be written and read
    yet must never become experiment factors — their category-declared ranges (e.g. mass 200-15000 kg)
    produce configurations the engine cannot run.
    """

    name: str
    sections: tuple[str, ...]
    attribute: str
    app_unit: str
    experimental: bool = True


_WHEELS = ("Front Right Wheel", "Front Left Wheel", "Rear Right Wheel", "Rear Left Wheel")
_SUSPENSIONS = ("Front Right Suspension", "Front Left Suspension", "Rear Right Suspension", "Rear Left Suspension")

# App factors of the Setup Engineering workspace. A car that lacks the attribute (``front_wing`` and
# ``rear_wing`` on ``sc-cavallo-360``, which has only ``area`` with min = max = 0) leaves it Unmapped.
MAPPED_FACTOR_SPECS: tuple[FactorSpec, ...] = (
    FactorSpec("tyre_pressure_psi", _WHEELS, "pressure", "PSI"),
    FactorSpec("suspension", _SUSPENSIONS, "spring", "kN/m"),
    FactorSpec("front_wing", ("Front Wing",), "wing angle", "deg"),
    FactorSpec("rear_wing", ("Rear Wing",), "wing angle", "deg"),
)

# Optional extra factors (Requirement 5.6); included in an experiment only when the user selects them.
DISCOVERED_PARAMETER_SPECS: tuple[FactorSpec, ...] = (
    FactorSpec("front_clift", ("Aerodynamics",), "front Clift", NO_UNIT, experimental=False),
    FactorSpec("rear_clift", ("Aerodynamics",), "rear Clift", NO_UNIT, experimental=False),
    FactorSpec("cx", ("Aerodynamics",), "Cx", NO_UNIT, experimental=False),
    FactorSpec("mass", ("Car",), "mass", "kg", experimental=False),
    FactorSpec("brake_balance", ("Brake System",), "front-rear brake repartition", NO_UNIT),
    FactorSpec("front_ride_height", ("Front Right Wheel", "Front Left Wheel"), "ride height", "mm"),
    FactorSpec("rear_ride_height", ("Rear Right Wheel", "Rear Left Wheel"), "ride height", "mm"),
    FactorSpec("front_toe", ("Front Right Wheel", "Front Left Wheel"), "toe", "deg"),
    FactorSpec("rear_toe", ("Rear Right Wheel", "Rear Left Wheel"), "toe", "deg"),
    FactorSpec("bellcrank", _SUSPENSIONS, "bellcrank", NO_UNIT),
    FactorSpec("anti_roll_bar_spring", ("Front Anti-Roll Bar", "Rear Anti-Roll Bar"), "spring", "kN/m"),
)


def _check_spec_tables(*tables: tuple[FactorSpec, ...]) -> None:
    """Requirement 5.1: unique factor names, and no two factors on the same section and attribute pair."""
    names: set[str] = set()
    pairs: dict[tuple[str, str], str] = {}
    for spec in (s for table in tables for s in table):
        if spec.name in names:
            raise ValueError(f"duplicate factor name '{spec.name}'")
        names.add(spec.name)
        if not spec.sections:
            raise ValueError(f"factor '{spec.name}' has no section")
        for section in spec.sections:
            other = pairs.setdefault((section, spec.attribute), spec.name)
            if other != spec.name:
                raise ValueError(f"factors '{other}' and '{spec.name}' share {section}/{spec.attribute}")


_check_spec_tables(MAPPED_FACTOR_SPECS, DISCOVERED_PARAMETER_SPECS)

_CAR_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")


# ---------------------------------------------------------------------------------------------
# Reading a car's Setup_File
# ---------------------------------------------------------------------------------------------


def _parse(path: Path, car: str, what: str) -> ET.Element:
    if not path.is_file():
        raise AdapterError(f"car '{car}': {what} not found at {path}")
    try:
        root = ET.parse(path).getroot()
    except (ET.ParseError, OSError, UnicodeDecodeError) as exc:
        raise AdapterError(f"car '{car}': {what} at {path} is unreadable ({exc})") from exc
    if root.tag != "params":
        raise AdapterError(f"car '{car}': {what} at {path} is not a params file")
    return root


def _leaf(root: ET.Element, section: str, attribute: str) -> ET.Element | None:
    for sec in root.findall("section"):
        if sec.get("name") == section:
            for att in sec.findall("attnum"):
                if att.get("name") == attribute:
                    return att
    return None


def _number(leaf: ET.Element, key: str, car: str, item: str) -> float | None:
    raw = leaf.get(key)
    if raw is None:
        return None
    try:
        return float(raw)
    except ValueError as exc:
        raise AdapterError(f"car '{car}': {item} has a non-numeric {key} '{raw}'") from exc


_VAL_ATTR = re.compile(rb"""(\sval\s*=\s*)("[^"]*"|'[^']*')""")


def _apply_val_edits(data: bytes, edits: dict[tuple[str, str], str], car: str) -> bytes:
    """Replace the ``val`` attribute of the named ``attnum`` leaves in place; every other byte is kept."""
    spans: dict[tuple[str, str], int] = {}  # leaf -> byte offset of its start tag
    parser = expat.ParserCreate()
    stack: list[str] = []
    section = ""

    def start(tag: str, attrs: dict[str, str]) -> None:
        nonlocal section
        stack.append(tag)
        if len(stack) == 2 and tag == "section":
            section = attrs.get("name", "")
        elif len(stack) == 3 and stack[1] == "section" and tag == "attnum":
            spans.setdefault((section, attrs.get("name", "")), parser.CurrentByteIndex)

    parser.StartElementHandler = start
    parser.EndElementHandler = lambda _tag: stack.pop()
    try:
        parser.Parse(data, True)
    except expat.ExpatError as exc:
        raise AdapterError(f"car '{car}': Setup_File is unreadable ({exc})") from exc
    pieces: list[tuple[int, int, bytes]] = []
    for key, value in edits.items():
        start_at = spans.get(key)
        if start_at is None:
            raise AdapterError(f"car '{car}': Setup_File lacks {key[0]}/{key[1]}")
        end_at = data.index(b">", start_at) + 1
        match = _VAL_ATTR.search(data, start_at, end_at)
        if match is None:
            raise AdapterError(f"car '{car}': {key[0]}/{key[1]} has no val attribute")
        pieces.append((match.start(2), match.end(2), b'"' + value.encode("ascii") + b'"'))
    for lo, hi, text in sorted(pieces, reverse=True):
        data = data[:lo] + text + data[hi:]
    return data


class FactorMapping:
    """Reads min, max and unit of each factor's parameter from a car's Setup_File under ``datadir``."""

    def __init__(self, datadir: Path | str) -> None:
        self.datadir = Path(datadir)

    # -- paths -------------------------------------------------------------------------------
    def setup_path(self, car: str) -> Path:
        if not isinstance(car, str) or not _CAR_NAME.fullmatch(car):
            raise AdapterError(f"car '{car}': not a valid car name")
        return self.datadir / "cars" / "models" / car / f"{car}.xml"

    def category_path(self, category: str) -> Path:
        return self.datadir / "cars" / "categories" / f"{category}.xml"

    # -- public API --------------------------------------------------------------------------
    def mapped_factors(self, car: str) -> dict[str, ParameterRef]:
        """Mapped_Factors of ``car`` with their real range and unit. Factors the car cannot supply are left out."""
        return self._resolve(car, MAPPED_FACTOR_SPECS)

    def discovered_parameters(self, car: str) -> dict[str, ParameterRef]:
        """Discovered_Parameters of ``car`` (optional extra factors) with their real range and unit."""
        return self._resolve(car, DISCOVERED_PARAMETER_SPECS)

    def linked_sections(self, factor: str) -> tuple[str, ...]:
        """All sections that receive the factor's value when a Setup_File is written; the first one holds the ParameterRef."""
        for spec in (*MAPPED_FACTOR_SPECS, *DISCOVERED_PARAMETER_SPECS):
            if spec.name == factor:
                return spec.sections
        raise AdapterError(f"unknown factor '{factor}'")

    # -- writing and reading back a Setup_File -----------------------------------------------
    def write_setup_file(self, car: str, config: dict[str, float], target: Path | str) -> Path:
        """Write the car's own Setup_File to ``target`` with the configuration's parameters set (Requirement 5.9).

        ``config`` maps factor names (Mapped_Factors and Discovered_Parameters) to values in the app unit.
        Every parameter the configuration does not set keeps the car's own text, comments included. A value
        outside the parameter's range, a non-finite value, or a factor the car cannot map raises ``AdapterError``
        before anything is written: no clamped value is written and an existing ``target`` stays unmodified
        (Requirement 5.11). The file is written to a temporary name and renamed into place.
        """
        target = Path(target)
        source = self.setup_path(car)
        refs = {**self.discovered_parameters(car), **self.mapped_factors(car)}
        specs = {s.name: s for s in (*DISCOVERED_PARAMETER_SPECS, *MAPPED_FACTOR_SPECS)}
        # (section, attribute) -> text of the new val
        edits: dict[tuple[str, str], str] = {}
        for name, value in config.items():
            ref = refs.get(name)
            if ref is None:
                raise AdapterError(f"car '{car}': factor '{name}' has no parameter in the Setup_File")
            spec = specs[name]
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
                raise AdapterError(f"car '{car}': factor '{name}' has a non-numeric or non-finite value {value!r}")
            sim_value = to_sim_unit(float(value), spec.app_unit, ref.unit)
            slack = 0.0 if spec.app_unit == ref.unit else 1e-9 * max(abs(ref.min), abs(ref.max), 1.0)
            if not (ref.min - slack <= sim_value <= ref.max + slack):
                raise AdapterError(
                    f"car '{car}': factor '{name}' value {value} ({sim_value} {ref.unit}) is outside "
                    f"[{ref.min}, {ref.max}] {ref.unit} of {ref.section}/{ref.attribute}"
                )
            for section in spec.sections:
                edits[(section, spec.attribute)] = repr(sim_value)
        data = _apply_val_edits(source.read_bytes(), edits, car)
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_name(f".{target.name}.{os.getpid()}.tmp")
        try:
            tmp.write_bytes(data)
            os.replace(tmp, target)
        finally:
            tmp.unlink(missing_ok=True)
        return target

    def read_setup_file(self, car: str, path: Path | str, factors: Iterable[str] | None = None) -> dict[str, float]:
        """Read ``path`` back as a configuration: factor name -> value in the app unit (Requirement 5.10).

        Reads the first section of each factor. ``factors`` limits the result; by default every Mapped_Factor
        and Discovered_Parameter of the car is returned.
        """
        path = Path(path)
        root = _parse(path, car, "Setup_File")
        refs = {**self.discovered_parameters(car), **self.mapped_factors(car)}
        specs = {s.name: s for s in (*DISCOVERED_PARAMETER_SPECS, *MAPPED_FACTOR_SPECS)}
        names = list(refs) if factors is None else list(factors)
        out: dict[str, float] = {}
        for name in names:
            ref = refs.get(name)
            if ref is None:
                raise AdapterError(f"car '{car}': factor '{name}' has no parameter in the Setup_File")
            leaf = _leaf(root, ref.section, ref.attribute)
            if leaf is None:
                raise AdapterError(f"car '{car}': {path} lacks {ref.section}/{ref.attribute}")
            value = _number(leaf, "val", car, f"{ref.section}/{ref.attribute}")
            if value is None:
                raise AdapterError(f"car '{car}': {ref.section}/{ref.attribute} in {path} has no value")
            out[name] = from_sim_unit(value, specs[name].app_unit, leaf.get("unit") or NO_UNIT)
        return out

    # -- internals ---------------------------------------------------------------------------
    def _resolve(self, car: str, specs: tuple[FactorSpec, ...]) -> dict[str, ParameterRef]:
        model = _parse(self.setup_path(car), car, "Setup_File")
        category = self._category(car, model)
        out: dict[str, ParameterRef] = {}
        for spec in specs:
            ref = self._resolve_one(car, spec, model, category)
            if ref is not None:
                out[spec.name] = ref
        return out

    def _category(self, car: str, model: ET.Element) -> tuple[str, Path | None, list[ET.Element]]:
        """(category name, path, [root]) loaded lazily: the file is only needed if a leaf lacks its own range."""
        name = None
        for sec in model.findall("section"):
            if sec.get("name") == "Car":
                for att in sec.findall("attstr"):
                    if att.get("name") == "category":
                        name = att.get("val")
        return (name or "", self.category_path(name) if name else None, [])

    def _category_root(self, car: str, category: tuple[str, Path | None, list[ET.Element]], item: str) -> ET.Element:
        name, path, cache = category
        if path is None:
            raise AdapterError(f"car '{car}': {item} has no minimum or maximum and the Setup_File names no category")
        if not cache:
            if not path.is_file():
                raise AdapterError(f"car '{car}': {item} has no minimum or maximum and category file '{name}' is missing at {path}")
            cache.append(_parse(path, car, f"category file '{name}'"))
        return cache[0]

    def _resolve_one(
        self, car: str, spec: FactorSpec, model: ET.Element, category: tuple[str, Path | None, list[ET.Element]]
    ) -> ParameterRef | None:
        leaves = [(s, _leaf(model, s, spec.attribute)) for s in spec.sections]
        present = [s for s, leaf in leaves if leaf is not None]
        if not present:
            return None  # the car has no such parameter: the factor is Unmapped for this car
        for s, leaf in leaves:
            if leaf is None:
                raise AdapterError(f"car '{car}': Setup_File lacks {s}/{spec.attribute} (needed by factor '{spec.name}')")
        refs = [self._resolve_leaf(car, s, spec.attribute, leaf, model, category) for s, leaf in leaves if leaf is not None]
        units = {r.unit for r in refs}
        if len(units) != 1:
            raise AdapterError(f"car '{car}': {spec.name} sections disagree on the unit ({sorted(units)})")
        lo, hi = max(r.min for r in refs), min(r.max for r in refs)
        if lo > hi:
            raise AdapterError(f"car '{car}': {spec.name} sections have no common range")
        return ParameterRef(spec.sections[0], spec.attribute, refs[0].unit, lo, hi)

    def _resolve_leaf(
        self,
        car: str,
        section: str,
        attribute: str,
        leaf: ET.Element,
        model: ET.Element,
        category: tuple[str, Path | None, list[ET.Element]],
    ) -> ParameterRef:
        item = f"{section}/{attribute}"
        unit = leaf.get("unit") or NO_UNIT
        lo = _number(leaf, "min", car, item)
        hi = _number(leaf, "max", car, item)
        if lo is None or hi is None:
            cat_leaf = _leaf(self._category_root(car, category, item), section, attribute)
            if cat_leaf is None:
                raise AdapterError(f"car '{car}': {item} has no minimum or maximum in the Setup_File or category '{category[0]}'")
            lo = _number(cat_leaf, "min", car, item)
            hi = _number(cat_leaf, "max", car, item)
            if lo is None or hi is None:
                missing = "minimum" if lo is None else "maximum"
                raise AdapterError(f"car '{car}': {item} lacks its {missing} in the Setup_File and category '{category[0]}'")
            cat_unit = cat_leaf.get("unit") or NO_UNIT
            if leaf.get("unit") is None:
                unit = cat_unit
            elif cat_unit != unit:
                lo, hi = lo * _scale(cat_unit, unit), hi * _scale(cat_unit, unit)  # express the range in the model's unit
        if lo > hi:
            raise AdapterError(f"car '{car}': {item} has a minimum above its maximum ({lo} > {hi})")
        return ParameterRef(section, attribute, unit, lo, hi)
