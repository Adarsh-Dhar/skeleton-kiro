"""Task 9.1: parameter references, unit conversion and Setup_File reading (Requirements 5.1-5.4, 5.6, 5.12)."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest
from trialforge import AdapterError

from f1lab.adapters.speed_dreams import factor_mapping as fm
from f1lab.adapters.speed_dreams.factor_mapping import FactorMapping, ParameterRef, from_sim_unit, to_sim_unit

FIXTURES = Path(__file__).parent / "fixtures" / "speed_dreams"
CAR = "sc-cavallo-360"


def _datadir(tmp_path: Path, *, category: bool = True) -> Path:
    """A datadir laid out as Speed Dreams has it, filled from the measured fixtures."""
    model = tmp_path / "cars" / "models" / CAR
    model.mkdir(parents=True)
    shutil.copy(FIXTURES / f"setup_{CAR}.xml", model / f"{CAR}.xml")
    if category:
        cats = tmp_path / "cars" / "categories"
        cats.mkdir(parents=True)
        shutil.copy(FIXTURES / "category_Supercars.xml", cats / "Supercars.xml")
    return tmp_path


def test_mapped_factors_read_measured_ranges(tmp_path):
    got = FactorMapping(_datadir(tmp_path)).mapped_factors(CAR)
    # model leaf range for the tyre, category range for the spring; wings have no angle so they are Unmapped
    assert got == {
        "tyre_pressure_psi": ParameterRef("Front Right Wheel", "pressure", "PSI", 22.0, 55.0),
        "suspension": ParameterRef("Front Right Suspension", "spring", "kN/m", 10.0, 90.0),
    }


def test_discovered_parameters_have_real_range_and_unit(tmp_path):
    got = FactorMapping(_datadir(tmp_path)).discovered_parameters(CAR)
    assert got["mass"] == ParameterRef("Car", "mass", "kg", 800.0, 2500.0)
    assert got["front_clift"] == ParameterRef("Aerodynamics", "front Clift", "none", 0.0, 1.0)
    assert got["brake_balance"] == ParameterRef("Brake System", "front-rear brake repartition", "none", 0.4, 0.7)
    assert (got["front_toe"].min, got["front_toe"].max) == (-1.0, 1.0)
    assert (got["rear_toe"].min, got["rear_toe"].max) == (-0.25, 0.25)
    # the model gives N/m, the category kN/m: the range is expressed in the model's unit
    assert got["anti_roll_bar_spring"] == ParameterRef("Front Anti-Roll Bar", "spring", "N/m", 0.0, 90000.0)
    assert "initial_fuel" not in got


def test_missing_setup_file_names_the_car(tmp_path):
    with pytest.raises(AdapterError, match=f"car '{CAR}'.*Setup_File not found"):
        FactorMapping(tmp_path).mapped_factors(CAR)


def test_unreadable_setup_file_names_the_car(tmp_path):
    d = _datadir(tmp_path)
    (d / "cars" / "models" / CAR / f"{CAR}.xml").write_text("<params><section", encoding="utf-8")
    with pytest.raises(AdapterError, match=f"car '{CAR}'.*unreadable"):
        FactorMapping(d).mapped_factors(CAR)


def test_missing_category_file_raises_without_default_range(tmp_path):
    with pytest.raises(AdapterError, match=rf"car '{CAR}'.*Front Right Suspension/spring.*category file 'Supercars' is missing"):
        FactorMapping(_datadir(tmp_path, category=False)).mapped_factors(CAR)


def test_missing_maximum_names_car_and_item(tmp_path):
    d = _datadir(tmp_path)
    cat = d / "cars" / "categories" / "Supercars.xml"
    cat.write_text(cat.read_text(encoding="utf-8").replace(' min="10" max="90" val="60"', ' min="10" val="60"'), encoding="utf-8")
    with pytest.raises(AdapterError, match=rf"car '{CAR}'.*Front Right Suspension/spring.*maximum"):
        FactorMapping(d).mapped_factors(CAR)


def test_invalid_car_name_is_rejected(tmp_path):
    with pytest.raises(AdapterError, match="not a valid car name"):
        FactorMapping(tmp_path).mapped_factors("../etc")


def test_one_parameter_per_factor_and_no_shared_pair():
    fm._check_spec_tables(fm.MAPPED_FACTOR_SPECS, fm.DISCOVERED_PARAMETER_SPECS)
    clash = (fm.FactorSpec("a", ("Car",), "mass", "kg"), fm.FactorSpec("b", ("Car",), "mass", "kg"))
    with pytest.raises(ValueError, match="share Car/mass"):
        fm._check_spec_tables(clash)
    assert FactorMapping("x").linked_sections("tyre_pressure_psi")[0] == "Front Right Wheel"


def test_unit_conversion_examples():
    assert to_sim_unit(29.0, "PSI", "PSI") == 29.0
    assert to_sim_unit(1.0, "kN/m", "N/m") == 1000.0
    assert from_sim_unit(1000.0, "kN/m", "N/m") == 1.0
    assert to_sim_unit(1.0, "PSI", "kPa") == pytest.approx(6.894757293168)
    with pytest.raises(AdapterError, match="no conversion"):
        to_sim_unit(1.0, "PSI", "kg")
