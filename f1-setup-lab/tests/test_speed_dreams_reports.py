"""Speed Dreams report, recommendation and CSV-export tests (Requirements 8.6 to 8.11, 16.1 to 16.4).

A completed Speed Dreams experiment runs on the FakeRunner against the fixture datadir (no installation):
the report must name the simulation source, show lap time and top speed only, mark recommendations as
predictions, and label every CSV export - including one with zero data rows - with the Provenance_Label.
"""
from __future__ import annotations

import csv
import io
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from test_speed_dreams_adapter_contract import AI, CAR, TRACK, make_datadir

from conftest import wait_done

from f1lab.adapters.speed_dreams.runner import FakeRunner
from f1lab.api.app import create_app
from f1lab.provenance import LABEL_SPEED_DREAMS, SPEED_DREAMS_NOTICE
from f1lab.services.lab import LabService

SD_BODY = {
    "mode": "speed_dreams", "car": CAR, "track": TRACK, "ai_driver": AI, "session_type": "practice", "laps": 3,
    "name": "sd report exp", "hypothesis": "More spring rate is faster on this car.",
    "design": {"method": "random", "n_runs": 4, "run_budget": 10, "seed": 1},
}


@pytest.fixture
def sd_client(tmp_path, db_path, monkeypatch):
    monkeypatch.delenv("SPEED_DREAMS_BIN", raising=False)
    exe = tmp_path / "sd-bin"
    exe.write_text('#!/bin/sh\necho "Speed Dreams v2.4.2"\n')
    exe.chmod(0o755)
    lab = LabService(db_path, data_dir=str(tmp_path), speed_dreams_runner=FakeRunner(),
                     speed_dreams_datadir=make_datadir(tmp_path), speed_dreams_executable=str(exe))
    with TestClient(create_app(db_path, lab_factory=lambda: lab)) as c:
        yield c


@pytest.fixture
def done(sd_client):
    """A completed 4-run Speed Dreams experiment."""
    r = sd_client.post("/api/experiments", json=SD_BODY)
    assert r.status_code == 201, r.text
    eid = r.json()["id"]
    assert sd_client.post(f"/api/experiments/{eid}/execute").status_code == 202
    return wait_done(sd_client, eid)


def _rows(text: str) -> list[dict]:
    return list(csv.DictReader(io.StringIO(text)))


# ------------------------------------------------------------------ report JSON
def test_report_json_names_source_notice_and_prediction(sd_client, done):
    eid = done["id"]
    r = sd_client.get(f"/api/experiments/{eid}/report")
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["source_label"] == LABEL_SPEED_DREAMS
    assert data["notice"] == SPEED_DREAMS_NOTICE and data["synthetic_notice"] == SPEED_DREAMS_NOTICE
    rec = data["recommendation"]
    assert rec["status"] == "recommended"
    # the recommendation is a measured observation plus explicitly labelled predictions, never a claim of real-car data
    joined = " ".join(rec["caveats"]).lower()
    assert "prediction" in joined and "measured run" in joined
    assert "not formula 1" in joined or "simulator" in joined
    assert data["effects"]["effects"]  # factor effects on lap time are present
    # the downloadable report.json carries the same payload
    rj = sd_client.get(f"/api/experiments/{eid}/report.json")
    assert rj.status_code == 200
    assert json.loads(rj.text)["source_label"] == LABEL_SPEED_DREAMS


def test_report_json_has_no_invented_measurements(sd_client, done):
    eid = done["id"]
    data = sd_client.get(f"/api/experiments/{eid}/report").json()
    # run outcomes carry lap_time and top_speed; never stability, sectors or tyre degradation
    for row in sd_client.get(f"/api/experiments/{eid}/runs").json():
        if row["status"] != "completed":
            continue
        assert "lap_time" in row["outcomes"] and "top_speed" in row["outcomes"]
        assert "stability" not in row["outcomes"] and "tyre_degradation" not in row["outcomes"]
    blob = json.dumps(data).lower()
    assert "stability" not in blob and "sector" not in blob and "tyre_degradation" not in blob


# ------------------------------------------------------------------ report HTML
def test_report_html_is_mode_aware_and_carries_the_notice(sd_client, done):
    eid = done["id"]
    r = sd_client.get(f"/api/experiments/{eid}/report.html")
    assert r.status_code == 200
    html = r.text.lower()
    assert "speed dreams simulator" in html
    assert "top speed" in html and "lap" in html
    assert "not formula 1" in html
    assert "prediction" in html or "simulator's model" in html or "simulator" in html
    # nothing invented for Speed Dreams: no stability score, sectors or tyre degradation columns/claims
    assert "stability" not in html and "sector" not in html and "tyre degradation" not in html


# ------------------------------------------------------------------ CSV exports with data rows
def test_csv_exports_carry_provenance_label_with_data_rows(sd_client, done):
    eid = done["id"]
    for kind, column in (("runs", "source"), ("measurements", "provenance_label"), ("effects", "source")):
        r = sd_client.get(f"/api/experiments/{eid}/export/{kind}.csv")
        assert r.status_code == 200, (kind, r.text)
        rows = _rows(r.text)
        assert rows, kind
        assert column in rows[0], (kind, rows[0].keys())
        assert {row[column] for row in rows} == {LABEL_SPEED_DREAMS}, kind
        assert r.headers["x-data-notice"].startswith("Data from the Speed Dreams")
    # measurements really are simulator output: lap_time and top_speed rows exist
    metrics = {row["metric"] for row in _rows(sd_client.get(f"/api/experiments/{eid}/export/measurements.csv").text)}
    assert {"lap_time", "top_speed"} <= metrics
    assert "stability" not in metrics and "tyre_degradation" not in metrics


# ------------------------------------------------------------------ CSV export with zero data rows
def test_measurements_csv_with_zero_data_rows_still_carries_provenance(sd_client):
    r = sd_client.post("/api/experiments", json=SD_BODY)
    assert r.status_code == 201, r.text
    eid = r.json()["id"]  # created but never executed: no measurements exist
    resp = sd_client.get(f"/api/experiments/{eid}/export/measurements.csv")
    assert resp.status_code == 200
    rows = _rows(resp.text)
    assert rows == []
    header = next(csv.reader(io.StringIO(resp.text)))
    assert "provenance_label" in header
    assert resp.headers["x-data-notice"].startswith("Data from the Speed Dreams")
    # the runs CSV still lists the planned runs, all labelled
    run_rows = _rows(sd_client.get(f"/api/experiments/{eid}/export/runs.csv").text)
    assert run_rows and {row["source"] for row in run_rows} == {LABEL_SPEED_DREAMS}
