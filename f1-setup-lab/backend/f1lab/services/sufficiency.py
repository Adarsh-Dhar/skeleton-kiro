"""Statistical sufficiency of the pairwise-interaction model (intercept + main effects + two-way interactions).

Pure functions: no I/O. The numbers come from the SDK's fitted-model diagnostics, never from the run count alone.
"""

from __future__ import annotations

from typing import Any

CONDITION_LIMIT = 30.0  # same threshold the analysis engine warns at
MIN_RESIDUAL_DF = 10


def pairwise_requirements(k: int, required_df: int | None = None) -> dict[str, int]:
    """Parameters and observation targets of the pairwise model for ``k`` treatment factors.

    ``required_df`` is the residual degrees of freedom to reach; default is the recommended ``max(10, parameters)``.
    """
    p = 1 + k + k * (k - 1) // 2
    df = required_df if required_df is not None else max(MIN_RESIDUAL_DF, p)
    return {
        "factor_count": k,
        "model_parameters": p,
        "minimum_runs": p + MIN_RESIDUAL_DF,
        "recommended_runs": p + max(MIN_RESIDUAL_DF, p),
        "required_residual_df": df,
        "target_observations": p + df,
    }


def assess(model_info: dict[str, Any] | None, diagnostics: dict[str, Any] | None, k: int, required_df: int | None = None) -> dict[str, Any]:
    """Is the pairwise model estimable with enough residual df? ``missing`` lists every unmet requirement."""
    req = pairwise_requirements(k, required_df)
    out: dict[str, Any] = {**req, "valid_observations": 0, "rank": None, "n_parameters": None, "residual_df": None,
                           "condition_number": None, "interactions_included": False, "missing": [], "sufficient": False,
                           "runs_needed": req["target_observations"]}  # fmt: skip
    if not model_info:
        out["missing"].append("the model could not be fitted with the completed runs")
        return out
    n = int(model_info.get("n_observations", 0))
    rank, npar, rdf = model_info.get("rank"), model_info.get("n_parameters"), model_info.get("residual_df")
    cond = (diagnostics or {}).get("condition_number")
    out.update(valid_observations=n, rank=rank, n_parameters=npar, residual_df=rdf, condition_number=cond,
               interactions_included=bool(model_info.get("interactions_included")))  # fmt: skip
    missing = out["missing"]
    if not out["interactions_included"]:
        missing.append("pairwise interactions are not in the fitted model (too few runs)")
    if rank is not None and npar is not None and rank < npar:
        missing.append(f"the design matrix is rank-deficient (rank {rank} of {npar} parameters): some terms are aliased")
    if rdf is None or rdf < req["required_residual_df"]:
        missing.append(f"residual degrees of freedom {rdf} < required {req['required_residual_df']}")
    if cond is not None and cond > CONDITION_LIMIT:
        missing.append(f"design matrix is ill-conditioned (condition number {cond:.1f} > {CONDITION_LIMIT:g})")
    out["sufficient"] = not missing
    out["runs_needed"] = 0 if out["sufficient"] else max(req["target_observations"] - n, 1)
    return out
