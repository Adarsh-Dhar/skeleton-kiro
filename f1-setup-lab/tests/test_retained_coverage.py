"""Retained-test coverage check (Requirement 17.4).

``fixtures/retained_tests.json`` records, per area, the pre-removal test node
ids that must still be collected after the Removed_Features are deleted. This
test fails and lists every recorded name that is missing or no longer collected.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

APP_ROOT = Path(__file__).resolve().parent.parent
RECORD = Path(__file__).resolve().parent / "fixtures" / "retained_tests.json"
AREAS = (
    "synthetic model",
    "experiment design",
    "run monitor",
    "analysis",
    "optimisation",
    "experiment report",
)


def _recorded() -> dict[str, list[str]]:
    return json.loads(RECORD.read_text(encoding="utf-8"))


def _collected_ids() -> set[str]:
    proc = subprocess.run(
        [sys.executable, "-m", "pytest", "tests", "--collect-only", "-q", "-p", "no:cacheprovider"],
        cwd=APP_ROOT,
        capture_output=True,
        text=True,
        timeout=300,
    )
    return {
        line.strip()
        for line in proc.stdout.splitlines()
        if "::" in line and line.startswith("tests/")
    }


def test_record_covers_every_area_with_at_least_one_name():
    recorded = _recorded()
    assert set(recorded) == set(AREAS)
    empty = [area for area in AREAS if not recorded[area]]
    assert not empty, f"areas with no recorded tests: {empty}"


def test_every_recorded_retained_test_is_still_collected():
    recorded = _recorded()
    collected = _collected_ids()
    missing = [
        f"{area}: {name}"
        for area in AREAS
        for name in recorded[area]
        if name not in collected
    ]
    assert not missing, (
        f"{len(missing)} recorded retained test(s) missing or not collected:\n"
        + "\n".join(missing)
    )
