"""Task 13.4: simulator-status routes, /api/meta modes and session options, failed-run diagnostics, and the
rejection of a speed_dreams create request while the Simulator_Status is unavailable (Requirements 1.1, 1.9, 7.13, 9.1, 9.2, 9.5, 9.7)."""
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
def working(tmp_path, db_path, monkeypatch):
    monkeypatch.delenv("SPEED_DREAMS_BIN", raising=False)
    datadir = make_datadir(tmp_path)
    lab = LabService(db_path, data_dir=str(tmp_path), speed_dreams_runner=FakeRunner(), speed_dreams_datadir=datadir,
                     speed_dreams_executable=_exe(tmp_path / "sd"))  # fmt: skip
    with TestClient(create_app(db_path, lab_factory=lambda: lab)) as c:
        yield c


@pytest.fixture
def broken(tmp_path, db_path, monkeypatch):
    monkeypatch.delenv("SPEED_DREAMS_BIN", raising=False)
    lab = LabService(db_path, data_dir=str(tmp_path), speed_dreams_executable=str(tmp_path / "missing"))
    with TestClient(create_app(db_path, lab_factory=lambda: lab)) as c:
        yield c


SD = {"mode": "speed_dreams", "car": CAR, "track": TRACK, "ai_driver": AI, "session_type": "practice", "laps": 3,
      "name": "sd", "design": {"method": "full_factorial", "replicates": 1, "center_points": 0, "run_budget": 10}}  # fmt: skip


def test_status_available_lists_options_and_meta_offers_only_speed_dreams(working):
    st = working.get("/api/meta/simulator-status").json()
    assert st["installed"] and st["version"] == "2.4.2" and st["reason"] is None and CAR in st["cars"] and TRACK in st["tracks"]
    assert "+" in st["checked_at"] or st["checked_at"].endswith("Z") or "-" in st["checked_at"][10:]  # ISO 8601 with offset
    meta = working.get("/api/meta").json()
    assert [m["id"] for m in meta["modes"]] == ["speed_dreams"] and meta["modes"][0]["available"] is True
    assert meta["session_options"]["cars"] == st["cars"] and meta["session_options"]["ai_drivers"] == st["ai_drivers"]
    again = working.post("/api/meta/simulator-status/check").json()
    assert again["installed"] and again["checked_at"] >= st["checked_at"]


def test_status_unavailable_has_one_reason_empty_lists_and_blocks_speed_dreams(broken):
    st = broken.get("/api/meta/simulator-status").json()
    assert not st["installed"] and st["reason"] == "executable missing" and st["install_instructions"] == "f1-setup-lab/README.md"
    assert st["cars"] == st["tracks"] == st["ai_drivers"] == st["session_types"] == []
    meta = broken.get("/api/meta").json()
    sd = next(m for m in meta["modes"] if m["id"] == "speed_dreams")
    assert sd["available"] is False and sd["reason"] == "executable missing"
    assert all(v == [] for v in meta["session_options"].values())
    r = broken.post("/api/experiments", json=SD)
    assert r.status_code == 422 and "executable missing" in r.text
    assert broken.get("/api/experiments").json() == []  # nothing was created
    # there is no fallback source: a synthetic request is rejected like any other non-Speed-Dreams mode
    assert broken.post("/api/experiments", json={"name": "still works", "mode": "synthetic"}).status_code == 422


class _RunsFailRunner(FakeRunner):
    """Every run fails with exit 3 except the preflight (baseline and pilot runs), which must pass for runs to start.

    The exit code is chosen per run directory instead of saved/restored: pilot preflight runs execute
    concurrently, so a save/restore would race and leak the wrong code into a neighbouring run."""

    async def wait(self, handle):
        name = handle.run_dir.name
        self.exit_code = 0 if name == "baseline" or name.startswith("pilot-") else 3
        return await super().wait(handle)


def test_failed_run_row_has_reason_and_diagnostics_link(tmp_path, db_path, monkeypatch):
    from conftest import wait_done

    monkeypatch.delenv("SPEED_DREAMS_BIN", raising=False)
    lab = LabService(db_path, data_dir=str(tmp_path), speed_dreams_runner=_RunsFailRunner(exit_code=3), speed_dreams_datadir=make_datadir(tmp_path),
                     speed_dreams_executable=_exe(tmp_path / "sd"))  # fmt: skip
    with TestClient(create_app(db_path, lab_factory=lambda: lab)) as c:
        body = {**SD, "simulator": {"max_retries": 0, "latency_seconds": 0.0}, "design": SD["design"]}
        created = c.post("/api/experiments", json=body)
        assert created.status_code == 201, created.text
        d = created.json()
        assert c.post(f"/api/experiments/{d['id']}/execute").status_code == 202
        done = wait_done(c, d["id"])
        rows = c.get(f"/api/experiments/{d['id']}/runs").json()
        failed = [r for r in rows if r["status"] == "failed"]
        assert failed and done["counts"]["failed"] == len(failed)
        for r in failed:
            assert "status 3" in r["failure_reason"] and r["diagnostics_url"] == f"/api/experiments/{d['id']}/runs/{r['run_id']}/diagnostics"
            diag = c.get(r["diagnostics_url"])
            assert diag.status_code == 200 and diag.json()["run_directory"] and diag.json()["stdout_tail"]
        assert c.get(f"/api/experiments/{d['id']}/runs/nope/diagnostics").status_code == 404
