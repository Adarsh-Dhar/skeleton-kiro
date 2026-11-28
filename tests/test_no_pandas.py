"""The root db package must not need pandas or numpy (spec f1-speed-dreams-simulation, task 6.4)."""

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

_SCRIPT = """
import sys
sys.modules["pandas"] = None
import db, db.scoped, db.migrations.game_data
"""


def test_db_imports_with_pandas_blocked():
    result = subprocess.run([sys.executable, "-c", _SCRIPT], cwd=ROOT, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr


def test_frames_module_is_gone_and_db_has_no_pandas_imports():
    assert not (ROOT / "db" / "frames.py").exists()
    for path in (ROOT / "db").rglob("*.py"):
        text = path.read_text()
        assert "import pandas" not in text and "import numpy" not in text, path
        assert "from pandas" not in text and "from numpy" not in text, path
