"""Verification harness scripts: script checks."""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

from db import create_db_engine, migrate

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"


def _run(name, *args, timeout=120):
    return subprocess.run([sys.executable, str(SCRIPTS / name), *args], capture_output=True, text=True, timeout=timeout)


@pytest.fixture
def db(tmp_path):
    path = tmp_path / "trialforge.db"
    e = create_db_engine(path)
    migrate(e)
    return path, e


