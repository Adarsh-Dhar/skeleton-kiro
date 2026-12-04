"""Pre-creation audit: ``POST /api/experiments/validate`` reports every issue for an experiment draft
without creating anything, and ``POST /api/experiments`` refuses a draft the audit fails.

**Validates: the pre-experiment validation and capability-check stage.**
"""
from __future__ import annotations

from fastapi.testclient import TestClient

from conftest import SD_SESSION, make_sd_lab
from f1lab.adapters.speed_dreams.runner import FakeRunner
from f1lab.api.app import create_app


def body(**kw):
    # full_factorial: the fixture car has two adjustable mapped factors, too few for fractional_factorial
    return {**SD_SESSION, "name": "audit draft",
            "design": {"method": "full_factorial", "replicates": 2, "run_budget": 40, "seed": 1}, **kw}


def test_audit_passes_a_valid_draft_and_creates_nothing(client):
    r = client.post("/api/experiments/validate", json=body())
    assert r.status_code == 200, r.text
    rep = r.json()
    assert rep["status"] in ("pass", "warn") and rep["created"] is False
    assert rep["design"]["runs_planned"] > 0 and rep["design"]["method"]
    ids = {c["id"] for c in rep["checks"]}
    assert {"simulator", "session_options", "car_setup", "design", "feasibility", "measurements", "seed"} <= ids
    assert client.get("/api/experiments").json() == []


def test_audit_reports_unknown_session_options(client):
    rep = client.post("/api/experiments/validate", json=body(track="nowhere", ai_driver="ghost")).json()
    assert rep["status"] == "fail"
    errors = {(c["field"], c["level"]) for c in rep["checks"]}
    assert ("track", "error") in errors and ("ai_driver", "error") in errors
    assert client.get("/api/experiments").json() == []


def test_audit_reports_unknown_car_and_bad_budget(client):
    rep = client.post("/api/experiments/validate", json=body(
        car="no-such-car",
        design={"method": "random", "n_runs": 3, "run_budget": 5000, "seed": 1,
                "replicates": 2, "center_points": 2})).json()
    assert rep["status"] == "fail"
    fields = {c["field"] for c in rep["checks"] if c["level"] == "error"}
    assert "car" in fields and "design.run_budget" in fields


def test_audit_reports_unavailable_extra_parameter(client):
    rep = client.post("/api/experiments/validate",
                      json=body(extra_parameters=["front_clift"])).json()
    assert rep["status"] == "fail"
    assert any(c["level"] == "error" and "fixed vehicle property" in c["message"]
               for c in rep["checks"])


def test_audit_warns_about_unmapped_wing_factors(client):
    rep = client.post("/api/experiments/validate", json=body()).json()
    assert any(c["id"] == "car_setup" and c["level"] == "info" and "front_wing" in c["message"]
               for c in rep["checks"])


def test_create_is_blocked_when_the_audit_fails(client):
    r = client.post("/api/experiments", json=body(track="nowhere", experiment_id="audit-blocked"))
    assert r.status_code == 422, r.text
    assert {i["field"] for i in r.json()["detail"]} >= {"track"}
    assert client.get("/api/experiments").json() == []
    assert client.get("/api/experiments/audit-blocked").status_code == 404


def test_create_still_works_for_a_passing_draft(client):
    draft = body(experiment_id="audit-ok")
    assert client.post("/api/experiments/validate", json=draft).json()["status"] != "fail"
    assert client.post("/api/experiments", json=draft).status_code == 201


def test_smoke_test_runs_a_disposable_session(client):
    rep = client.post("/api/experiments/validate", json=body(smoke_test=True)).json()
    assert rep["smoke_test"]["ran"] is True and rep["smoke_test"]["completed_lap"] is True
    assert rep["smoke_test"]["best_lap_time"] > 0
    assert client.get("/api/experiments").json() == []


def test_smoke_test_failure_is_an_audit_error(tmp_path, db_path, monkeypatch):
    monkeypatch.delenv("SPEED_DREAMS_BIN", raising=False)
    lab = make_sd_lab(tmp_path, db_path, runner=FakeRunner(crash=True))
    with TestClient(create_app(db_path, lab_factory=lambda: lab)) as c:
        rep = c.post("/api/experiments/validate", json=body(smoke_test=True)).json()
    assert rep["smoke_test"]["ran"] is True and rep["smoke_test"]["completed_lap"] is False
    assert rep["status"] == "fail"
    assert any(c["id"] == "smoke_test" and c["level"] == "error" for c in rep["checks"])


def test_smoke_test_is_skipped_when_static_checks_fail(client):
    rep = client.post("/api/experiments/validate",
                      json=body(track="nowhere", smoke_test=True)).json()
    assert rep["smoke_test"]["ran"] is False
    assert rep["status"] == "fail"


def test_audit_against_a_missing_engine_reports_one_clear_error(tmp_path, db_path, monkeypatch):
    monkeypatch.delenv("SPEED_DREAMS_BIN", raising=False)
    lab = make_sd_lab(tmp_path, db_path)
    lab.simulator_status = None
    lab.status_probe = type(lab.status_probe)(str(tmp_path / "missing"), datadir=lab.speed_dreams_datadir)
    with TestClient(create_app(db_path, lab_factory=lambda: lab)) as c:
        rep = c.post("/api/experiments/validate", json=body()).json()
    assert rep["status"] == "fail"
    assert any(c["id"] == "simulator" and c["level"] == "error" and "executable missing" in c["message"]
               for c in rep["checks"])
    # the session-option and design checks do not pile on top of the installation failure
    assert not any(c["id"] == "design" and c["level"] == "error" for c in rep["checks"])
