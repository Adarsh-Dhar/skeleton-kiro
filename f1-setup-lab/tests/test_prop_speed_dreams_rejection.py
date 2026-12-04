"""Property 5: Out-of-range and unmapped configurations are rejected before any process starts.

**Validates: Requirements 5.5, 5.8**

Any configuration with at least one out-of-range value, unknown parameter, Unmapped_Factor or non-finite
value raises one ``AdapterError`` naming every offender and its value. Validation creates no Run_Directory
and leaves every Setup_File byte-identical. The car XML is built in a temporary directory.
"""

from __future__ import annotations

import tempfile
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from trialforge import AdapterError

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

# No wing attributes: front_wing and rear_wing are Unmapped_Factors for this car.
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

_UNMAPPED = ("front_wing", "rear_wing")
_SPECS = {s.name: s for s in (*DISCOVERED_PARAMETER_SPECS, *MAPPED_FACTOR_SPECS)}


def _build(root: Path) -> FactorMapping:
    model = root / "data" / "cars" / "models" / CAR
    model.mkdir(parents=True)
    (model / f"{CAR}.xml").write_text(_MODEL_XML, encoding="utf-8")
    cats = root / "data" / "cars" / "categories"
    cats.mkdir(parents=True)
    (cats / "Cat.xml").write_text(_CATEGORY_XML, encoding="utf-8")
    return FactorMapping(root / "data")


def _snapshot(root: Path) -> dict[str, bytes | None]:
    return {str(p.relative_to(root)): (p.read_bytes() if p.is_file() else None) for p in sorted(root.rglob("*"))}


@st.composite
def _bad_configs(draw, refs_names: list[str]):
    """A mapping of offenders {name: ("range"|"unknown"|"unmapped"|"nonfinite", draw spec)} plus valid extras."""
    kinds: dict[str, str] = {}
    for name in draw(st.lists(st.sampled_from(refs_names), unique=True, max_size=len(refs_names))):
        kinds[name] = draw(st.sampled_from(["range", "nonfinite", "valid"]))
    for name in draw(st.lists(st.sampled_from(_UNMAPPED), unique=True, max_size=2)):
        kinds[name] = "unmapped"
    for name in draw(st.lists(st.from_regex(r"unknown_[a-z]{1,8}", fullmatch=True), unique=True, max_size=2)):
        kinds[name] = "unknown"
    if not any(k != "valid" for k in kinds.values()):
        kinds[draw(st.sampled_from(refs_names))] = "range"
    return kinds


@settings(max_examples=100, deadline=None)
@given(data=st.data())
def test_invalid_configurations_are_rejected_without_side_effects(data) -> None:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        mapping = _build(root)
        refs = {k: v for k, v in {**mapping.discovered_parameters(CAR), **mapping.mapped_factors(CAR)}.items()
                if _SPECS[k].experimental}  # fixed vehicle properties are rejected separately, never as range offenders
        kinds = data.draw(_bad_configs(sorted(refs)))

        config: dict[str, float] = {}
        offenders: dict[str, float] = {}
        for name, kind in kinds.items():
            if kind in ("unknown", "unmapped"):
                config[name] = offenders[name] = data.draw(st.floats(-1e6, 1e6, allow_nan=False))
            elif kind == "nonfinite":
                config[name] = offenders[name] = data.draw(st.sampled_from([float("nan"), float("inf"), float("-inf")]))
            else:
                ref, spec = refs[name], _SPECS[name]
                lo = from_sim_unit(ref.min, spec.app_unit, ref.unit)
                hi = from_sim_unit(ref.max, spec.app_unit, ref.unit)
                lo, hi = min(lo, hi), max(lo, hi)
                span = max(hi - lo, 1.0)
                if kind == "valid":
                    config[name] = lo + data.draw(st.floats(0.0, 1.0)) * (hi - lo)
                    config[name] = min(max(config[name], lo), hi)
                else:
                    margin = span * data.draw(st.floats(1e-2, 10.0))
                    config[name] = offenders[name] = (
                        hi + margin if data.draw(st.booleans()) else lo - margin
                    )

        before = _snapshot(root)
        with pytest.raises(AdapterError) as exc:
            validate_configuration(CAR, config, mapping)
        message = str(exc.value)
        for name, value in offenders.items():
            assert name in message, (name, message)
            assert str(value) in message, (name, value, message)
        for name, kind in kinds.items():
            if kind == "valid":
                assert f"'{name}'" not in message, (name, message)
        # Nothing was created (no Run_Directory) and no Setup_File changed.
        assert _snapshot(root) == before
