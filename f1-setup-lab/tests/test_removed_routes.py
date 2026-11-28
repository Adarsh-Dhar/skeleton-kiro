"""Removed OpenF1, historical and telemetry routes answer 404 for every HTTP method (Requirements 12.3, 12.4, 12.5)."""

from __future__ import annotations

import pytest

METHODS = ("get", "post", "put", "patch", "delete")

REMOVED = [
    "/api/historical/events",
    "/api/historical/import",
    "/api/historical/imports/abc",
    "/api/historical/sessions",
    "/api/historical/sessions/abc",
    "/api/historical/sessions/abc/laps",
    "/api/historical/sessions/abc/setup-link",
    "/api/historical/csv/preview",
    "/api/historical/openf1/cache",
    "/api/historical/compare-sessions",
    "/api/telemetry/preview",
    "/api/demo/telemetry.csv",
    "/api/demo/telemetry_ms.csv",
]
PER_EXPERIMENT = ["/api/experiments/{e}/telemetry", "/api/experiments/{e}/runs/{r}/telemetry"]


@pytest.mark.parametrize("method", METHODS)
@pytest.mark.parametrize("path", REMOVED)
def test_removed_path_is_404(client, method, path):
    assert getattr(client, method)(path).status_code == 404


@pytest.mark.parametrize("method", METHODS)
@pytest.mark.parametrize("template", PER_EXPERIMENT)
def test_removed_experiment_path_is_404_for_existing_and_missing_ids(client, method, template):
    created = client.post("/api/experiments", json={"name": "removed routes"})
    assert created.status_code == 201, created.text
    exp = created.json()
    existing = template.format(e=exp["id"], r=exp["runs"][0]["run_id"])
    missing = template.format(e="no-such-experiment", r="no-such-run")
    for path in (existing, missing):
        assert getattr(client, method)(path).status_code == 404


def test_meta_has_no_removed_keys(client):
    meta = client.get("/api/meta").json()
    assert not {"telemetry_columns", "modules", "provider", "first_year"} & set(meta)
