"""Opt-in real-simulator tests: run only with RUN_SPEEDDREAMS_TESTS=1 and an installed Speed Dreams.

These launch the real Speed Dreams executable. They are skipped by default and by ``scripts/check-release.sh``
unless the opt-in variable is set; with the variable set but no installation they report SKIPPED, never PASSED.
"""
from __future__ import annotations

import os

import pytest

pytestmark = pytest.mark.skipif(
    os.environ.get("RUN_SPEEDDREAMS_TESTS") != "1",
    reason="opt-in: RUN_SPEEDDREAMS_TESTS=1",
)


def _installed() -> bool:
    try:
        from f1lab.adapters.speed_dreams.status import SimulatorStatusProbe
        return SimulatorStatusProbe().check(timeout_s=5.0).installed
    except Exception:
        return False


requires_install = pytest.mark.skipif(not _installed(), reason="no Speed Dreams installation present")


@requires_install
def test_real_speed_dreams_experiment_completes(tmp_path):
    """A complete small experiment through the real simulator; passes only when it completes with lap times."""
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient

    from f1lab.api.app import create_app
    from f1lab.services.lab import LabService

    lab = LabService(str(tmp_path / "t.db"), data_dir=str(tmp_path / "data"))
    with TestClient(create_app(str(tmp_path / "t.db"), lab_factory=lambda: lab)) as c:
        status = c.get("/api/meta/simulator-status").json()
        assert status["installed"], status.get("reason")
        car, track = status["cars"][0], status["tracks"][0]
        body = {
            "mode": "speed_dreams", "car": car, "track": track,
            "ai_driver": status["ai_drivers"][0], "session_type": status["session_types"][0] or "practice",
            "laps": 1, "name": "real-sim-optin",
            "design": {"method": "random", "n_runs": 2, "run_budget": 2},
        }
        created = c.post("/api/experiments", json=body)
        assert created.status_code == 201, created.text
        eid = created.json()["id"]
        assert c.post(f"/api/experiments/{eid}/execute").status_code == 202
        import time
        for _ in range(600):
            d = c.get(f"/api/experiments/{eid}").json()
            if d["counts"]["completed"] + d["counts"]["failed"] >= 2:
                break
            time.sleep(2)
        assert d["counts"]["completed"] >= 1, d["counts"]
        lap_times = [r["outcomes"].get("lap_time") for r in d["runs"] if r["status"] == "completed"]
        assert any(v is not None for v in lap_times)
