"""Meta endpoints for the Speed Dreams form: per-car factors, run estimate, and extra_parameters on create."""
from __future__ import annotations

import os

import pytest
from fastapi.testclient import TestClient
from test_speed_dreams_adapter_contract import AI, CAR, TRACK, make_datadir

from f1lab.adapters.speed_dreams.runner import FakeRunner
from f1lab.api.app import create_app
from f1lab.services.lab import LabService


def _exe(path):
    path.write_text('#!/bin/sh\necho "Speed Dreams v2.4.2"\n')
    os.chmod(path, 0o755)
    return str(path)


@pytest.fixture
def client(tmp_path, db_path, monkeypatch):
    monkeypatch.delenv("SPEED_DREAMS_BIN", raising=False)
    lab = LabService(db_path, data_dir=str(tmp_path), speed_dreams_runner=FakeRunner(), speed_dreams_datadir=make_datadir(tmp_path),
                     speed_dreams_executable=_exe(tmp_path / "sd"))  # fmt: skip
    with TestClient(create_app(db_path, lab_factory=lambda: lab)) as c:
        yield c


SD = {"mode": "speed_dreams", "car": CAR, "track": TRACK, "ai_driver": AI, "session_type": "practice", "laps": 3,
      "name": "sd", "design": {"method": "full_factorial", "replicates": 1, "center_points": 0, "run_budget": 10}}  # fmt: skip


def test_car_factors_lists_mapped_and_discovered_with_real_ranges(client):
    r = client.get("/api/meta/car-factors", params={"car": CAR})
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["car"] == CAR
    # sc-cavallo-360 has no wing angles: they must not appear as mapped factors
    assert set(d["mapped"]) == {"tyre_pressure_psi", "suspension"}
    for name, f in d["mapped"].items():
        assert f["low"] < f["high"] and f["unit"] and f["parameter"] and f["label"]
    # mass/cx/clift are fixed vehicle properties: resolvable but never offered as factors
    assert "mass" not in d["discovered"] and "cx" not in d["discovered"] and "front_clift" not in d["discovered"]
    assert "brake_balance" in d["discovered"] and "front_ride_height" in d["discovered"]
    assert client.get("/api/meta/car-factors", params={"car": "no-such-car"}).status_code in (400, 422)


def test_run_estimate_reports_budget_and_minutes(client):
    r = client.get("/api/meta/run-estimate", params={"laps": 3, "run_budget": 10})
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["run_budget_max"] >= 10 and d["per_run_seconds"] > 0 and d["estimated_minutes"] >= 1
    assert client.get("/api/meta/run-estimate", params={"laps": 0, "run_budget": 1}).status_code == 422
    assert client.get("/api/meta/run-estimate", params={"laps": 3, "run_budget": 0}).status_code == 422


def test_extra_parameters_become_experiment_factors(client):
    body = {**SD, "extra_parameters": ["brake_balance"], "design": {**SD["design"], "method": "random", "n_runs": 4, "run_budget": 12}}
    r = client.post("/api/experiments", json=body)
    assert r.status_code == 201, r.text
    names = {f["name"] for f in r.json()["factors"]}
    assert {"tyre_pressure_psi", "suspension", "brake_balance"} <= names


def test_extra_parameters_reject_unknown_and_unavailable(client):
    body = {**SD, "extra_parameters": ["not_a_parameter"]}
    r = client.post("/api/experiments", json=body)
    assert r.status_code == 422 and "not_a_parameter" in r.text
    # the request is rejected: the mode defaults to the simulator and the session options are required
    r = client.post("/api/experiments", json={"name": "syn", "extra_parameters": ["mass"]})
    assert r.status_code == 422 and "session option" in r.text
    # fixed vehicle properties resolve but are refused as experiment factors
    r = client.post("/api/experiments", json={**SD, "extra_parameters": ["mass"]})
    assert r.status_code == 422 and "fixed vehicle property" in r.text
