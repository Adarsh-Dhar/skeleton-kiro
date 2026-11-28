"""Request schemas. Field-level validation happens here; experiment-level validation is done by the SDK."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

from f1lab.adapters.speed_dreams.factor_mapping import DISCOVERED_PARAMETER_SPECS
from f1lab.adapters.vehicle_model import FACTORS

METHODS = ("fractional_factorial", "full_factorial", "ofat", "central_composite", "box_behnken", "random")

_DISCOVERED_NAMES = {s.name for s in DISCOVERED_PARAMETER_SPECS}


SYNTHETIC_RUN_BUDGET = (4, 200)
SESSION_OPTIONS = ("car", "track", "ai_driver", "session_type", "laps")


class FactorSetting(BaseModel):
    enabled: bool = True
    low: float
    high: float


def default_factors() -> dict[str, FactorSetting]:
    spans = {"front_wing": (10, 40), "rear_wing": (10, 40), "suspension": (3, 9), "tyre_pressure_psi": (20, 24)}
    return {k: FactorSetting(low=spans[k][0], high=spans[k][1]) for k in FACTORS}


class DesignSettings(BaseModel):
    method: Literal["fractional_factorial", "full_factorial", "ofat", "central_composite", "box_behnken", "random"] = "fractional_factorial"
    replicates: int = Field(2, ge=1, le=10)
    center_points: int = Field(2, ge=0, le=10)
    n_runs: int = Field(16, ge=3, le=200, description="Only used by the random design")
    # Only a sanity bound here: the mode decides the real range (synthetic 4..200 in ExperimentRequest; speed_dreams 1..max_run_budget(laps)
    # in LabService.validate_run_budget, Requirements 10.6, 10.7).
    run_budget: int = Field(40, ge=1, le=100_000)
    seed: int = Field(1, ge=0, le=2**31 - 1)


class SimulatorSettings(BaseModel):
    latency_seconds: float = Field(0.4, ge=0, le=5, description="Simulated time per run so progress is visible")
    fault_rate: float = Field(0.0, ge=0, le=1, description="Demo: fraction of runs whose first attempt fails")
    max_retries: int = Field(1, ge=0, le=5)
    stint_laps: int = Field(5, ge=3, le=20)


class ExperimentRequest(BaseModel):
    # Any other value (including "imported") is rejected; pydantic's message names both accepted values.
    mode: Literal["speed_dreams", "synthetic"] = "synthetic"
    # Speed Dreams session options: required for "speed_dreams", forbidden for "synthetic".
    car: str | None = Field(None, max_length=200)
    track: str | None = Field(None, max_length=200)
    ai_driver: str | None = Field(None, max_length=200)
    session_type: str | None = Field(None, max_length=200)
    laps: int | None = Field(None, ge=1, le=100)
    # Speed Dreams only: Discovered_Parameters the user opted into as extra factors (Requirement 5.6).
    extra_parameters: list[str] = Field(default_factory=list, max_length=50)
    experiment_id: str | None = Field(
        None,
        pattern=r"^[a-z0-9][a-z0-9-]{2,40}$",
        description="Optional id. Simulated data are seeded from the run ids, so a fixed id reproduces results exactly.",
    )
    name: str = Field(min_length=1, max_length=80)
    hypothesis: str = Field("", max_length=1000)
    factors: dict[str, FactorSetting] = Field(default_factory=default_factors)
    min_stability: float = Field(85.0, ge=0, le=100)
    also_minimise_tyre_wear: bool = False
    design: DesignSettings = Field(default_factory=DesignSettings)
    simulator: SimulatorSettings = Field(default_factory=SimulatorSettings)

    @field_validator("name")
    @classmethod
    def _strip(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("name cannot be blank")
        return v.strip()

    @model_validator(mode="after")
    def _session_options_ok(self):
        opts = {k: getattr(self, k) for k in SESSION_OPTIONS}
        if self.mode == "speed_dreams":
            blank = [k for k, v in opts.items() if v is not None and isinstance(v, str) and not v.strip()]
            missing = [k for k, v in opts.items() if v is None] + blank
            if missing:
                raise ValueError(f"a speed_dreams experiment needs the session option(s): {', '.join(sorted(missing))}")
        else:
            given = [k for k, v in opts.items() if v is not None]
            if given:
                raise ValueError(f"session option(s) {', '.join(given)} are only allowed with mode 'speed_dreams'")
            if self.extra_parameters:
                raise ValueError("extra_parameters are only allowed with mode 'speed_dreams'")
        if self.mode == "speed_dreams":
            unknown = sorted(set(self.extra_parameters) - _DISCOVERED_NAMES)
            if unknown:
                raise ValueError(f"unknown discovered parameter(s): {unknown}; allowed: {sorted(_DISCOVERED_NAMES)}")
            if len(set(self.extra_parameters)) != len(self.extra_parameters):
                raise ValueError("extra_parameters contains duplicates")
        return self

    @model_validator(mode="after")
    def _synthetic_run_budget_ok(self):
        if self.mode == "synthetic" and not SYNTHETIC_RUN_BUDGET[0] <= self.design.run_budget <= SYNTHETIC_RUN_BUDGET[1]:
            lo, hi = SYNTHETIC_RUN_BUDGET
            raise ValueError(f"design.run_budget must be from {lo} to {hi} for a synthetic experiment (greater than or equal to {lo} and less than or equal to {hi})")
        return self

    @model_validator(mode="after")
    def _factors_ok(self):
        unknown = set(self.factors) - set(FACTORS)
        if unknown:
            raise ValueError(f"unknown factor(s): {sorted(unknown)}; allowed: {sorted(FACTORS)}")
        for name, s in self.factors.items():
            lim = FACTORS[name]
            if not s.enabled:
                continue
            if s.low >= s.high:
                raise ValueError(f"{name}: low must be smaller than high")
            if s.low < lim["low"] or s.high > lim["high"]:
                raise ValueError(f"{name}: range must lie within the simulator limits [{lim['low']}, {lim['high']}]")
        if sum(1 for s in self.factors.values() if s.enabled) < 2:
            raise ValueError("enable at least two factors")
        return self


class AnalysisRequest(BaseModel):
    alpha: float = Field(0.05, gt=0, lt=0.5)
    bootstrap: bool = False


class OptimiseRequest(BaseModel):
    count: int = Field(2, ge=1, le=10)
    method: Literal["bayesian", "optuna", "random", "grid"] = "bayesian"
