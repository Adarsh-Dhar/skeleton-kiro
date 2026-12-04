"""Unit tests for validate_configuration (Requirements 5.5, 5.7, 5.8). Car XML is built in a temp dir."""

from __future__ import annotations

from pathlib import Path

import pytest
from trialforge import AdapterError

from f1lab.adapters.speed_dreams.validation import validate_configuration

CAR = "val-car"
_WHEELS = ("Front Right Wheel", "Front Left Wheel", "Rear Right Wheel", "Rear Left Wheel")
_SUSP = ("Front Right Suspension", "Front Left Suspension", "Rear Right Suspension", "Rear Left Suspension")
_XML = (
    '<?xml version="1.0"?>\n<params name="T">\n<section name="Car"><attnum name="mass" unit="kg" min="800" max="2500" val="1000"/></section>\n'
    + "".join(f'<section name="{w}"><attnum name="pressure" unit="kPa" min="150" max="400" val="200"/></section>\n' for w in _WHEELS)
    + "".join(f'<section name="{s}"><attnum name="spring" unit="kN/m" min="10" max="90" val="40"/></section>\n' for s in _SUSP)
    + "</params>\n"
)


@pytest.fixture()
def datadir(tmp_path: Path) -> Path:
    model = tmp_path / "cars" / "models" / CAR
    model.mkdir(parents=True)
    (model / f"{CAR}.xml").write_text(_XML, encoding="utf-8")
    return tmp_path


def test_accepts_min_and_max(datadir: Path) -> None:
    validate_configuration(CAR, {"suspension": 10.0}, datadir)
    validate_configuration(CAR, {"suspension": 90.0}, datadir)
    validate_configuration(CAR, {}, datadir)


@pytest.mark.parametrize(
    "name,value",
    [
        ("mass", 1200.0),
        ("cx", 0.3),
        ("front_clift", 0.5),
        ("rear_clift", 0.5),
    ],
)
def test_rejects_fixed_vehicle_properties(datadir: Path, name: str, value: float) -> None:
    with pytest.raises(AdapterError, match=f"fixed vehicle property '{name}'"):
        validate_configuration(CAR, {name: value}, datadir)


def test_rejects_out_of_range_naming_every_offender(datadir: Path) -> None:
    with pytest.raises(AdapterError) as err:
        validate_configuration(CAR, {"suspension": 9.9, "tyre_pressure_psi": 60.0}, datadir)
    msg = str(err.value)
    assert "'suspension' value 9.9" in msg and "'tyre_pressure_psi' value 60.0" in msg


def test_rejects_unknown_and_unmapped(datadir: Path) -> None:
    with pytest.raises(AdapterError) as err:
        validate_configuration(CAR, {"bogus": 1.5, "front_wing": 3.0, "rear_wing": 4.0}, datadir)
    msg = str(err.value)
    assert "unknown parameter 'bogus' (value 1.5)" in msg
    assert "unmapped factor 'front_wing' (value 3.0)" in msg
    assert "unmapped factor 'rear_wing' (value 4.0)" in msg


def test_writes_nothing(datadir: Path) -> None:
    before = sorted(p.relative_to(datadir) for p in datadir.rglob("*"))
    with pytest.raises(AdapterError):
        validate_configuration(CAR, {"suspension": -1.0}, datadir)
    assert sorted(p.relative_to(datadir) for p in datadir.rglob("*")) == before
