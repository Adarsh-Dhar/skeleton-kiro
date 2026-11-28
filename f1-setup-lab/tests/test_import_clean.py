"""Importing the API leaves no OpenF1, historical or CSV module loaded (Requirements 12.1, 12.2)."""

from __future__ import annotations

import subprocess
import sys


def test_importing_api_app_loads_no_removed_modules():
    code = (
        "import sys, f1lab.api.app\n"
        "bad = sorted(m for m in sys.modules if any(t in m for t in ('historical', 'openf1', 'csv_')))\n"
        "print(','.join(bad))\n"
        "sys.exit(1 if bad else 0)\n"
    )
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
    assert done.returncode == 0, done.stdout + done.stderr
