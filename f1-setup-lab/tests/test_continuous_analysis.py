"""The F1 analysis of a continuous-factor Speed Dreams experiment: the random design and a central composite.

sc-cavallo-360 maps two factors (tyre pressure, suspension spring); ``front_clift`` is added as a discovered
parameter where a third factor is needed.
"""

random12 = {"design": {"method": "random", "n_runs": 12, "run_budget": 40, "seed": 1}}


def test_random_design_has_anova_and_no_level_comparisons(run_experiment, client):
    d = run_experiment(**random12)
    assert d["design"]["method"] == "random" and d["runs_total"] == 12
    a = client.post(f"/api/experiments/{d['id']}/analysis", json={"alpha": 0.10}).json()
    fx = a["effects"]
    mi = fx["model_info"]
    assert mi["n_observations"] == 12 and mi["unique_values_per_factor"] == {"tyre_pressure_psi": 12, "suspension": 12}
    assert mi["replicated_configurations"] == 0 and mi["pure_error_estimable"] is False and mi["quadratic_terms_included"] is False
    assert len(fx["effects"]) == 2 and len(fx["interactions"]) == 1
    assert a["main_effects"] == []  # no categorical-style rows for continuous factors


def test_random_design_reports_that_replicates_and_centre_points_are_not_used(make_experiment, client):
    d = make_experiment(design={"method": "random", "n_runs": 12, "replicates": 2, "center_points": 2, "run_budget": 40})
    g = d["design"]
    assert d["runs_total"] == 12
    assert g["settings_used"] == ["n_runs"] and set(g["settings_not_used"]) == {"replicates", "center_points"}
    assert g["settings_ignored"] == {"replicates": 2, "center_points": 2}
    assert "no replicated runs and no centre points" in g["settings_summary"]
    uses = {m["id"]: m["uses"] for m in client.get("/api/meta").json()["methods"]}
    assert uses["random"] == ["n_runs"] and uses["central_composite"] == ["center_points"] and uses["fractional_factorial"] == ["replicates", "center_points"]


def test_central_composite_includes_quadratic_terms_and_pure_error(run_experiment, client):
    d = run_experiment(design={"method": "central_composite", "center_points": 4, "run_budget": 40, "seed": 1})
    assert d["runs_total"] == 12
    fx = client.post(f"/api/experiments/{d['id']}/analysis", json={"alpha": 0.10}).json()["effects"]
    mi = fx["model_info"]
    assert mi["quadratic_terms_included"] and mi["pure_error_df"] is not None
    assert len(fx["quadratic"]) == 2 and len(fx["effects"]) == 2 and len(fx["interactions"]) == 1
    assert all(e["low_to_high"] is not None for e in fx["effects"])
    assert not any("no squared terms" in w for w in fx["regression_warnings"])


def test_frontend_explains_continuous_effects_and_disables_unused_design_settings():
    from pathlib import Path
    js = (Path(__file__).resolve().parents[1] / "frontend" / "setup_lab.js").read_text()
    assert "Continuous factors are reported using regression-based low-to-high effects" in js
    assert "Greyed-out settings are not used" in js and "model-summary" in js
