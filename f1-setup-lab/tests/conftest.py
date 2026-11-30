"""Fixtures: one per-test database, a LabService factory and an API client on it.

Every fixture experiment is a Speed Dreams experiment run by ``ResponsiveFakeRunner`` against the
fixture datadir: the SDK is exercised end to end without a Speed Dreams installation, and run outcomes
depend deterministically on the written car setup.
"""

from __future__ import annotations

import os
import time

import pytest
from fastapi.testclient import TestClient
from test_speed_dreams_adapter_contract import AI, CAR, TRACK, make_datadir

from f1lab.api.app import create_app
from f1lab.services.lab import LabService

from sd_fake import ResponsiveFakeRunner

SD_SESSION = {"mode": "speed_dreams", "car": CAR, "track": TRACK, "ai_driver": AI, "session_type": "practice", "laps": 3}


@pytest.fixture
def db_path(tmp_path):
    return str(tmp_path / "trialforge.db")  # a per-test root database


def fake_executable(path) -> str:
    path.write_text('#!/bin/sh\necho "Speed Dreams v2.4.2"\n')
    os.chmod(path, 0o755)
    return str(path)


def make_sd_lab(tmp_path, db_path, *, runner=None, **kw):
    """A LabService on ``db_path`` whose Speed Dreams runs are faked deterministically (never a production simulator)."""
    return LabService(
        db_path,
        data_dir=str(tmp_path / "lab-data"),
        speed_dreams_runner=runner or ResponsiveFakeRunner(),
        speed_dreams_datadir=make_datadir(tmp_path),
        speed_dreams_executable=fake_executable(tmp_path / "sd-bin"),
        **kw,
    )


@pytest.fixture
def sd_lab(tmp_path, db_path, monkeypatch):
    """A LabService on the per-test database whose Speed Dreams runs are faked deterministically."""
    monkeypatch.delenv("SPEED_DREAMS_BIN", raising=False)
    return make_sd_lab(tmp_path, db_path)


@pytest.fixture
def client(tmp_path, db_path, sd_lab):
    with TestClient(create_app(db_path, lab_factory=lambda: sd_lab)) as c:
        c.lab = sd_lab
        yield c


def wait_done(client, exp_id, timeout=60):
    """Poll until no run is queued/running."""
    end = time.time() + timeout
    while time.time() < end:
        d = client.get(f"/api/experiments/{exp_id}").json()
        if d["counts"]["queued"] + d["counts"]["running"] == 0:
            return d
        time.sleep(0.05)
    raise AssertionError(f"experiment {exp_id} did not finish in {timeout}s")


@pytest.fixture
def make_experiment(client):
    counter = iter(range(1, 1000))

    def _make(**kw):
        body = {**SD_SESSION, "name": "test experiment", "experiment_id": f"test-exp-{next(counter)}", **kw}
        body.setdefault("design", {"method": "full_factorial", "replicates": 2, "run_budget": 40, "seed": 1})
        body.setdefault("simulator", {"max_retries": 1})
        r = client.post("/api/experiments", json=body)
        assert r.status_code == 201, r.text
        return r.json()

    return _make


@pytest.fixture
def run_experiment(client, make_experiment):
    def _run(**kw):
        d = make_experiment(**kw)
        assert client.post(f"/api/experiments/{d['id']}/execute").status_code == 202
        return wait_done(client, d["id"])

    return _run
