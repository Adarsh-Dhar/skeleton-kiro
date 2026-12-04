"""Task 13.1: LabService builds, registers and runs Speed Dreams experiments (FakeRunner, no installation).

Requirements 1.7, 1.10, 3.12, 6.5, 6.6, 10.1, 10.6, 10.7, 10.8. The request schema gains the session options in task 13.3,
so the request is built with ``model_construct`` here.
"""
from __future__ import annotations

import asyncio
import time
from pathlib import Path

import pytest
from test_speed_dreams_adapter_contract import AI, CAR, TRACK, make_datadir

from f1lab.adapters.speed_dreams.runner import FakeRunner
from f1lab.adapters.speed_dreams_adapter import SpeedDreamsAdapter
from f1lab.api.schemas import DesignSettings, ExperimentRequest
from f1lab.services.lab import (
    Conflict,
    LabService,
    estimated_minutes,
    max_run_budget,
    measurement_definitions,
    mode_of,
    per_run_seconds,
    validate_run_budget,
)


class SpeedDreamsRequest(ExperimentRequest):
    """Stands in for the request of task 13.3: the base schema plus the session options."""

    mode: str = "speed_dreams"  # type: ignore[assignment]
    car: str | None = None
    track: str | None = None
    ai_driver: str | None = None
    session_type: str | None = None
    laps: int | None = None


def request(**kw) -> SpeedDreamsRequest:
    design = DesignSettings(method="full_factorial", replicates=1, center_points=0, run_budget=kw.pop("run_budget", 10))
    fields = {"car": CAR, "track": TRACK, "ai_driver": AI, "session_type": "practice", "laps": 3, **kw}
    return SpeedDreamsRequest(name="sd", design=design, **fields)


@pytest.fixture
def lab(tmp_path: Path, db_path):
    return LabService(db_path, data_dir=str(tmp_path), speed_dreams_runner=FakeRunner(), speed_dreams_datadir=make_datadir(tmp_path))


def test_creates_speed_dreams_spec_with_mapped_factors(lab):
    d = lab.create(request(experiment_id="sd-one"))
    assert d["mode"] == "speed_dreams"
    assert {f["name"] for f in d["factors"]} == {"tyre_pressure_psi", "suspension"}  # the car has no wings: Unmapped_Factors
    spec = lab._result("sd-one").spec
    assert mode_of(spec) == "speed_dreams" and spec.adapter_name == "f1-sim/sd-one"
    assert {spec.metadata[k] for k in ("car", "track", "ai_driver", "session_type")} == {CAR, TRACK, AI, "practice"} and spec.metadata["laps"] == 3
    assert isinstance(lab.registry.get(spec.adapter_name), SpeedDreamsAdapter)


def test_zero_width_mapped_factor_is_excluded(tmp_path, db_path):
    data = make_datadir(tmp_path)
    setup = data / "cars" / "models" / CAR / f"{CAR}.xml"
    setup.write_text(
        setup.read_text().replace(
            '<attnum name="xpos" val="1.22"/>',
            '<attnum name="xpos" val="1.22"/>\n\t\t<attnum name="wing angle" unit="deg" min="0" max="0" val="0"/>',
            1,
        )
    )
    lab = LabService(db_path, data_dir=str(tmp_path), speed_dreams_runner=FakeRunner(), speed_dreams_datadir=data)
    d = lab.create(request(experiment_id="sd-zero-width"))
    assert {f["name"] for f in d["factors"]} == {"tyre_pressure_psi", "suspension"}  # front_wing is [0, 0]: not adjustable


def test_synthetic_mode_is_rejected(lab):
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        ExperimentRequest(name="syn", mode="synthetic")
    with pytest.raises(ValueError, match="only simulation source"):
        lab.build_spec(ExperimentRequest.model_construct(name="syn", mode="synthetic"), "f1-syn")


def test_measurement_definitions_offer_only_derivable_metrics():
    assert [(m.metric, m.required) for m in measurement_definitions()] == [("lap_time", True), ("top_speed", False)]


def test_run_budget_range_and_estimate():
    assert per_run_seconds(3) == 3 and max_run_budget(3) == 1200 and max_run_budget(30) == 327
    assert estimated_minutes(1, 3) == 1 and estimated_minutes(21, 3) == 2
    assert validate_run_budget(1200, 3) == 1200
    for bad in (0, 1201, -1, 2.5, True, "5"):
        with pytest.raises(ValueError, match="from 1 to 1200"):
            validate_run_budget(bad, 3)


def test_run_budget_outside_range_rejected_before_any_write(lab):
    with pytest.raises(ValueError, match="from 1 to 112"):
        lab.create(request(laps=100, run_budget=200))
    assert lab.repo.list_ids() == []


def test_mode_cannot_be_changed(lab):
    lab.create(request(experiment_id="sd-two"))
    with pytest.raises(Conflict, match="cannot be changed"):
        lab.update_mode("sd-two", "synthetic")
    assert mode_of(lab._result("sd-two").spec) == "speed_dreams"


def test_speed_dreams_experiment_runs_through_background_runner(lab):
    lab.create(request(experiment_id="sd-run"))

    async def main():
        await lab.execute("sd-run")
        end = time.time() + 60
        while time.time() < end:
            c = lab.detail("sd-run")["counts"]
            if c["queued"] + c["running"] == 0:
                break
            await asyncio.sleep(0.05)
        return lab.detail("sd-run")

    d = asyncio.run(main())
    assert d["counts"]["completed"] == len(d["runs"]) > 0 and all("lap_time" in r["outcomes"] for r in d["runs"])
