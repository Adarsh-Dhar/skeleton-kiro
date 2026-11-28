"""ExperimentRequest mode and Speed Dreams session options (Requirements 1.4, 1.5, 1.8, 1.9)."""

import pytest
from pydantic import ValidationError

from f1lab.api.schemas import ExperimentRequest

SD = {"mode": "speed_dreams", "car": "c", "track": "t", "ai_driver": "a", "session_type": "practice", "laps": 3}


def test_synthetic_is_default_and_takes_no_options():
    assert ExperimentRequest(name="x").mode == "synthetic"
    with pytest.raises(ValidationError, match="only allowed with mode 'speed_dreams'"):
        ExperimentRequest(name="x", car="c")


def test_speed_dreams_accepts_full_options():
    assert ExperimentRequest(name="x", **SD).laps == 3


@pytest.mark.parametrize("mode", ["imported", "csv", ""])
def test_rejected_mode_names_accepted_values(mode):
    with pytest.raises(ValidationError) as e:
        ExperimentRequest(name="x", mode=mode)
    assert "speed_dreams" in str(e.value) and "synthetic" in str(e.value)


@pytest.mark.parametrize("key", ["car", "track", "ai_driver", "session_type", "laps"])
def test_speed_dreams_requires_each_option(key):
    with pytest.raises(ValidationError, match=key):
        ExperimentRequest(name="x", **{**SD, key: None})


@pytest.mark.parametrize("key", ["car", "track", "ai_driver", "session_type"])
def test_blank_option_is_named(key):
    with pytest.raises(ValidationError, match=key):
        ExperimentRequest(name="x", **{**SD, key: "  "})


@pytest.mark.parametrize("laps", [0, 101, -1])
def test_laps_range(laps):
    with pytest.raises(ValidationError):
        ExperimentRequest(name="x", **{**SD, "laps": laps})
