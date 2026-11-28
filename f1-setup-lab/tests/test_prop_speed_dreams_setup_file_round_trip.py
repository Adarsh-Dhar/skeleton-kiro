"""Property 2: Setup_File write/read round trip.

**Validates: Requirements 5.9, 5.10**

The car XML is built in a temporary directory from the structure recorded in Discovery 2.5.
"""

from __future__ import annotations

import math
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

from hypothesis import given, settings
from hypothesis import strategies as st

from f1lab.adapters.speed_dreams.factor_mapping import (
    DISCOVERED_PARAMETER_SPECS,
    MAPPED_FACTOR_SPECS,
    FactorMapping,
    from_sim_unit,
)

CAR = "prop-car"
_WHEELS = ("Front Right Wheel", "Front Left Wheel", "Rear Right Wheel", "Rear Left Wheel")
_SUSP = ("Front Right Suspension", "Front Left Suspension", "Rear Right Suspension", "Rear Left Suspension")

# The car's own values, deliberately different from anything the test writes.
_MODEL_XML = (
    '<?xml version="1.0"?>\n<!-- keep me -->\n<params name="T" type="template">\n'
    '<section name="Car"><attstr name="category" val="Cat"/>'
    '<attnum name="mass" unit="kg" min="800" max="2500" val="1234.5"/></section>\n'
    + "".join(
        # pressure in kPa in the file while the app unit is PSI: exercises unit conversion
        f'<section name="{w}"><attnum name="pressure" unit="kPa" min="{150 + i}" max="{400 - i}" val="203.5"/>'
        f'<attnum name="toe" unit="deg" min="-1" max="1" val="0.25"/>'
        f'<attnum name="ride height" unit="mm" min="{10 + i}" max="{90 - i}" val="33"/></section>\n'
        for i, w in enumerate(_WHEELS)
    )
    + "".join(
        f'<section name="{s}"><attnum name="spring" unit="N/m" val="40000"/>'
        f'<attnum name="bellcrank" min="0.5" max="2" val="1.1"/></section>\n'
        for s in _SUSP
    )
    + '<section name="Aerodynamics"><attnum name="Cx" min="0.1" max="1" val="0.3"/>'
    '<attnum name="front Clift" min="0" max="1" val="0.2"/></section>\n'
    + "</params>\n"
)
_CATEGORY_XML = (
    '<?xml version="1.0"?>\n<params name="Cat">\n'
    + "".join(f'<section name="{s}"><attnum name="spring" unit="kN/m" min="10" max="90" val="60"/></section>\n' for s in _SUSP)
    + "</params>\n"
)


def _build(root: Path) -> FactorMapping:
    model = root / "data" / "cars" / "models" / CAR
    model.mkdir(parents=True)
    (model / f"{CAR}.xml").write_text(_MODEL_XML, encoding="utf-8")
    cats = root / "data" / "cars" / "categories"
    cats.mkdir(parents=True)
    (cats / "Cat.xml").write_text(_CATEGORY_XML, encoding="utf-8")
    return FactorMapping(root / "data")


def _leaf_values(path: Path) -> dict[tuple[str, str, int], str | None]:
    out: dict[tuple[str, str, int], str | None] = {}
    for sec in ET.parse(path).getroot().findall("section"):
        for i, att in enumerate(sec.findall("attnum")):
            out[(sec.get("name") or "", att.get("name") or "", i)] = att.get("val")
    return out


def _close(expected: float, actual: float, ref_span: float) -> bool:
    # Property 1 tolerance: relative 1e-9, with an absolute floor scaled to the parameter's range for zero.
    return math.isclose(actual, expected, rel_tol=1e-9, abs_tol=1e-12 * max(ref_span, 1.0))


@st.composite
def _configs(draw, names: list[str]):
    chosen = draw(st.lists(st.sampled_from(names), unique=True, min_size=0, max_size=len(names)))
    fractions = {n: draw(st.one_of(st.sampled_from([0.0, 1.0]), st.floats(0.0, 1.0))) for n in chosen}
    return fractions


@settings(max_examples=100, deadline=None)
@given(data=st.data())
def test_setup_file_round_trip(data) -> None:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        mapping = _build(root)
        refs = {**mapping.discovered_parameters(CAR), **mapping.mapped_factors(CAR)}
        specs = {s.name: s for s in (*DISCOVERED_PARAMETER_SPECS, *MAPPED_FACTOR_SPECS)}
        fractions = data.draw(_configs(sorted(refs)))

        config: dict[str, float] = {}
        for name, frac in fractions.items():
            ref, spec = refs[name], specs[name]
            lo, hi = from_sim_unit(ref.min, spec.app_unit, ref.unit), from_sim_unit(ref.max, spec.app_unit, ref.unit)
            lo, hi = min(lo, hi), max(lo, hi)
            config[name] = min(max(lo + frac * (hi - lo), lo), hi)

        out = root / "run" / "setup.xml"
        mapping.write_setup_file(CAR, config, out)

        original = mapping.read_setup_file(CAR, mapping.setup_path(CAR))
        back = mapping.read_setup_file(CAR, out)
        assert set(back) == set(refs)

        for name, value in back.items():
            ref = refs[name]
            if name in config:
                span = abs(from_sim_unit(ref.max - ref.min, specs[name].app_unit, ref.unit))
                assert _close(config[name], value, span), (name, config[name], value)
            else:
                assert value == original[name], name  # the car's own value is kept

        # Every leaf that no configured factor addresses is textually unchanged.
        edited = {(sec, specs[n].attribute) for n in config for sec in specs[n].sections}
        before, after = _leaf_values(mapping.setup_path(CAR)), _leaf_values(out)
        assert before.keys() == after.keys()
        for key, val in before.items():
            if (key[0], key[1]) not in edited:
                assert after[key] == val, key
        assert "<!-- keep me -->" in out.read_text(encoding="utf-8")
