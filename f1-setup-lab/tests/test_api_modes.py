"""Task 13.5: API tests and property tests for the Simulation_Source modes.

Property 15: an unknown Simulation_Source is always rejected before any write.
Property 16: ``mode`` is immutable after creation.

**Validates: Requirements 1.2, 1.3, 1.7, 1.8, 1.9, 1.10**
"""
from __future__ import annotations

import os
import sqlite3

import pytest
from fastapi.testclient import TestClient
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from test_speed_dreams_adapter_contract import AI, CAR, TRACK, make_datadir

from f1lab.adapters.speed_dreams.runner import FakeRunner
from f1lab.api.app import create_app
from f1lab.services.lab import Conflict, LabService, mode_of

SD = {"mode": "speed_dreams", "car": CAR, "track": TRACK, "ai_driver": AI, "session_type": "practice", "laps": 3,
      "name": "sd", "design": {"method": "full_factorial", "replicates": 1, "center_points": 0, "run_budget": 10}}  # fmt: skip


def _exe(path):
    path.write_text('#!/bin/sh\necho "Speed Dreams v2.4.2"\n')
    os.chmod(path, 0o755)
    return str(path)


def _row_counts(db_path) -> dict[str, int]:
    con = sqlite3.connect(db_path)
    try:
        tables = [r[0] for r in con.execute("select name from sqlite_master where type='table' and name not like 'sqlite_%'")]
        return {t: con.execute(f'select count(*) from "{t}"').fetchone()[0] for t in tables}
    finally:
        con.close()


@pytest.fixture
def available(tmp_path, db_path, monkeypatch):
    monkeypatch.delenv("SPEED_DREAMS_BIN", raising=False)
    lab = LabService(db_path, data_dir=str(tmp_path), speed_dreams_runner=FakeRunner(), speed_dreams_datadir=make_datadir(tmp_path),
                     speed_dreams_executable=_exe(tmp_path / "sd"))  # fmt: skip
    with TestClient(create_app(db_path, lab_factory=lambda: lab)) as c:
        c.lab = lab
        yield c


@pytest.fixture
def unavailable(tmp_path, db_path, monkeypatch):
    monkeypatch.delenv("SPEED_DREAMS_BIN", raising=False)
    lab = LabService(db_path, data_dir=str(tmp_path), speed_dreams_executable=str(tmp_path / "missing"))
    with TestClient(create_app(db_path, lab_factory=lambda: lab)) as c:
        c.lab = lab
        yield c


# ------------------------------------------------------------------ examples


def test_create_with_each_valid_mode_stores_mode_and_adapter(available):
    sd = available.post("/api/experiments", json={**SD, "experiment_id": "sd-1"})
    assert sd.status_code == 201, sd.text
    syn = available.post("/api/experiments", json={"name": "syn", "mode": "synthetic", "experiment_id": "syn-1"})
    assert syn.status_code == 201, syn.text
    assert sd.json()["mode"] == "speed_dreams" and syn.json()["mode"] == "synthetic"
    for exp_id, mode in (("sd-1", "speed_dreams"), ("syn-1", "synthetic")):
        spec = available.lab._result(exp_id).spec
        assert mode_of(spec) == mode
        assert spec.adapter_name == f"f1-sim/{exp_id}"
        assert available.get(f"/api/experiments/{exp_id}").json()["mode"] == mode


def test_provenance_label_follows_the_experiment_mode(available):
    import csv
    import io

    from f1lab.provenance import NOTICES

    for exp_id, body, label, mode in (("sd-lab", SD, "SPEED DREAMS SIMULATION", "speed_dreams"),
                                      ("syn-lab", {"name": "s", "mode": "synthetic"}, "SYNTHETIC", "synthetic")):
        assert available.post("/api/experiments", json={**body, "experiment_id": exp_id}).status_code == 201
        d = available.get(f"/api/experiments/{exp_id}").json()
        assert d["source_label"] == label and d["notice"] == NOTICES[mode] and d["source_counts"] == {mode: 0}
        assert {r["source_label"] for r in d["runs"]} == {label}
        assert {r["source_label"] for r in available.get(f"/api/experiments/{exp_id}/runs").json()} <= {label}
        rows = list(csv.DictReader(io.StringIO(available.get(f"/api/experiments/{exp_id}/export/runs.csv").text)))
        assert {r["source"] for r in rows} == {label}


def test_speed_dreams_spec_metadata_stores_mode(available):
    assert available.post("/api/experiments", json={**SD, "experiment_id": "sd-md"}).status_code == 201
    assert available.lab._result("sd-md").spec.metadata["mode"] == "speed_dreams"


def test_synthetic_spec_metadata_stores_mode(available):
    assert available.post("/api/experiments", json={"name": "s", "mode": "synthetic", "experiment_id": "syn-md"}).status_code == 201
    assert available.lab._result("syn-md").spec.metadata["mode"] == "synthetic"


@pytest.mark.parametrize("budget", [1, 3, 201, 1000])
def test_synthetic_run_budget_outside_4_to_200_is_rejected_with_422(available, budget):
    r = available.post("/api/experiments", json={"name": "s", "design": {"run_budget": budget}})
    assert r.status_code == 422 and "from 4 to 200" in r.text
    assert available.get("/api/experiments").json() == []


def test_speed_dreams_run_budget_of_one_passes_the_range_check(available):
    design = {**SD["design"], "run_budget": 1}  # the design itself needs more runs; that is a design error, not a range error
    r = available.post("/api/experiments", json={**SD, "experiment_id": "sd-b1", "design": design})
    assert r.status_code == 422 and "exceeds budget 1" in r.text and "from 4 to 200" not in r.text


@pytest.mark.parametrize("budget", [3, 250])
def test_speed_dreams_run_budget_below_4_and_above_200_is_accepted(available, budget):
    design = {**SD["design"], "method": "random", "n_runs": 3, "run_budget": budget}
    r = available.post("/api/experiments", json={**SD, "experiment_id": f"sd-b{budget}", "design": design})
    assert r.status_code == 201, r.text
    assert r.json()["run_budget"] == budget


def test_speed_dreams_run_budget_above_max_names_range(available):
    body = {**SD, "experiment_id": "sd-over", "design": {**SD["design"], "run_budget": 5000}}
    r = available.post("/api/experiments", json=body)
    assert r.status_code == 422 and "from 1 to 1200" in r.text


def test_omitted_mode_creates_a_synthetic_experiment(available):
    r = available.post("/api/experiments", json={"name": "plain"})
    assert r.status_code == 201 and r.json()["mode"] == "synthetic"


def test_default_preselection_follows_status(available, unavailable):
    modes = {m["id"]: m for m in available.get("/api/meta").json()["modes"]}
    assert modes["speed_dreams"]["available"] is True and modes["speed_dreams"]["reason"] is None  # form preselects speed_dreams
    modes = {m["id"]: m for m in unavailable.get("/api/meta").json()["modes"]}
    reason = modes["speed_dreams"]["reason"]
    assert modes["speed_dreams"]["available"] is False and 1 <= len(reason) <= 200  # form disables it, shows reason, preselects synthetic
    assert modes["synthetic"]["available"] is True


def test_speed_dreams_rejected_while_unavailable_creates_nothing(unavailable, db_path):
    before = _row_counts(db_path)
    r = unavailable.post("/api/experiments", json=SD)
    assert r.status_code == 422 and "executable missing" in r.text
    assert _row_counts(db_path) == before and unavailable.get("/api/experiments").json() == []


@pytest.mark.parametrize("bad", ["imported", "csv", "", "Speed_Dreams", "speed dreams", "synthetic "])
def test_unknown_mode_names_both_accepted_values(available, db_path, bad):
    before = _row_counts(db_path)
    r = available.post("/api/experiments", json={**SD, "mode": bad})
    assert r.status_code == 422 and "speed_dreams" in r.text and "synthetic" in r.text
    assert _row_counts(db_path) == before


def test_mode_change_is_refused_with_conflict(available):
    assert available.post("/api/experiments", json={**SD, "experiment_id": "sd-fixed"}).status_code == 201
    with pytest.raises(Conflict, match="cannot be changed"):
        available.lab.update_mode("sd-fixed", "synthetic")
    # no HTTP route changes an experiment's mode either
    for method in ("put", "patch"):
        r = getattr(available, method)("/api/experiments/sd-fixed", json={"mode": "synthetic"})
        assert r.status_code in (404, 405)
    assert available.get("/api/experiments/sd-fixed").json()["mode"] == "speed_dreams"


# ------------------------------------------------------------------ properties


@settings(max_examples=40, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture])
@given(bad=st.text(max_size=30).filter(lambda s: s not in ("speed_dreams", "synthetic")),
       with_session_options=st.booleans())  # fmt: skip
def test_property_15_unknown_source_rejected_before_any_write(available, db_path, bad, with_session_options):
    """**Validates: Requirements 1.8**"""
    body = {**SD, "mode": bad} if with_session_options else {"name": "x", "mode": bad}
    before = _row_counts(db_path)
    r = available.post("/api/experiments", json=body)
    assert r.status_code == 422
    assert "speed_dreams" in r.text and "synthetic" in r.text
    assert _row_counts(db_path) == before
    assert available.get("/api/experiments").json() == []
    assert not any(n.startswith("f1-sim/") for n in getattr(available.lab.registry, "_adapters", {}))


@settings(max_examples=30, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture])
@given(created=st.sampled_from(["speed_dreams", "synthetic"]), attempt=st.text(max_size=20))
def test_property_16_mode_is_immutable_after_creation(available, db_path, created, attempt):
    """**Validates: Requirements 1.10**"""
    exp_id = "imm-sd" if created == "speed_dreams" else "imm-syn"
    if available.get(f"/api/experiments/{exp_id}").status_code == 404:
        body = {**SD, "experiment_id": exp_id} if created == "speed_dreams" else {"name": "s", "mode": "synthetic", "experiment_id": exp_id}
        assert available.post("/api/experiments", json=body).status_code == 201
    before = _row_counts(db_path)
    with pytest.raises(Conflict):
        available.lab.update_mode(exp_id, attempt)
    assert mode_of(available.lab._result(exp_id).spec) == created
    assert available.get(f"/api/experiments/{exp_id}").json()["mode"] == created
    assert _row_counts(db_path) == before
