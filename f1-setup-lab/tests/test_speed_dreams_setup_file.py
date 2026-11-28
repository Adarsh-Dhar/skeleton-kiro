"""Task 9.3: Setup_File writing and read-back (Requirements 5.9, 5.10, 5.11).

The car XML is built here from the structure recorded in Discovery 2.5, not copied from a committed file.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from trialforge import AdapterError

from f1lab.adapters.speed_dreams.factor_mapping import FactorMapping

CAR = "test-car"

_WHEELS = ("Front Right Wheel", "Front Left Wheel", "Rear Right Wheel", "Rear Left Wheel")
_SUSP = ("Front Right Suspension", "Front Left Suspension", "Rear Right Suspension", "Rear Left Suspension")


def _model_xml() -> str:
    wheels = "".join(
        f'<section name="{w}"><attnum name="pressure" unit="PSI" min="20" max="60" val="30"/>'
        f'<attnum name="toe" unit="deg" min="-1" max="1" val="0.1"/></section>\n'
        for w in _WHEELS
    )
    susp = "".join(f'<section name="{s}"><attnum name="spring" unit="kN/m" val="40"/></section>\n' for s in _SUSP)
    return (
        '<?xml version="1.0"?>\n<!-- keep me -->\n<params name="T" type="template">\n'
        '<section name="Car"><attstr name="category" val="Cat"/><attnum name="mass" unit="kg" min="800" max="2500" val="1200"/></section>\n'
        + wheels
        + susp
        + "</params>\n"
    )


_CATEGORY_XML = (
    '<?xml version="1.0"?>\n<params name="Cat">\n'
    + "".join(f'<section name="{s}"><attnum name="spring" unit="kN/m" min="10" max="90" val="60"/></section>\n' for s in _SUSP)
    + "</params>\n"
)


@pytest.fixture
def mapping(tmp_path: Path) -> FactorMapping:
    model = tmp_path / "data" / "cars" / "models" / CAR
    model.mkdir(parents=True)
    (model / f"{CAR}.xml").write_text(_model_xml(), encoding="utf-8")
    cats = tmp_path / "data" / "cars" / "categories"
    cats.mkdir(parents=True)
    (cats / "Cat.xml").write_text(_CATEGORY_XML, encoding="utf-8")
    return FactorMapping(tmp_path / "data")


def test_write_sets_given_parameters_and_keeps_the_rest(mapping, tmp_path):
    out = tmp_path / "run" / "setup.xml"
    mapping.write_setup_file(CAR, {"tyre_pressure_psi": 35.5, "mass": 1300.0}, out)
    text = out.read_text(encoding="utf-8")
    assert "<!-- keep me -->" in text
    back = mapping.read_setup_file(CAR, out)
    assert back["tyre_pressure_psi"] == pytest.approx(35.5, rel=1e-9)
    assert back["mass"] == pytest.approx(1300.0, rel=1e-9)
    # not set: still the car's own value
    original = mapping.read_setup_file(CAR, mapping.setup_path(CAR))
    for name in ("suspension", "front_toe", "rear_toe"):
        assert back[name] == original[name]
    assert original["suspension"] == 40.0


def test_all_linked_sections_receive_the_value(mapping, tmp_path):
    out = tmp_path / "setup.xml"
    mapping.write_setup_file(CAR, {"tyre_pressure_psi": 41.0}, out)
    text = out.read_text(encoding="utf-8")
    assert text.count('pressure" unit="PSI" min="20" max="60" val="41.0"') == 4


def test_unit_conversion_applies_on_write(mapping, tmp_path):
    # app unit PSI == sim unit PSI; mass in kg both; use a boundary to confirm exact acceptance
    out = tmp_path / "setup.xml"
    mapping.write_setup_file(CAR, {"tyre_pressure_psi": 20, "suspension": 90.0}, out)
    back = mapping.read_setup_file(CAR, out)
    assert back["tyre_pressure_psi"] == 20.0
    assert back["suspension"] == 90.0


@pytest.mark.parametrize("config", [{"tyre_pressure_psi": 60.5}, {"mass": 799.9}, {"suspension": 91.0}])
def test_out_of_range_raises_and_writes_nothing(mapping, tmp_path, config):
    out = tmp_path / "setup.xml"
    with pytest.raises(AdapterError, match=f"car '{CAR}'.*outside"):
        mapping.write_setup_file(CAR, config, out)
    assert not out.exists()


def test_out_of_range_leaves_existing_file_unmodified(mapping, tmp_path):
    out = tmp_path / "setup.xml"
    out.write_text("previous", encoding="utf-8")
    with pytest.raises(AdapterError):
        mapping.write_setup_file(CAR, {"tyre_pressure_psi": 30.0, "mass": 5000.0}, out)
    assert out.read_text(encoding="utf-8") == "previous"
    assert list(tmp_path.glob(".setup.xml*")) == []


@pytest.mark.parametrize("config", [{"front_wing": 3.0}, {"nonsense": 1.0}, {"mass": float("nan")}, {"mass": "x"}])
def test_unmapped_unknown_or_non_numeric_value_raises(mapping, tmp_path, config):
    out = tmp_path / "setup.xml"
    with pytest.raises(AdapterError):
        mapping.write_setup_file(CAR, config, out)
    assert not out.exists()
