"""Configuration validation for the Speed Dreams adapter (Requirements 5.5, 5.7, 5.8).

``validate_configuration`` checks a configuration against the car's own Setup_File ranges. It reads files
only: it writes nothing and starts no process.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from pathlib import Path

from trialforge import AdapterError

from .factor_mapping import DISCOVERED_PARAMETER_SPECS, MAPPED_FACTOR_SPECS, FactorMapping, to_sim_unit


def validate_configuration(car: str, config: Mapping[str, float], mapping: FactorMapping | Path | str) -> None:
    """Raise one ``AdapterError`` naming every offending factor and its value; return None when valid.

    ``mapping`` is a ``FactorMapping`` or the Speed Dreams data directory. Offenders:
    unknown parameters (no such factor), Unmapped_Factors (known factor the car lacks), non-numeric or
    non-finite values, and values below the minimum or above the maximum. Values equal to the minimum or
    maximum are accepted.
    """
    fm = mapping if isinstance(mapping, FactorMapping) else FactorMapping(mapping)
    specs = {s.name: s for s in (*MAPPED_FACTOR_SPECS, *DISCOVERED_PARAMETER_SPECS)}
    refs = {**fm.discovered_parameters(car), **fm.mapped_factors(car)}
    problems: list[str] = []
    for name, value in config.items():
        spec = specs.get(name)
        if spec is None:
            problems.append(f"unknown parameter '{name}' (value {value!r})")
            continue
        # Fixed vehicle properties are not experimental
        # setup adjustments.
        if not spec.experimental:
            problems.append(
                f"fixed vehicle property '{name}' is not "
                "an adjustable setup parameter and cannot "
                f"be used as an experiment factor "
                f"(value {value!r})"
            )
            continue
        ref = refs.get(name)
        if ref is None:
            problems.append(f"unmapped factor '{name}' (value {value!r})")
            continue
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
            problems.append(f"parameter '{name}' has a non-numeric or non-finite value {value!r}")
            continue
        sim_value = to_sim_unit(float(value), spec.app_unit, ref.unit)
        slack = 0.0 if spec.app_unit == ref.unit else 1e-9 * max(abs(ref.min), abs(ref.max), 1.0)
        if not (ref.min - slack <= sim_value <= ref.max + slack):
            problems.append(
                f"parameter '{name}' value {value} ({sim_value} {ref.unit}) is outside [{ref.min}, {ref.max}] {ref.unit}"
            )
    if problems:
        raise AdapterError(f"car '{car}': invalid configuration: " + "; ".join(problems))
