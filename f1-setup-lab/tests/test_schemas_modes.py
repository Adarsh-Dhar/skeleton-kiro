"""ExperimentRequest mode and Speed Dreams session options.

Speed Dreams is the only production simulation source: ``synthetic`` and every other value is rejected.
"""

import pytest
from pydantic import ValidationError

from f1lab.api.schemas import ExperimentRequest

SD = {"mode": "speed_dreams", "car": "c", "track": "t", "ai_driver": "a", "session_type": "practice", "laps": 3}


def test_speed_dreams_is_the_default_and_requires_options():
    req = ExperimentRequest(name="x", **SD)
    assert req.mode == "speed_dreams"
    with pytest.raises(ValidationError, match="car"):
        ExperimentRequest(name="x")


def test_synthetic_mode_is_rejected():
    with pytest.raises(ValidationError) as e:
        ExperimentRequest(name="x", mode="synthetic", **{k: v for k, v in SD.items() if k != "mode"})
    assert "speed_dreams" in str(e.value)


@pytest.mark.parametrize("mode", ["imported", "csv", "", "synthetic", "Synthetic"])
def test_rejected_mode_names_accepted_value(mode):
    with pytest.raises(ValidationError) as e:
        ExperimentRequest(name="x", mode=mode, **{k: v for k, v in SD.items() if k != "mode"})
    assert "speed_dreams" in str(e.value)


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
