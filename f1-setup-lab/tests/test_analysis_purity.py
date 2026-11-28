"""Static purity check for the analysis narrative module (services/narrative.py).

The historical analysis module this file used to check was removed with the OpenF1 features; the same three
checks now apply to the retained analysis-wording module."""
from __future__ import annotations

import ast
import sys
from pathlib import Path

import f1lab
from f1lab.provenance import SYNTHETIC_NOTICE, notice_for
from f1lab.services import narrative

SOURCE = Path(narrative.__file__)
ALLOWED_THIRD_PARTY = {"trialforge"}
ALLOWED_F1LAB = {"f1lab", "f1lab.adapters.vehicle_model", "f1lab.provenance"}
FORBIDDEN_PARTS = {"repository", "fastapi", "starlette", "sqlalchemy", "api"}


def _imported_modules() -> list[str]:
    tree = ast.parse(SOURCE.read_text(encoding="utf-8"))
    found: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                found.append("." * node.level + (node.module or ""))
            else:
                found.append(node.module or "")
    return found


def test_analysis_imports_only_allowed_modules():
    stdlib = set(sys.stdlib_module_names)
    bad = []
    for mod in _imported_modules():
        if mod.startswith("."):
            bad.append(mod)
            continue
        top = mod.split(".")[0]
        if mod in ALLOWED_F1LAB or top in ALLOWED_THIRD_PARTY or top in stdlib:
            continue
        bad.append(mod)
    assert not bad, f"narrative.py imports disallowed modules: {bad}"


def test_analysis_does_not_import_forbidden_layers():
    bad = [m for m in _imported_modules() if FORBIDDEN_PARTS & set(m.lower().split("."))]
    assert not bad, f"narrative.py imports forbidden modules: {bad}"


def test_local_notice_matches_package_notice():
    assert notice_for("synthetic") is SYNTHETIC_NOTICE
    assert not hasattr(narrative, "HISTORICAL_NOTICE")
