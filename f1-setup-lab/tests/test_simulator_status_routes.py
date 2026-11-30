"""Task 13.6: the simulator-status routes are read-only, re-checkable within 5 seconds, keep the previous result on a
timed-out check, and a failed check leaves the Synthetic_Adapter untouched with empty option lists
(Requirements 9.2, 9.4, 9.5, 9.7, 9.8)."""
from __future__ import annotations

import os
import time
from pathlib import Path

from conftest import wait_done
from fastapi.testclient import TestClient
from test_speed_dreams_adapter_contract import CAR, TRACK, make_datadir

from f1lab.api.app import create_app
from f1lab.services.lab import LabService

OK_SCRIPT = '#!/bin/sh\nif [ -f "$0.slow" ]; then sleep 8; fi\necho "Speed Dreams v2.4.2"\n'


def _exe(path: Path) -> str:
    path.write_text(OK_SCRIPT)
    os.chmod(path, 0o755)
    return str(path)


def _lab(tmp_path: Path, db_path: str, exe: str, datadir) -> LabService:
    return LabService(db_path, data_dir=str(tmp_path), speed_dreams_datadir=datadir, speed_dreams_executable=exe)


def _snapshot(root: Path) -> dict[str, tuple[int, int]]:
    return {str(p): (p.stat().st_size, p.stat().st_mtime_ns) for p in sorted(root.rglob("*"))}


def test_status_routes_write_nothing_and_recheck_within_five_seconds(tmp_path, db_path, monkeypatch):
    monkeypatch.delenv("SPEED_DREAMS_BIN", raising=False)
    datadir = make_datadir(tmp_path)
    exe = _exe(tmp_path / "sd")
    lab = _lab(tmp_path, db_path, exe, datadir)
    with TestClient(create_app(db_path, lab_factory=lambda: lab)) as c:
        before = _snapshot(Path(datadir))
        exe_before = (Path(exe).read_text(), Path(exe).stat().st_mtime_ns)
        assert c.get("/api/meta/simulator-status").status_code == 200
        t0 = time.monotonic()
        r = c.post("/api/meta/simulator-status/check")
        elapsed = time.monotonic() - t0
        assert r.status_code == 200 and r.json()["installed"] and elapsed < 5
        assert c.get("/api/meta").status_code == 200
        assert _snapshot(Path(datadir)) == before  # no Speed Dreams file was written
        assert (Path(exe).read_text(), Path(exe).stat().st_mtime_ns) == exe_before
        # read-only: write verbs on the GET route are not offered
        for verb in (c.put, c.delete, c.patch):
            assert verb("/api/meta/simulator-status").status_code in (404, 405)


def test_timed_out_check_reports_timeout_and_keeps_previous_result(tmp_path, db_path, monkeypatch):
    monkeypatch.delenv("SPEED_DREAMS_BIN", raising=False)
    datadir = make_datadir(tmp_path)
    exe = _exe(tmp_path / "sd")
    lab = _lab(tmp_path, db_path, exe, datadir)
    with TestClient(create_app(db_path, lab_factory=lambda: lab)) as c:
        good = c.get("/api/meta/simulator-status").json()
        assert good["installed"] and good["reason"] is None
        Path(exe + ".slow").write_text("")  # the next check takes 8 s
        t0 = time.monotonic()
        late = c.post("/api/meta/simulator-status/check").json()
        assert time.monotonic() - t0 < 7  # bounded near 5 s, not the full 8 s
        assert late["reason"] == "check timed out" and late["checked_at"] >= good["checked_at"]
        # previous successful result is kept
        assert late["installed"] and late["version"] == good["version"]
        assert late["cars"] == good["cars"] and CAR in late["cars"] and TRACK in late["tracks"]
        assert c.get("/api/meta/simulator-status").json()["reason"] == "check timed out"


def test_failed_check_returns_empty_lists_and_speed_dreams_results_stay_identical(tmp_path, db_path, monkeypatch):
    """A failed check empties the option lists and disables the only mode; stored Speed Dreams results are unaffected."""
    monkeypatch.delenv("SPEED_DREAMS_BIN", raising=False)
    datadir = make_datadir(tmp_path)
    exe = _exe(tmp_path / "sd")
    body = {"experiment_id": "sd-identical", "name": "sd", "mode": "speed_dreams",
            "car": CAR, "track": TRACK, "ai_driver": "simplix", "session_type": "practice", "laps": 3,
            "simulator": {"max_retries": 0},
            "design": {"method": "ofat", "replicates": 1, "run_budget": 12}}  # fmt: skip

    def run_sd(client):
        assert client.post("/api/experiments", json=body).status_code == 201
        assert client.post("/api/experiments/sd-identical/execute").status_code == 202
        wait_done(client, "sd-identical")
        rows = client.get("/api/experiments/sd-identical/runs").json()
        csv = client.get("/api/experiments/sd-identical/export/runs.csv").text
        return rows, csv

    from sd_fake import ResponsiveFakeRunner

    lab1 = LabService(db_path, data_dir=str(tmp_path), speed_dreams_runner=ResponsiveFakeRunner(),
                      speed_dreams_datadir=datadir, speed_dreams_executable=exe)
    with TestClient(create_app(db_path, lab_factory=lambda: lab1)) as c:
        assert c.get("/api/meta/simulator-status").json()["installed"]
        rows_before, csv_before = run_sd(c)
    assert rows_before and all(r["status"] == "completed" for r in rows_before)

    os.remove(exe)  # the installation disappears
    # the stored experiment lives in db_path: re-open the same database with a fresh LabService
    lab3 = LabService(db_path, data_dir=str(tmp_path), speed_dreams_runner=ResponsiveFakeRunner(),
                      speed_dreams_datadir=datadir, speed_dreams_executable=exe)
    with TestClient(create_app(db_path, lab_factory=lambda: lab3)) as c:
        st = c.post("/api/meta/simulator-status/check").json()
        assert not st["installed"] and st["reason"] == "executable missing"
        assert st["cars"] == st["tracks"] == st["ai_drivers"] == st["session_types"] == []
        meta = c.get("/api/meta").json()
        assert all(v == [] for v in meta["session_options"].values())
        assert [m["id"] for m in meta["modes"]] == ["speed_dreams"] and meta["modes"][0]["available"] is False
        # the stored experiment and its results remain readable and identical
        rows_after = c.get("/api/experiments/sd-identical/runs").json()
        csv_after = c.get("/api/experiments/sd-identical/export/runs.csv").text
        detail = c.get("/api/experiments/sd-identical").json()
        assert detail["mode"] == "speed_dreams" and detail["source_label"] == "SIMULATION"
        # and a new experiment cannot be created while the simulator is unavailable
        assert c.post("/api/experiments", json={**body, "experiment_id": "sd-new"}).status_code == 422

    assert csv_after == csv_before
    assert [(r["run_id"], r["status"], r["outcomes"]) for r in rows_after] == [(r["run_id"], r["status"], r["outcomes"]) for r in rows_before]
