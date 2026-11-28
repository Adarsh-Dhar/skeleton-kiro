"""Data-source notices: every supported mode has its own notice; an unknown mode is an error, not 'synthetic'."""
from __future__ import annotations

import pytest

import f1lab
from f1lab.provenance import NOTICES, SPEED_DREAMS_NOTICE, SYNTHETIC_NOTICE, notice_for

EXPECTED_SYNTHETIC = (
    "SYNTHETIC DATA: the vehicle model is an invented response surface. This is not real Formula 1 telemetry, "
    "and synthetic experiments use no car or timing data."
)


def test_each_supported_mode_has_its_notice():
    assert notice_for("synthetic") is SYNTHETIC_NOTICE
    assert set(NOTICES) == {"synthetic", "speed_dreams"}


EXPECTED_SPEED_DREAMS = (
    "Data from the Speed Dreams racing simulator (open source, not Formula 1). Not real car or team data. "
    "Valid for the simulator's model only."
)
FORBIDDEN = ("formula 1 car", "ferrari", "mercedes", "red bull", "mclaren", "aston martin", "alpine", "williams",
             "haas", "sauber", "alphatauri", "racing bulls")


def test_speed_dreams_notice_text_is_verbatim():
    assert notice_for("speed_dreams") == EXPECTED_SPEED_DREAMS == SPEED_DREAMS_NOTICE


def test_no_forbidden_phrase_in_either_notice():
    for mode in ("synthetic", "speed_dreams"):
        low = notice_for(mode).lower()
        assert not [w for w in FORBIDDEN if w in low]


def test_imported_is_not_a_mode():
    with pytest.raises(ValueError, match="unknown data mode"):
        notice_for("imported")


def test_unknown_mode_is_rejected():
    for bad in ("live", "", "SYNTHETIC", "historical", "imported", "mixed", None):
        with pytest.raises(ValueError, match="unknown data mode"):
            notice_for(bad)


def test_synthetic_notice_text():
    assert NOTICES["synthetic"] == EXPECTED_SYNTHETIC


def test_disclaimers_are_kept():
    doc = f1lab.__doc__
    assert "OpenF1" not in doc and "historical" not in doc.lower()
    assert "invented" in doc


def test_meta_exposes_the_notice(client):
    assert client.get("/api/meta").json()["notices"] == NOTICES
