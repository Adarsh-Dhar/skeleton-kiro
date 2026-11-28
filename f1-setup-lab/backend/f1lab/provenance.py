"""Provenance labels and data-source notices for the two simulation sources (synthetic model, Speed Dreams)."""
from __future__ import annotations

SYNTHETIC_NOTICE = (
    "SYNTHETIC DATA: the vehicle model is an invented response surface. This is not real Formula 1 telemetry, "
    "and synthetic experiments use no car or timing data."
)
SPEED_DREAMS_NOTICE = (
    "Data from the Speed Dreams racing simulator (open source, not Formula 1). Not real car or team data. "
    "Valid for the simulator's model only."
)
LABEL_SYNTHETIC = "SYNTHETIC"
LABEL_SPEED_DREAMS = "SPEED DREAMS SIMULATION"
MODES = ("synthetic", "speed_dreams")
NOTICES = {"synthetic": SYNTHETIC_NOTICE, "speed_dreams": SPEED_DREAMS_NOTICE}
LABELS = {"synthetic": LABEL_SYNTHETIC, "speed_dreams": LABEL_SPEED_DREAMS}


def notice_for(mode: str) -> str:
    """The data-source notice for a supported mode. An unknown mode is an error, never a default notice."""
    try:
        return NOTICES[mode]
    except (KeyError, TypeError):
        raise ValueError(f"unknown data mode {mode!r}; supported: {', '.join(MODES)}") from None


def label_for(mode: str) -> str:
    """The Provenance_Label for a supported mode. An unknown mode is an error, never a default label."""
    notice_for(mode)  # raises ValueError for an unknown mode
    return LABELS[mode]


def guard_synthetic(mode: str, synthetic: bool) -> bool:
    """Synthetic-mode data must stay synthetic: refuse ``synthetic=False`` for it, otherwise return ``synthetic``."""
    notice_for(mode)  # an unknown mode is an error
    if mode == "synthetic" and not synthetic:
        raise ValueError("synthetic data must remain synthetic; synthetic cannot be set to false")
    return synthetic
