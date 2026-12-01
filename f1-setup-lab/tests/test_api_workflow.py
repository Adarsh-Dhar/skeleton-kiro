"""API-level tests of the complete F1 workflow on Speed Dreams, validation, failures and persistence.

Every experiment runs on the Speed Dreams adapter with ``ResponsiveFakeRunner``/``ScriptedRunner``: the SDK is
exercised end to end without a Speed Dreams installation, and run outcomes depend deterministically on the
written car setup.
"""

import asyncio
import csv
import io
import time

import pytest
from conftest import SD_SESSION, make_sd_lab, wait_done
from fastapi.testclient import TestClient
from sd_fake import ScriptedRunner

from f1lab.api.app import create_app

K2 = {"extra_parameters": []}
K3 = {"extra_parameters": ["front_clift"]}  # sc-cavallo-360: 2 mapped + 1 discovered factor


def _sd_client(tmp_path, db_path, runner=None):
    lab = make_sd_lab(tmp_path, db_path, runner=runner)
    return TestClient(create_app(db_path, lab_factory=lambda: lab)), lab


# ----------------------------------------------------------------------------- SDK usage
def test_application_runs_on_the_installed_sdk_not_a_copy(client):
    import trialforge

    import f1lab

    h = client.get("/api/health").json()
    assert (
        h["trialforge"] == trialforge.__version__ and trialforge.__version__.startswith("0.2.") and "site-packages" in h["trialforge_path"]
    )
    lab = client.app.state.lab
    assert type(lab.svc) is trialforge.ExperimentService and isinstance(lab.repo, trialforge.SQLiteExperimentRepository) and type(lab.repo).__mro__[1] is trialforge.SQLiteExperimentRepository  # app-scoped subclass of the unmodified SDK repository
    assert not hasattr(f1lab, "ExperimentService") and "examples" not in __import__("sys").modules


def test_meta_exposes_catalogue_and_speed_dreams_notice(client):
    m = client.get("/api/meta").json()
    from f1lab.provenance import SPEED_DREAMS_NOTICE

    assert "SIMULATED DATA" in m["notice"] and m["notice"] == SPEED_DREAMS_NOTICE
    assert m["notices"]["speed_dreams"] == SPEED_DREAMS_NOTICE
    assert {"tyre_pressure_psi", "suspension"} <= set(m["factor_labels"])
    assert {x["id"] for x in m["methods"]} >= {"fractional_factorial", "central_composite", "ofat"}
    assert set(m["session_options"]) == {"cars", "tracks", "ai_drivers", "session_types"}
    assert client.get("/").status_code == 200 and "F1" in client.get("/").text


# ------------------------------------------------------------------------------- creation
def test_default_experiment_is_a_full_factorial_with_centre_points(make_experiment):
    d = make_experiment()
    g = d["design"]
    assert g["type"] == "full_factorial" and g["method"] == "factorial" and d["runs_total"] == 18
    assert {f["name"] for f in d["factors"]} == {"tyre_pressure_psi", "suspension"}
    assert d["status"] == "designed" and d["counts"]["queued"] == 18
    assert g["control"] == {"tyre_pressure_psi": 38.5, "suspension": 50.0}
    for r in d["runs"]:
        for f in d["factors"]:
            assert f["low"] - 1e-9 <= r["configuration"][f["name"]] <= f["high"] + 1e-9


def test_three_factors_use_a_resolution_iii_fractional_factorial(make_experiment):
    d = make_experiment(design={"method": "fractional_factorial", "replicates": 1, "center_points": 0, "run_budget": 40}, **K3)
    g = d["design"]
    assert g["method"] == "fractional_factorial" and (g["k"], g["p"], g["resolution"]) == (3, 1, 3)
    assert "front_clift" in d["runs"][0]["configuration"]


def test_fractional_factorial_needs_at_least_three_factors(client):
    r = client.post("/api/experiments", json={**SD_SESSION, "name": "two-factor fraction",
                                              "design": {"method": "fractional_factorial", "run_budget": 40}})
    assert r.status_code == 422 and "at least 3" in r.text
    assert client.get("/api/experiments").json() == []


@pytest.mark.parametrize("method,expect", [("full_factorial", 9), ("ofat", 5), ("central_composite", 10), ("random", 12)])
def test_other_design_methods_generate_valid_plans(make_experiment, method, expect):
    d = make_experiment(design={"method": method, "replicates": 1, "center_points": 2, "n_runs": 12, "run_budget": 100})
    assert d["design"]["method"] in ("factorial", method) and d["runs_total"] >= expect - 4 and d["status"] == "designed"
    for r in d["runs"]:
        for f in d["factors"]:
            assert f["low"] - 1e-9 <= r["configuration"][f["name"]] <= f["high"] + 1e-9


def test_box_behnken_needs_three_factors_and_two_factor_ccd_is_allowed(make_experiment, client):
    two = {"design": {"method": "box_behnken", "run_budget": 40}}
    r = client.post("/api/experiments", json={**SD_SESSION, "name": "x", **two})
    assert r.status_code == 422 and "3 to 5 factors" in r.text
    three = client.post("/api/experiments", json={**SD_SESSION, "name": "x", "extra_parameters": ["front_clift"],
                                                 "design": {"method": "box_behnken", "run_budget": 40}})
    assert three.status_code == 201 and three.json()["runs_total"] == 14
    ccd = client.post("/api/experiments", json={**SD_SESSION, "name": "y", "design": {"method": "central_composite", "run_budget": 40}})
    assert ccd.status_code == 201 and ccd.json()["runs_total"] == 10


@pytest.mark.parametrize(
    "body,field_part",
    [
        ({"laps": 0}, "greater than or equal to 1"),
        ({"laps": 101}, "less than or equal to 100"),
        ({"car": ""}, "session option"),
        ({"track": None}, "session option"),
        ({"ai_driver": "  "}, "session option"),
        ({"session_type": ""}, "session option"),
        ({"extra_parameters": ["bogus_factor"]}, "unknown discovered parameter"),
        ({"extra_parameters": ["front_clift", "front_clift"]}, "duplicates"),
        ({"name": "   "}, "blank"),
        ({"design": {"method": "magic"}}, "fractional_factorial"),
        ({"design": {"run_budget": 5000}}, "from 1 to 1200"),
        ({"design": {"replicates": 0}}, "greater than or equal to 1"),
        ({"simulator": {"max_retries": 6}}, "less than or equal to 5"),
        ({"mode": "synthetic"}, "speed_dreams"),
    ],
)
def test_invalid_experiment_definitions_are_rejected_with_clear_messages(client, body, field_part):
    r = client.post("/api/experiments", json={**SD_SESSION, "name": "bad", **body})
    assert r.status_code == 422, r.text
    assert any(field_part in i["message"] for i in r.json()["detail"]) and all({"field", "message"} <= set(i) for i in r.json()["detail"])
    assert client.get("/api/experiments").json() == []  # nothing half-created


# ------------------------------------------------------------------ execution & failures
def test_complete_screening_run_reports_lap_and_top_speed(run_experiment, client):
    d = run_experiment()
    assert d["status"] == "completed" and d["counts"]["completed"] == 18 and d["counts"]["failed"] == 0
    runs = d["runs"]
    assert all({"lap_time", "top_speed"} <= set(r["outcomes"]) and "stability" not in r["outcomes"] for r in runs)
    assert all(r["feasible"] for r in runs)  # Speed Dreams reports no constraint metrics
    assert d["best"]["lap_time"] == pytest.approx(min(r["outcomes"]["lap_time"] for r in runs))


def test_second_execute_is_rejected_and_nothing_is_duplicated(run_experiment, client):
    d = run_experiment()
    assert client.post(f"/api/experiments/{d['id']}/execute").status_code == 409
    assert len(client.get(f"/api/experiments/{d['id']}/runs").json()) == 18


def test_failed_runs_fail_visibly_and_explicit_retry_recovers(tmp_path, db_path):
    runner = ScriptedRunner(fail_all=True)
    with _sd_client(tmp_path, db_path, runner=runner)[0] as c:
        d = c.post("/api/experiments", json={**SD_SESSION, "name": "flaky", "simulator": {"max_retries": 0},
                                             "design": {"method": "ofat", "replicates": 1}}).json()
        c.post(f"/api/experiments/{d['id']}/execute")
        f = wait_done(c, d["id"])
        assert f["status"] == "failed" and f["counts"]["failed"] == f["runs_total"] > 0
        assert all("status 3" in (r["error"] or "") for r in f["runs"])
        assert c.post(f"/api/experiments/{d['id']}/analysis", json={}).status_code == 409  # nothing to analyse yet
        assert c.post(f"/api/experiments/{d['id']}/execute").status_code == 409  # failed runs never retry implicitly
        runner.fail_all = False  # the simulator works again
        assert c.post(f"/api/experiments/{d['id']}/retry").status_code == 202
        ok = wait_done(c, d["id"])
        assert ok["status"] == "completed" and all(r["attempts"] == 2 for r in ok["runs"])
        assert c.post(f"/api/experiments/{d['id']}/retry").status_code == 409


def test_automatic_retries_absorb_transient_faults(tmp_path, db_path):
    runner = ScriptedRunner(fail_first_attempt=True)  # attempt 1 of every run crashes, attempt 2 succeeds
    with _sd_client(tmp_path, db_path, runner=runner)[0] as c:
        d = c.post("/api/experiments", json={**SD_SESSION, "name": "transient", "simulator": {"max_retries": 1},
                                             "design": {"method": "ofat", "replicates": 1}}).json()
        c.post(f"/api/experiments/{d['id']}/execute")
        ok = wait_done(c, d["id"])
        assert ok["status"] == "completed" and {r["attempts"] for r in ok["runs"]} == {2}


def test_cancel_stops_remaining_runs(tmp_path, db_path):
    runner = ScriptedRunner(delay_s=0.25)
    with _sd_client(tmp_path, db_path, runner=runner)[0] as c:
        d = c.post("/api/experiments", json={**SD_SESSION, "name": "cancel me",
                                             "design": {"method": "full_factorial", "replicates": 2, "run_budget": 40}}).json()
        c.post(f"/api/experiments/{d['id']}/execute")
        time.sleep(0.4)
        s = c.post(f"/api/experiments/{d['id']}/cancel").json()
        time.sleep(0.6)
        final = c.get(f"/api/experiments/{d['id']}").json()
        assert final["counts"]["cancelled"] > 0 and final["counts"]["queued"] == 0 and final["counts"]["running"] == 0 and s["id"] == d["id"]


def test_unknown_ids_return_404(client):
    for path in ("/api/experiments/nope", "/api/experiments/nope/runs"):
        assert client.get(path).status_code == 404
    assert client.post("/api/experiments/nope/execute").status_code == 404


# ---------------------------------------------------------- analysis, optimisation, report
def test_analysis_identifies_factors_and_justifies_the_recommendation(run_experiment, client):
    d = run_experiment()
    a = client.post(f"/api/experiments/{d['id']}/analysis", json={"alpha": 0.05}).json()
    assert a["effects"]["significant_factors"]  # the responsive surface has real factor effects
    rec = a["recommendation"]
    assert rec["status"] == "recommended" and a["best_run_id"] == rec["run_id"]
    assert any("open-source racing model" in c for c in rec["caveats"]) and not any("SYNTHETIC" in c for c in rec["caveats"])
    assert a["effects"]["anova"]["kind"] == "factorial" and a["effects"]["r_squared"] is not None
    best = d["best"]
    assert rec["setup"]["tyre_pressure_psi"] == pytest.approx(best["configuration"]["tyre_pressure_psi"], abs=1e-3)
    assert client.post(f"/api/experiments/{d['id']}/analysis", json={"alpha": 0.9}).status_code == 422
    assert client.post(f"/api/experiments/{d['id']}/analysis", json={"bootstrap": True}).status_code == 200


def test_optimiser_proposes_in_range_unseen_setups_and_never_beats_budget(run_experiment, client):
    d = run_experiment()
    s = client.post(f"/api/experiments/{d['id']}/optimise/suggest", json={"count": 3}).json()["recommendations"]
    seen = {tuple(sorted(r["configuration"].items())) for r in d["runs"]}
    assert len(s) == 3 and all(
        r["prediction_kind"] == "model_prediction" and r["expected_improvement"] is not None and r["prediction_std"] > 0 for r in s
    )
    for r in s:
        assert tuple(sorted(r["configuration"].items())) not in seen and r["feasible"] is True
        for f in d["factors"]:
            assert f["low"] <= r["configuration"][f["name"]] <= f["high"]
    assert client.post(f"/api/experiments/{d['id']}/optimise/suggest", json={"count": 3, "method": "magic"}).status_code == 422


def test_optimisation_loop_never_loses_ground(make_experiment, client):
    """The model-based loop adds measured runs; the best feasible lap can only improve or stay."""
    gains = []
    for n in range(1, 4):
        d = make_experiment(experiment_id=f"opt-loop-{n}",
                            design={"method": "full_factorial", "replicates": 2, "run_budget": 40, "seed": n})
        client.post(f"/api/experiments/{d['id']}/execute")
        first = wait_done(client, d["id"])["best"]["lap_time"]
        for it in range(1, 7):
            r = client.post(f"/api/experiments/{d['id']}/optimise/apply", json={"count": 2})
            assert r.status_code == 202 and r.json()["iteration"] == it
            wait_done(client, d["id"])
        final = client.get(f"/api/experiments/{d['id']}").json()
        assert final["runs_total"] == 30 and final["counts"]["completed"] == 30
        assert [r["iteration"] for r in final["runs"][18:]] == [1, 1, 2, 2, 3, 3, 4, 4, 5, 5, 6, 6]
        assert final["best"]["lap_time"] <= first + 1e-9  # the best feasible lap can only improve
        gains.append(first - final["best"]["lap_time"])
        assert len(client.get(f"/api/experiments/{d['id']}/optimise/history").json()) >= 12
    assert sum(gains) / len(gains) >= -0.05, gains


def test_fixed_experiment_id_reproduces_results_exactly_and_duplicates_are_rejected(make_experiment, client, tmp_path):
    a = make_experiment(experiment_id="repro-1", design={"method": "ofat", "replicates": 1})
    client.post(f"/api/experiments/{a['id']}/execute")
    first = wait_done(client, a["id"])
    assert client.post("/api/experiments", json={**SD_SESSION, "name": "dup", "experiment_id": "repro-1"}).status_code == 409
    assert client.post("/api/experiments", json={**SD_SESSION, "name": "bad id", "experiment_id": "Bad ID!"}).status_code == 422
    c2, _ = _sd_client(tmp_path / "second", tmp_path / "second" / "t.db")
    with c2:
        b = c2.post("/api/experiments", json={**SD_SESSION, "name": "t", "experiment_id": "repro-1",
                                              "design": {"method": "ofat", "replicates": 1}}).json()
        c2.post(f"/api/experiments/{b['id']}/execute")
        second = wait_done(c2, b["id"])
    assert [r["outcomes"] for r in first["runs"]] == [r["outcomes"] for r in second["runs"]]


def test_optimiser_respects_budget_and_busy_state(make_experiment, client):
    d = make_experiment(design={"method": "ofat", "replicates": 1, "run_budget": 12})
    client.post(f"/api/experiments/{d['id']}/execute")
    wait_done(client, d["id"])
    left = 12 - client.get(f"/api/experiments/{d['id']}").json()["runs_total"]
    client.post(f"/api/experiments/{d['id']}/optimise/apply", json={"count": 10})
    wait_done(client, d["id"])
    assert client.get(f"/api/experiments/{d['id']}").json()["runs_total"] == 12 and left > 0
    assert client.post(f"/api/experiments/{d['id']}/optimise/apply", json={"count": 1}).status_code == 409


def test_report_and_exports(run_experiment, client):
    d = run_experiment()
    j = client.get(f"/api/experiments/{d['id']}/report").json()
    rep = j["report"]
    assert (
        rep["report_version"] == "2.0"
        and rep["planned_runs"] == 18 == rep["completed_runs"]
        and rep["best_configuration"]
        and rep["anova"]
        and rep["regression"]
    )
    assert rep["reproducibility"]["random_seed"] == 1 and len(rep["reproducibility"]["specification_hash"]) == 64
    html = client.get(f"/api/experiments/{d['id']}/report.html")
    assert (
        html.status_code == 200
        and "F1 SETUP LAB simulation" in html.text
        and "SIMULATION" in html.text
    )
    assert "ANOVA" in html.text and "Recommendation" in html.text and "<script" not in html.text
    assert "attachment" in client.get(f"/api/experiments/{d['id']}/report.json").headers["content-disposition"]
    rows = list(csv.DictReader(io.StringIO(client.get(f"/api/experiments/{d['id']}/export/runs.csv").text)))
    assert len(rows) == 18 and {"tyre_pressure_psi", "suspension", "lap_time", "feasible", "source"} <= set(rows[0])
    m = client.get(f"/api/experiments/{d['id']}/export/measurements.csv").text
    assert m.splitlines()[0].startswith("run_id,measurement_id") and len(m.splitlines()) > 18 * 3
    assert client.get(f"/api/experiments/{d['id']}/export/effects.csv").text.startswith("metric,comparison")
    assert client.get(f"/api/experiments/{d['id']}/export/secrets.csv").status_code == 404


def test_html_report_escapes_user_text(make_experiment, client, run_experiment):
    d = run_experiment(name="<img src=x onerror=alert(1)>", hypothesis="<script>alert(1)</script>")
    html = client.get(f"/api/experiments/{d['id']}/report.html").text
    assert "<script>alert(1)</script>" not in html and "&lt;script&gt;" in html and "<img src=x" not in html


def test_experiment_has_a_single_lap_time_objective(run_experiment):
    d = run_experiment()
    assert not d["multi_objective"] and d["source_label"] == "SIMULATION"


# -------------------------------------------------------------------------------- persistence
def test_experiments_survive_restart_and_reanalysis_is_identical(db_path, tmp_path):
    c1, _ = _sd_client(tmp_path, db_path)
    with c1:
        eid = c1.post("/api/experiments", json={**SD_SESSION, "name": "persist",
                                                "design": {"method": "ofat", "replicates": 1}}).json()["id"]
        c1.post(f"/api/experiments/{eid}/execute")
        before = wait_done(c1, eid)
        a1 = c1.post(f"/api/experiments/{eid}/analysis", json={}).json()
    c2, _ = _sd_client(tmp_path / "again", db_path)
    with c2:
        after = c2.get(f"/api/experiments/{eid}").json()
        assert (
            after["runs"] == before["runs"]
            and after["status"] == "completed"
            and [e["id"] for e in c2.get("/api/experiments").json()] == [eid]
        )
        a2 = c2.post(f"/api/experiments/{eid}/analysis", json={}).json()
        assert a2["effects"] == a1["effects"] and a2["best_run_id"] == a1["best_run_id"]
        # the per-experiment Speed Dreams adapter was re-registered, so more runs can still be executed
        c2.post(f"/api/experiments/{eid}/optimise/apply", json={"count": 1})
        assert wait_done(c2, eid)["runs_total"] == before["runs_total"] + 1


async def test_interrupted_runs_are_recovered_after_a_crash(db_path, tmp_path):
    from conftest import make_sd_lab

    from f1lab.api.schemas import ExperimentRequest

    runner = ScriptedRunner(delay_s=30.0)
    lab = make_sd_lab(tmp_path, db_path, runner=runner)
    d = lab.create(ExperimentRequest(**SD_SESSION, name="crash", design={"method": "ofat", "replicates": 1}))
    lab.execute(d["id"])
    await asyncio.sleep(0.5)
    assert lab.detail(d["id"])["counts"]["running"] > 0
    for t in lab.runner._tasks.values():  # simulate process death mid-run
        t.cancel()
    await asyncio.gather(*lab.runner._tasks.values(), return_exceptions=True)
    lab.repo.engine.dispose()
    runner.delay_s = 0.0  # the restarted app's runs finish immediately
    lab2 = make_sd_lab(tmp_path / "restarted", db_path, runner=runner)
    actions = await lab2.startup()
    stuck = lab.detail(d["id"])["counts"]["running"] + lab.detail(d["id"])["counts"]["queued"]
    assert stuck > 0
    lab2.execute(d["id"])
    await lab2.runner.wait(d["id"])
    final = lab2.detail(d["id"])
    assert final["counts"]["completed"] == final["runs_total"] and len(final["runs"]) == d["runs_total"]
    assert {a["action"] for a in actions} <= {"retry", "fail", "resume"}
    await lab2.shutdown()


def test_two_experiments_are_isolated(make_experiment, client):
    a, b = (
        make_experiment(name="A", design={"method": "ofat", "replicates": 1}),
        make_experiment(name="B", design={"method": "ofat", "replicates": 1, "seed": 9}),
    )
    client.post(f"/api/experiments/{a['id']}/execute")
    wait_done(client, a["id"])
    assert client.get(f"/api/experiments/{b['id']}").json()["counts"]["completed"] == 0
    assert {e["name"] for e in client.get("/api/experiments").json()} == {"A", "B"}
