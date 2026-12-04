"""Design matrices for response-surface (quadratic) models.

``quadratic_columns`` builds the full quadratic model matrix over the treatment
factors of a spec for a list of plain configurations: intercept, linear terms,
pairwise interactions, then squared terms — the same column order and coding
``AnalysisEngine._term_blocks`` produces for ``interactions=True, quadratic=True``
on numeric factors (continuous coded to [-1, +1] via ``Factor.encode``; discrete
factors coded linearly; categorical factors dummy-coded). It is used by the
response-surface augmentation designer, which needs the matrix for candidate
configurations that are not yet runs.
"""

from __future__ import annotations

import itertools
from typing import Any

import numpy as np

from trialforge.models.core import ExperimentSpec


def _main_columns(spec: ExperimentSpec, name: str, vals: list[Any]) -> tuple[np.ndarray, list[str]]:
    """Main-effect columns of one treatment factor, mirroring ``_term_blocks``."""
    f = next(f for f in spec.treatment_factors if f.name == name)
    levels = sorted(set(vals), key=lambda x: (str(type(x)), x))
    if len(levels) < 2:
        return np.zeros((len(vals), 0)), []
    if not f.is_numeric:
        cols = [np.array([1.0 if v == lv else 0.0 for v in vals]) for lv in levels[1:]]
        return np.column_stack(cols), [f"{f.name}[{lv}]" for lv in levels[1:]]
    lo, hi = f.low_high()
    if hi == lo:
        return np.zeros((len(vals), 0)), []
    return np.column_stack([np.array([f.encode(v) for v in vals])]), [f.name]


def quadratic_columns(spec: ExperimentSpec, configs: list[dict[str, Any]]) -> tuple[np.ndarray, list[str]]:
    """Full quadratic model matrix ``X`` and column ``names`` for ``configs``.

    Column order: intercept, linear (per treatment factor, in spec order), pairwise
    interactions (factor pairs in spec order), squared terms (continuous factors in
    spec order, only when at least three distinct coded values occur). Returns
    ``(X, names)`` with ``X.shape[1] == len(names)``; ``X`` may be rank-deficient —
    callers decide how to handle aliasing.
    """
    n = len(configs)
    mains: list[tuple[str, np.ndarray, list[str]]] = []
    for f in spec.treatment_factors:
        blk, names = _main_columns(spec, f.name, [c[f.name] for c in configs])
        if blk.shape[1]:
            mains.append((f.name, blk, names))
    cols = [np.ones(n)]
    names = ["Intercept"]
    for _, blk, nm in mains:
        cols.append(blk)
        names.extend(nm)
    pairwise: list[np.ndarray] = []
    for (a, ba, na), (b, bb, nb) in itertools.combinations(mains, 2):
        pc = [ba[:, i] * bb[:, j] for i in range(ba.shape[1]) for j in range(bb.shape[1])]
        names.extend(f"{na[i]}:{nb[j]}" for i in range(ba.shape[1]) for j in range(bb.shape[1]))
        pairwise.append(np.column_stack(pc))
    for blk in pairwise:
        cols.append(blk)
    squares: list[tuple[np.ndarray, str]] = []
    for f in spec.treatment_factors:
        if f.factor_type != "continuous":
            continue
        main = next((m for m in mains if m[0] == f.name), None)
        if main is None:
            continue
        x = main[1][:, 0]
        if len(set(np.round(x, 9))) >= 3:
            squares.append(((x**2).reshape(-1, 1), f"{f.name}^2"))
            names.append(f"{f.name}^2")
    for blk, _ in squares:
        cols.append(blk)
    return np.column_stack(cols), names
