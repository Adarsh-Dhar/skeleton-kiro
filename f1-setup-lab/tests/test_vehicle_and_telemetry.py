"""Unit tests for the application-owned simulator model."""

import pytest

from f1lab.adapters.vehicle_model import BASELINE, FACTORS, rng_for, run_level, stint, vehicle_model


def test_vehicle_model_is_deterministic_and_internally_consistent():
    m1, m2 = vehicle_model(BASELINE), vehicle_model(dict(BASELINE))
    assert m1 == m2
    assert m1["lap_time"] == pytest.approx(m1["sector_1"] + m1["sector_2"] + m1["sector_3"])
    assert 0 <= m1["stability"] <= 100 and 60 < m1["lap_time"] < 100
    assert vehicle_model({}) == vehicle_model(BASELINE)  # missing factors fall back to the baseline


def test_less_downforce_is_faster_but_less_stable_so_the_constraint_matters():
    low = vehicle_model({"front_wing": 15, "rear_wing": 19})
    mid = vehicle_model({"front_wing": 25, "rear_wing": 29})
    assert low["lap_time"] < mid["lap_time"] and low["stability"] < mid["stability"]
    assert low["stability"] < 85 <= mid["stability"]


def test_balance_and_tyre_pressure_have_interior_optima():
    base = vehicle_model(BASELINE)["lap_time"]
    assert vehicle_model({**BASELINE, "rear_wing": BASELINE["rear_wing"] + 15})["lap_time"] > base
    assert (
        vehicle_model({**BASELINE, "tyre_pressure_psi": 18})["lap_time"] > vehicle_model({**BASELINE, "tyre_pressure_psi": 22})["lap_time"]
    )


def test_stint_is_reproducible_per_run_and_replicates_differ():
    a, b, c = stint(BASELINE, "run-1", 5, 0.0), stint(BASELINE, "run-1", 5, 0.0), stint(BASELINE, "run-2", 5, 0.0)
    assert a == b and a != c
    assert [lap["lap"] for lap in a] == [1, 2, 3, 4, 5] and all(
        abs(lap["lap_time"] - sum(lap[k] for k in ("sector_1", "sector_2", "sector_3"))) < 1e-9 for lap in a
    )
    assert run_level(BASELINE, "run-1") == run_level(BASELINE, "run-1")
    assert rng_for("x").random() == rng_for("x").random()


def test_slow_lap_injection():
    laps = stint(BASELINE, "r", 200, 1.0)
    assert all(lap["sector_2"] > vehicle_model(BASELINE)["sector_2"] + 1.0 for lap in laps)


def test_factor_names():
    assert set(FACTORS) == {"front_wing", "rear_wing", "suspension", "tyre_pressure_psi"}
