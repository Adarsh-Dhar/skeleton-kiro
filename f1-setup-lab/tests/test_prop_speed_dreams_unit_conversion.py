"""Property 1: Factor-mapping unit round trip.

**Validates: Requirements 5.3**
"""

from __future__ import annotations

import math

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from trialforge import AdapterError

from f1lab.adapters.speed_dreams.factor_mapping import (
    _UNIT_GROUPS,
    DISCOVERED_PARAMETER_SPECS,
    MAPPED_FACTOR_SPECS,
    from_sim_unit,
    to_sim_unit,
)

# Every (app unit, sim unit) pair the converter supports, including identity pairs.
_PAIRS = [(a, b) for group in _UNIT_GROUPS for a in group for b in group]
_ALL_UNITS = sorted({u for group in _UNIT_GROUPS for u in group} | {"none"})

# Ranges of real Speed Dreams parameters are modest; values span negative, zero and large magnitudes.
_VALUES = st.one_of(
    st.just(0.0),
    st.floats(
        min_value=-1e6,
        max_value=1e6,
        allow_nan=False,
        allow_infinity=False,
        allow_subnormal=False,  # subnormals lose precision when scaled; not real parameter values
    ),
)


def _close(original: float, back: float) -> bool:
    if original == 0.0:
        return abs(back) <= 1e-12
    return math.isclose(back, original, rel_tol=1e-9)


@settings(max_examples=200, deadline=None)
@given(pair=st.sampled_from(_PAIRS), value=_VALUES)
def test_unit_conversion_round_trip(pair: tuple[str, str], value: float) -> None:
    app_unit, sim_unit = pair
    assert _close(value, from_sim_unit(to_sim_unit(value, app_unit, sim_unit), app_unit, sim_unit))


@settings(max_examples=200, deadline=None)
@given(
    spec=st.sampled_from([*MAPPED_FACTOR_SPECS, *DISCOVERED_PARAMETER_SPECS]),
    sim_unit=st.sampled_from(_ALL_UNITS),
    value=_VALUES,
)
def test_round_trip_for_factor_app_units(spec, sim_unit: str, value: float) -> None:
    """Round trip from each factor's own app unit to any sim unit (identity when none is compatible)."""
    try:
        sim = to_sim_unit(value, spec.app_unit, sim_unit)
    except AdapterError:
        return  # incompatible units are rejected, not silently converted
    assert _close(value, from_sim_unit(sim, spec.app_unit, sim_unit))


def test_incompatible_units_are_rejected() -> None:
    with pytest.raises(AdapterError):
        to_sim_unit(1.0, "PSI", "mm")


def test_known_conversion() -> None:
    assert to_sim_unit(55.0, "PSI", "Pa") == pytest.approx(379212.0, rel=1e-5)
