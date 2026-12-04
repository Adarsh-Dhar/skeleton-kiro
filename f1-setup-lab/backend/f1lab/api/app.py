"""FastAPI application factory for F1 SETUP LAB: Setup Engineering."""

from __future__ import annotations

import hashlib
import inspect
import json
import logging
import os
from contextlib import asynccontextmanager
from pathlib import Path

import trialforge
from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse, JSONResponse, PlainTextResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import ValidationError as PydanticValidationError
from trialforge import (
    DesignError,
    ExecutionError,
    InvalidTransitionError,
    OptimizationError,
    TrialforgeError,
)
from trialforge import ValidationError as TFValidationError

from db import create_db_engine, migrate
from db.backup import backup_hook
from db.config import resolve_db_url
from db.guard import install_guard
from f1lab import __version__
from f1lab import errors as app_errors
from f1lab.api.schemas import (
    METHODS,
    AnalysisRequest,
    CalibrationRequest,
    ExperimentAuditRequest,
    ExperimentRequest,
    RepeatabilityRequest,
    OptimiseRequest,
    RecoverRequest,
    ResponseSurfaceRequest,
    RunExtraRequest,
    SetupProfileRequest,
)
from f1lab.provenance import NOTICES, SD_FACTOR_LABELS, SPEED_DREAMS_NOTICE
from f1lab.services import lab as lab_module
from f1lab.services.lab import DESIGN_CONTROLS, LabService

log = logging.getLogger("f1lab.api")

DEFAULT_FRONTEND = Path(__file__).resolve().parents[3] / "frontend"
METHOD_INFO = {
    "fractional_factorial": "Screening: a fraction of all low/high combinations (aliasing reported). Best first step.",
    "full_factorial": "Every low/high/mid combination of the enabled factors. Most information, most runs.",
    "ofat": "One factor at a time from the baseline. Simple but misses interactions.",
    "central_composite": "Response-surface design (curvature) for 2+ factors. Use after screening.",
    "box_behnken": "Response-surface design without corner runs (3 to 5 factors).",
    "random": "Space-filling random setups within the ranges.",
}  # fmt: skip
NotFound = (app_errors.NotFound, lab_module.NotFound)
Conflict = (app_errors.Conflict, lab_module.Conflict)


def _issue(field: str, message: str) -> dict:
    return {"field": field, "message": message}


class _NoCacheStaticFiles(StaticFiles):
    """The app's own HTML/JS/CSS must never be served from a stale browser cache after an update."""

    async def get_response(self, path, scope):
        # An /api path that no route serves (a removed feature) is a 404 for every method; StaticFiles alone would answer 405 to a POST.
        if scope["method"] not in ("GET", "HEAD") and (path == "api" or path.startswith("api/")):
            raise HTTPException(404, "not found")
        resp = await super().get_response(path, scope)
        resp.headers["Cache-Control"] = "no-cache"
        return resp


def create_app(db_path: str | None = None, frontend_dir: str | None = None, lab_factory=None) -> FastAPI:
    """``db_path`` and ``lab_factory`` are for tests; production uses the root database (TRIALFORGE_DB).

    ``lab_factory`` is a zero-argument callable returning a LabService-like object; when given, LabService is never built."""
    url = resolve_db_url(db_path)
    engine = create_db_engine(url)
    migrate(engine, before_apply=backup_hook)
    lab = lab_factory() if lab_factory is not None else LabService(db_path)
    # Data separation (requirement 6.8). Migrations above ran on this engine before any guard exists, because they
    # legitimately touch every table; the guard is installed only now, on the engine LabService's SDK repository exposes (``repo.db_engine``).
    # Limit: writes the SDK makes outside that SQLAlchemy engine (raw sqlite3, another engine, DDL, triggers/cascades)
    # are not seen by the guard; the snapshot property tests cover those.
    lab_engine = getattr(getattr(lab, "repo", None), "db_engine", None)
    if lab_engine is not None and lab_engine is not engine:
        install_guard(lab_engine, "setup")
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.recovered = await lab.startup()
        yield
        await lab.shutdown()

    app = FastAPI(title="F1 SETUP LAB", version=__version__, lifespan=lifespan, docs_url="/api/docs", openapi_url="/api/openapi.json")
    app.state.lab = lab
    app.state.engine = engine

    # ------------------------------------------------------------ errors
    @app.exception_handler(RequestValidationError)
    async def _req(_: Request, exc: RequestValidationError):
        issues = [_issue(".".join(str(p) for p in e["loc"][1:]) or "request", e["msg"].removeprefix("Value error, ")) for e in exc.errors()]
        return JSONResponse({"detail": issues}, status_code=422)

    @app.exception_handler(PydanticValidationError)
    async def _pyd(_: Request, exc: PydanticValidationError):
        issues = [_issue(".".join(str(p) for p in e["loc"]) or "request", e["msg"].removeprefix("Value error, ")) for e in exc.errors()]
        return JSONResponse({"detail": issues}, status_code=422)

    @app.exception_handler(TFValidationError)
    async def _tfv(_: Request, exc: Exception):
        return JSONResponse({"detail": [_issue("experiment", str(exc))]}, status_code=422)

    @app.exception_handler(lab_module.PreflightError)
    async def _preflight(_: Request, exc: Exception):
        return JSONResponse({"detail": exc.issues}, status_code=422)

    @app.exception_handler(DesignError)
    async def _design(_: Request, exc: Exception):
        return JSONResponse({"detail": [_issue("design", str(exc))]}, status_code=422)

    @app.exception_handler(ValueError)
    async def _val(_: Request, exc: ValueError):
        return JSONResponse({"detail": [_issue("request", str(exc))]}, status_code=422)

    for _nf_cls in NotFound:
        @app.exception_handler(_nf_cls)
        async def _nf(_: Request, exc: Exception):
            return JSONResponse({"detail": [_issue("id", f"not found: {exc.args[0] if exc.args else ''}")]}, status_code=404)

    for _cf_cls in (*Conflict, OptimizationError, ExecutionError, InvalidTransitionError):
        @app.exception_handler(_cf_cls)
        async def _conflict(_: Request, exc: Exception):
            return JSONResponse({"detail": [_issue("state", str(exc))]}, status_code=409)

    @app.exception_handler(TrialforgeError)
    async def _tf(_: Request, exc: Exception):
        return JSONResponse({"detail": [_issue("sdk", str(exc))]}, status_code=400)

    @app.exception_handler(Exception)
    async def _unexpected(request: Request, exc: Exception):
        log.error("unhandled error on %s %s", request.method, request.url.path, exc_info=(type(exc), exc, exc.__traceback__))
        return JSONResponse({"detail": [_issue("server", "internal error")]}, status_code=500)

    # ------------------------------------------------------------ meta
    @app.get("/api/health")
    def health():
        return {"status": "ok", "app": "f1-setup-lab", "version": __version__,
                "trialforge": trialforge.__version__, "trialforge_path": str(Path(trialforge.__file__).parent),
                "recovered": getattr(app.state, "recovered", [])}  # fmt: skip

    @app.get("/api/meta")
    def meta():
        sim = lab.simulator_status_view()  # cached; reads nothing from disk except the session-type names
        return {
            "notice": SPEED_DREAMS_NOTICE, "notices": dict(NOTICES),
            "modes": [
                {"id": "speed_dreams", "label": "Engine", "available": sim["installed"],
                 "reason": None if sim["installed"] else sim["reason"]},
            ],
            "session_options": {k: sim[k] for k in ("cars", "tracks", "ai_drivers", "session_types")},
            "simulator_status": sim,
            "version": __version__, "trialforge_version": trialforge.__version__,
            "factor_labels": dict(SD_FACTOR_LABELS),
            "methods": [{"id": m, "description": METHOD_INFO[m], "uses": list(DESIGN_CONTROLS.get({"full_factorial": "factorial"}.get(m, m), ()))} for m in METHODS],
            "optimisers": [{"id": "bayesian", "description": "Gaussian-process surrogate + Expected Improvement, constraint-aware"},
                           {"id": "optuna", "description": "Optuna sampler seeded with your results"},
                           {"id": "random", "description": "Random unseen feasible setups"}, {"id": "grid", "description": "Next unseen grid point"}],
        }  # fmt: skip

    @app.get("/api/meta/simulator-status")
    async def simulator_status():
        """Read-only: the cached Simulator_Status (one check is made when none exists yet). Writes no Speed Dreams file."""
        if lab.cached_simulator_status() is None:
            await lab.check_simulator_status()
        return lab.simulator_status_view()

    @app.post("/api/meta/simulator-status/check")
    async def simulator_status_check():
        """Re-run the check (bounded to 5 seconds by the probe) and return the new status."""
        return lab.simulator_status_view(await lab.check_simulator_status())

    @app.get("/api/meta/car-factors")
    def car_factors(car: str):
        """The car's Mapped_Factors and Discovered_Parameters with real ranges (read-only; no Speed Dreams file is written)."""
        return lab.car_factors(car)

    @app.get("/api/meta/setup-profiles/{car}")
    def setup_profile(car: str):
        """Every adjustable parameter of the car with its simulator range and safe experimental range."""
        return lab.setup_profile_view(car)

    @app.put("/api/meta/setup-profiles/{car}")
    def save_setup_profile(car: str, req: SetupProfileRequest):
        """Store the car's safe experimental ranges (validated against the simulator-declared ranges)."""
        return lab.save_setup_profile(car, {k: v.model_dump() for k, v in req.parameters.items()})

    @app.post("/api/meta/setup-calibration", status_code=202)
    async def setup_calibration(req: CalibrationRequest):
        """Start a background calibration: stock baseline, then each parameter at its proposed low/high."""
        return lab.calibration_start(req.car, req.track, req.ai_driver, req.session_type, req.laps, req.parameters)

    @app.get("/api/meta/setup-calibration/{job_id}")
    def setup_calibration_status(job_id: str):
        return lab.calibration_status(job_id)

    @app.post("/api/meta/setup-calibration/{job_id}/cancel")
    def setup_calibration_cancel(job_id: str):
        return lab.calibration_cancel(job_id)

    @app.get("/api/meta/setup-calibration/{job_id}/proposal")
    def setup_calibration_proposal(job_id: str):
        """Proposed safe ranges for review, derived from a finished calibration job's per-step results."""
        return lab.calibration_proposal(job_id)

    @app.post("/api/meta/repeatability", status_code=202)
    async def repeatability(req: RepeatabilityRequest):
        """Start a background repeatability check: the stock setup run N times."""
        return lab.repeatability_start(req.car, req.track, req.ai_driver, req.session_type, req.laps, req.runs)

    @app.get("/api/meta/repeatability/{job_id}")
    def repeatability_status(job_id: str):
        return lab.calibration_status(job_id)

    @app.post("/api/meta/repeatability/{job_id}/cancel")
    def repeatability_cancel(job_id: str):
        return lab.calibration_cancel(job_id)

    @app.get("/api/meta/run-estimate")
    def run_estimate(laps: int, run_budget: int):
        """Speed Dreams run budget limits and the estimated total run time for the new-experiment form."""
        if not 1 <= laps <= 100:
            raise ValueError("laps must be from 1 to 100")
        if run_budget < 1:
            raise ValueError("run_budget must be at least 1")
        return lab.run_estimate(laps, run_budget)

    # ------------------------------------------------------------ experiments
    @app.get("/api/experiments")
    def list_experiments():
        return lab.list()

    @app.post("/api/experiments/validate")
    async def validate_experiment(req: ExperimentAuditRequest):
        """Pre-creation audit: every issue and warning for an experiment draft. Creates no experiment
        and consumes no run budget; ``smoke_test`` adds one disposable simulator session."""
        return await lab.experiment_audit(req, smoke_test=req.smoke_test)

    @app.post("/api/experiments", status_code=201)
    def create_experiment(req: ExperimentRequest):
        return lab.create(req)

    @app.get("/api/experiments/{exp_id}")
    def get_experiment(exp_id: str):
        return lab.detail(exp_id)

    @app.get("/api/experiments/{exp_id}/runs")
    def get_runs(exp_id: str):
        return lab.runs(exp_id)

    @app.get("/api/experiments/{exp_id}/runs/{run_id}/diagnostics")
    def run_diagnostics(exp_id: str, run_id: str):
        return lab.run_diagnostics(exp_id, run_id)

    @app.post("/api/experiments/{exp_id}/execute", status_code=202)
    async def execute(exp_id: str):  # async: preflight runs a baseline simulation on the running loop
        result = lab.execute(exp_id)
        return await result if inspect.isawaitable(result) else result

    @app.post("/api/experiments/{exp_id}/cancel")
    async def cancel(exp_id: str):
        return await lab.cancel(exp_id)

    @app.delete("/api/experiments/{exp_id}")
    async def delete_experiment(exp_id: str):
        return await lab.delete(exp_id)

    @app.post("/api/experiments/{exp_id}/retry", status_code=202)
    async def retry(exp_id: str):
        result = lab.retry_failed(exp_id)
        return await result if inspect.isawaitable(result) else result

    @app.post("/api/experiments/{exp_id}/recover", status_code=202)
    async def recover(exp_id: str, req: RecoverRequest | None = None):
        """Start the bounded auto-recovery controller: retry transient failures, replace infeasible
        configurations, pause on unexplained simulator faults. ``recovery_budget`` approves extra
        run slots for replacements on top of the experiment's run budget."""
        return lab.recovery_start(exp_id, req.recovery_budget if req else 0)

    @app.get("/api/experiments/{exp_id}/recover/status")
    def recover_status(exp_id: str):
        return lab.recovery_status(exp_id)

    @app.post("/api/experiments/{exp_id}/recover/cancel")
    def recover_cancel(exp_id: str):
        return lab.recovery_cancel(exp_id)

    # ------------------------------------------------------------ analysis / optimisation
    @app.post("/api/experiments/{exp_id}/analysis")
    async def analysis(exp_id: str, req: AnalysisRequest | None = None):
        req = req or AnalysisRequest()
        return await lab.analyse(exp_id, req.alpha, req.bootstrap, req.model)

    @app.get("/api/experiments/{exp_id}/recommendation")
    async def recommendation(exp_id: str):
        return await lab.recommendation(exp_id)

    @app.post("/api/experiments/{exp_id}/optimise/suggest")
    async def suggest(exp_id: str, req: OptimiseRequest | None = None):
        req = req or OptimiseRequest()
        return {"recommendations": await lab.optimise_suggest(exp_id, req.count, req.method)}

    @app.post("/api/experiments/{exp_id}/optimise/apply", status_code=202)
    async def apply(exp_id: str, req: OptimiseRequest | None = None):
        req = req or OptimiseRequest()
        return await lab.optimise_apply(exp_id, req.count, req.method)

    @app.post("/api/experiments/{exp_id}/run-extra", status_code=202)
    async def run_extra(exp_id: str, req: RunExtraRequest | None = None):
        req = req or RunExtraRequest()
        return await lab.run_extra_start(exp_id, req.min_residual_df, req.batch_size, req.seed)

    @app.get("/api/experiments/{exp_id}/run-extra/status")
    async def run_extra_status(exp_id: str):
        return await lab.run_extra_status(exp_id)

    @app.post("/api/experiments/{exp_id}/run-extra/cancel")
    async def run_extra_cancel(exp_id: str):
        return await lab.run_extra_cancel(exp_id)

    @app.post("/api/experiments/{exp_id}/response-surface", status_code=202)
    async def response_surface(exp_id: str, req: ResponseSurfaceRequest | None = None):
        req = req or ResponseSurfaceRequest()
        return await lab.response_surface_start(exp_id, req.batch_size, req.seed, req.center_replicates)

    @app.get("/api/experiments/{exp_id}/response-surface/status")
    async def response_surface_status(exp_id: str):
        return await lab.run_extra_status(exp_id, "quadratic")

    @app.post("/api/experiments/{exp_id}/response-surface/cancel")
    async def response_surface_cancel(exp_id: str):
        return await lab.run_extra_cancel(exp_id)

    @app.get("/api/experiments/{exp_id}/optimise/history")
    def history(exp_id: str):
        return lab.optimisation_history(exp_id)

    # ------------------------------------------------------------ reports & exports
    @app.get("/api/experiments/{exp_id}/report")
    async def report(exp_id: str):
        return await lab.report(exp_id)

    @app.get("/api/experiments/{exp_id}/report.json")
    async def report_json(exp_id: str):
        data = await lab.report(exp_id)
        return Response(json.dumps(data, indent=2), media_type="application/json",
                        headers={"Content-Disposition": f'attachment; filename="{exp_id}-report.json"'})  # fmt: skip

    @app.get("/api/experiments/{exp_id}/report.html", response_class=HTMLResponse)
    async def report_html(exp_id: str):
        return HTMLResponse(await lab.report_html(exp_id))

    @app.get("/api/experiments/{exp_id}/export/{kind}.csv")
    def export(exp_id: str, kind: str):
        text = lab.csv_export(exp_id, kind)
        return PlainTextResponse(text, media_type="text/csv", headers={
            "Content-Disposition": f'attachment; filename="{exp_id}-{kind}.csv"',
            "X-Data-Notice": lab.csv_notice(exp_id).encode("ascii", "replace").decode()})  # fmt: skip

    # ------------------------------------------------------------ frontend
    fe = Path(frontend_dir or os.environ.get("F1LAB_FRONTEND_DIR", DEFAULT_FRONTEND))

    @app.get("/api/frontend-build")
    def frontend_build():
        """Fingerprint of the frontend files (names, sizes, modification times). An open browser tab compares it on every page
        change and reloads when it differs, so a tab opened before an update never keeps running old JavaScript."""
        files = sorted(p for p in fe.glob("*") if p.is_file() and p.suffix in (".html", ".js", ".css")) if fe.is_dir() else []
        raw = "|".join(f"{p.name}:{p.stat().st_size}:{p.stat().st_mtime_ns}" for p in files)
        return {"build": hashlib.sha256(raw.encode()).hexdigest()[:16], "files": len(files)}

    if fe.is_dir():
        app.mount("/", _NoCacheStaticFiles(directory=fe, html=True), name="frontend")
    return app
