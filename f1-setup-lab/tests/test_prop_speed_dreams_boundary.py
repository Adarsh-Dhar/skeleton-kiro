"""Property 6: Boundary values are accepted.

**Validates: Requirements 5.7**

For every Mapped_Factor and discovered parameter, a configuration whose value equals exactly the
parameter's minimum or maximum (expressed in the application unit) is accepted by ``validate_configuration``.
The car XML is built in a temporary directory and covers every factor this fixture car maps (no wing attributes).
"""

from __future__ import annotations

import tempfile
from pathlib import Path

from hypothesis import given, settings
from hypothesis import strategies as st

from f1lab.adapters.speed_dreams.factor_mapping import (
    DISCOVERED_PARAMETER_SPECS,
    MAPPED_FACTOR_SPECS,
    FactorMapping,
    from_sim_unit,
)
from f1lab.adapters.speed_dreams.validation import validate_configuration

CAR = "prop-car"
_WHEELS = ("Front Right Wheel", "Front Left Wheel", "Rear Right Wheel", "Rear Left Wheel")
_SUSP = ("Front Right Suspension", "Front Left Suspension", "Rear Right Suspension", "Rear Left Suspension")

_MODEL_XML = (
    '<?xml version="1.0"?>\n<params name="T" type="template">\n'
    '<section name="Car"><attstr name="category" val="Cat"/>'
    '<attnum name="mass" unit="kg" min="800" max="2500" val="1234.5"/></section>\n'
    + "".join(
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

_SPECS = {s.name: s for s in (*DISCOVERED_PARAMETER_SPECS, *MAPPED_FACTOR_SPECS)}


def _build(root: Path) -> FactorMapping:
    model = root / "data" / "cars" / "models" / CAR
    model.mkdir(parents=True)
    (model / f"{CAR}.xml").write_text(_MODEL_XML, encoding="utf-8")
    cats = root / "data" / "cars" / "categories"
    cats.mkdir(parents=True)
    (cats / "Cat.xml").write_text(_CATEGORY_XML, encoding="utf-8")
    return FactorMapping(root / "data")


def _bounds(refs: dict, name: str) -> tuple[float, float]:
    ref, spec = refs[name], _SPECS[name]
    return from_sim_unit(ref.min, spec.app_unit, ref.unit), from_sim_unit(ref.max, spec.app_unit, ref.unit)


@settings(max_examples=100, deadline=None)
@given(data=st.data())
def test_values_equal_to_min_or_max_are_accepted(data) -> None:
    with tempfile.TemporaryDirectory() as tmp:
        mapping = _build(Path(tmp))
        refs = {k: v for k, v in {**mapping.discovered_parameters(CAR), **mapping.mapped_factors(CAR)}.items()
                if _SPECS[k].experimental}  # fixed vehicle properties are never valid configuration factors
        assert refs
        names = data.draw(st.lists(st.sampled_from(sorted(refs)), unique=True, min_size=1, max_size=len(refs)))
        config = {n: _bounds(refs, n)[data.draw(st.integers(0, 1))] for n in names}
        validate_configuration(CAR, config, mapping)  # must not raise


def test_every_parameter_accepts_both_of_its_bounds() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        mapping = _build(Path(tmp))
        refs = {k: v for k, v in {**mapping.discovered_parameters(CAR), **mapping.mapped_factors(CAR)}.items()
                if _SPECS[k].experimental}
        assert refs
        for name in refs:
            for bound in _bounds(refs, name):
                validate_configuration(CAR, {name: bound}, mapping)
