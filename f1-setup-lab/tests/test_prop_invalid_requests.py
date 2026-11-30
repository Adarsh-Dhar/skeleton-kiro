"""Property 8: invalid experiment requests are rejected naming every invalid field, and nothing is created."""

from __future__ import annotations

import copy

import pytest
from fastapi.testclient import TestClient
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from f1lab.api.app import create_app

MISSING = object()

from conftest import SD_SESSION

VALID = {**SD_SESSION, "name": "valid experiment", "hypothesis": "h",
         "design": {"method": "ofat", "replicates": 1, "run_budget": 40}, "simulator": {"max_retries": 1}}

# dotted field path -> candidate invalid values (MISSING removes the key). Each path is an independent field.
INVALID = {
    "name": [MISSING, 123, "", "   ", "a" * 81, None],
    "hypothesis": [5, "h" * 1001, ["x"]],
    "experiment_id": ["Bad ID", "ab", 7, "-start"],
    "mode": ["bogus", "synthetic", 3],
    "car": [5],
    "track": [5],
    "ai_driver": [5],
    "session_type": [5],
    "laps": [0, 101, "x", 1.5],
    "extra_parameters": [["bogus"], ["front_clift", "front_clift"], "notalist"],
    "design.replicates": [0, 11, "x", 1.5],
    "design.method": ["bogus", 4],
    "design.seed": [-1, "s"],
    "design.run_budget": [0, "x"],
    "simulator.max_retries": [-1, 6, "many"],
}


def _set(body: dict, path: str, value) -> None:
    parts = path.split(".")
    cur = body
    for p in parts[:-1]:
        cur = cur.setdefault(p, {})
    if value is MISSING:
        cur.pop(parts[-1], None)
    else:
        cur[parts[-1]] = value


@st.composite
def invalid_bodies(draw):
    paths = draw(st.lists(st.sampled_from(sorted(INVALID)), min_size=1, max_size=5, unique=True))
    body = copy.deepcopy(VALID)
    for path in paths:
        _set(body, path, draw(st.sampled_from(INVALID[path])))
    return body, paths


@pytest.fixture(scope="module")
def api(tmp_path_factory):
    db = str(tmp_path_factory.mktemp("prop8") / "trialforge.db")
    with TestClient(create_app(db)) as c:
        yield c


@settings(max_examples=100, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture])
@given(case=invalid_bodies())
def test_invalid_experiment_requests_name_every_invalid_field(api, case):
    # Feature: f1-setup-lab-restoration, Property 8: Invalid experiment requests are rejected naming every invalid field
    # **Validates: Requirements 5.9**
    body, paths = case
    before = api.get("/api/experiments").json()

    r = api.post("/api/experiments", json=body)

    assert r.status_code == 422, r.text
    detail = r.json()["detail"]
    fields = {d["field"] for d in detail}
    msgs = " | ".join(d["message"] for d in detail)
    for path in paths:
        # session-option failures are reported by the model validator under "request", naming the option in the message
        assert path in fields or path in msgs, f"{path} not named in {sorted(fields)}: {msgs[:200]}"
    assert api.get("/api/experiments").json() == before
