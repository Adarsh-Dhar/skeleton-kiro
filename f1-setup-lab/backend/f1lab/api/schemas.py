"""Request schemas. Field-level validation happens here; experiment-level validation is done by the SDK."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

from f1lab.adapters.speed_dreams.factor_mapping import DISCOVERED_PARAMETER_SPECS

METHODS = ("fractional_factorial", "full_factorial", "ofat", "central_composite", "box_behnken", "random")

_DISCOVERED_NAMES = {s.name for s in DISCOVERED_PARAMETER_SPECS}

SESSION_OPTIONS = ("car", "track", "ai_driver", "session_type", "laps")


class DesignSettings(BaseModel):
    method: Literal["fractional_factorial", "full_factorial", "ofat", "central_composite", "box_behnken", "random"] = "fractional_factorial"
    replicates: int = Field(2, ge=1, le=10)
    center_points: int = Field(2, ge=0, le=10)
    n_runs: int = Field(16, ge=3, le=200, description="Only used by the random design")
    # Only a sanity bound here: the real range is 1..max_run_budget(laps) in LabService.validate_run_budget
    # (Requirements 10.6, 10.7).
    run_budget: int = Field(40, ge=1, le=100_000)
    seed: int = Field(1, ge=0, le=2**31 - 1)


class SimulatorSettings(BaseModel):
    max_retries: int = Field(1, ge=0, le=5)


class ExperimentRequest(BaseModel):
    # Speed Dreams is the only production simulation source; any other value (including "synthetic") is rejected.
    mode: Literal["speed_dreams"] = "speed_dreams"
    # Speed Dreams session options: required for every experiment.
    car: str | None = Field(None, max_length=200)
    track: str | None = Field(None, max_length=200)
    ai_driver: str | None = Field(None, max_length=200)
    session_type: str | None = Field(None, max_length=200)
    laps: int | None = Field(None, ge=1, le=100)
    # Discovered_Parameters the user opted into as extra factors (Requirement 5.6).
    extra_parameters: list[str] = Field(default_factory=list, max_length=50)
    experiment_id: str | None = Field(
        None,
        pattern=r"^[a-z0-9][a-z0-9-]{2,40}$",
        description="Optional id. A fixed id reproduces the design exactly.",
    )
    name: str = Field(min_length=1, max_length=80)
    hypothesis: str = Field("", max_length=1000)
    design: DesignSettings = Field(default_factory=DesignSettings)
    simulator: SimulatorSettings = Field(default_factory=SimulatorSettings)

    @field_validator("name")
    @classmethod
    def _strip(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("name cannot be blank")
        return v.strip()

    @field_validator("extra_parameters")
    @classmethod
    def _extra_parameters_ok(cls, v: list[str]) -> list[str]:
        unknown = sorted(set(v) - _DISCOVERED_NAMES)
        if unknown:
            raise ValueError(f"unknown discovered parameter(s): {unknown}; allowed: {sorted(_DISCOVERED_NAMES)}")
        if len(set(v)) != len(v):
            raise ValueError("extra_parameters contains duplicates")
        return v

    @model_validator(mode="after")
    def _session_options_ok(self):
        opts = {k: getattr(self, k) for k in SESSION_OPTIONS}
        missing = [k for k, v in opts.items() if v is None]
        missing += [k for k, v in opts.items() if v is not None and isinstance(v, str) and not v.strip()]
        if missing:
            raise ValueError(f"an experiment needs the session option(s): {', '.join(sorted(missing))}")
        return self


class ExperimentAuditRequest(ExperimentRequest):
    """Pre-creation audit of an experiment draft. Read-only: creates nothing and consumes no run budget.

    ``smoke_test`` adds one disposable simulator session (stock setup, temporary run directory) to prove
    the car/track/driver combination can complete a lap before any experiment exists."""

    smoke_test: bool = False


class AnalysisRequest(BaseModel):
    alpha: float = Field(0.05, gt=0, lt=0.5)
    bootstrap: bool = False
    model: Literal["auto", "linear", "pairwise", "quadratic"] = "auto"


class OptimiseRequest(BaseModel):
    count: int = Field(2, ge=1, le=10)
    method: Literal["bayesian", "optuna", "random", "grid"] = "bayesian"


class RunExtraRequest(BaseModel):
    """Run extra: the backend works out how many setups are needed; the user does not pick a sampling algorithm."""

    min_residual_df: int | None = Field(None, ge=5, le=50, description="Default: max(10, number of model parameters)")
    batch_size: int = Field(4, ge=1, le=8)
    seed: int | None = Field(None, ge=0, le=2**31 - 1)


class ResponseSurfaceRequest(BaseModel):
    """Curvature analysis: augment the design until the full quadratic model is estimable."""

    batch_size: int = Field(4, ge=1, le=8)
    seed: int | None = Field(None, ge=0, le=2**31 - 1)
    center_replicates: int = Field(6, ge=0, le=12)


class SetupProfileParameter(BaseModel):
    safe_min: float
    safe_max: float


class SetupProfileRequest(BaseModel):
    """Safe experimental ranges for one car; bounds are in the factors' app units."""

    parameters: dict[str, SetupProfileParameter] = Field(min_length=1)


class CalibrationRequest(BaseModel):
    """Setup calibration: stock baseline plus per-parameter low/high sessions for one car."""

    car: str = Field(min_length=1, max_length=200)
    track: str = Field(min_length=1, max_length=200)
    ai_driver: str = Field(min_length=1, max_length=200)
    session_type: str = Field("practice", max_length=200)
    laps: int = Field(3, ge=1, le=100)
    parameters: list[str] = Field(default_factory=list, max_length=20,
                                  description="Factors to calibrate; empty means the mapped core set")


class RecoverRequest(BaseModel):
    """Auto-recovery: extra run slots explicitly approved for replacements, on top of the
    experiment's run budget. 0 means replacements may only use leftover design slots."""

    recovery_budget: int = Field(0, ge=0, le=100)


class RepeatabilityRequest(BaseModel):
    """Repeatability check: the stock setup run N times to measure simulator variability."""

    car: str = Field(min_length=1, max_length=200)
    track: str = Field(min_length=1, max_length=200)
    ai_driver: str = Field(min_length=1, max_length=200)
    session_type: str = Field("practice", max_length=200)
    laps: int = Field(3, ge=1, le=100)
    runs: int = Field(5, ge=2, le=20)
