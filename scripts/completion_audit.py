#!/usr/bin/env python3
"""Completion audit: case-insensitive search of every text file for removed-feature terms.

Exit status is non-zero on any finding outside the allowlist. Run standalone or via scripts/check-release.sh.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

AUDIT_TERMS = (
    "openf1", "open f1", "f1_hist", "HistoricalRepository", "hist_picker", "hist_analysis", "hist_race",
    "/api/historical", "integrations/historical", "telemetry import", "telemetry report", "csv_importer",
    "csv_normalizer", "demo_telemetry", "FastF1", "headshot", "Setup_Link",
)

# Paths never searched (build output, VCS, caches, virtualenvs, binary-ish data).
EXCLUDED_DIRS = {".git", ".venv", "venv", "__pycache__", "node_modules", ".run", "build", "dist", ".mypy_cache", ".pytest_cache", ".hypothesis", "egg-info"}
EXCLUDED_SUFFIXES = {".pyc", ".pyo", ".db", ".sqlite", ".sqlite3", ".whl", ".png", ".jpg", ".jpeg", ".gif", ".ico", ".woff", ".woff2", ".ttf", ".zip", ".gz"}

# The Audit_Allowlist: files/directories where audit terms are permitted.
ALLOWLIST_PREFIXES = (
    ".kiro/specs/f1-speed-dreams-simulation/",
    ".kiro/specs/f1-setup-lab-restoration/",  # superseded spec kept for history (Requirement 17.11)
    "wattwise-lab/",
    "f1-setup-lab/backend/f1lab/adapters/speed_dreams/",
    "f1-setup-lab/tests/opt_in/",
    "scripts/completion_audit.py",
    "tests/test_completion_audit.py",
    # Tests and fixtures whose job is to prove the removed features are gone or to reproduce old schemas.
    "f1-setup-lab/tests/test_removed_routes.py",
    "f1-setup-lab/tests/test_frontend_setup_lab.py",
    "f1-setup-lab/tests/test_backend_restoration.py",
    "f1-setup-lab/tests/fixtures/",
    "db/tests/fixtures/",
    "db/tests/test_migration",
    "tests/test_migration",
    "tests/test_models_migration9.py",
    "tests/test_docs_restoration.py",
    "tests/test_write_guard.py",
    "tests/test_migrate_to_root_db.py",
    # Tests whose job is to assert the removed features stay removed (they name the terms to forbid).
    "f1-setup-lab/tests/test_analysis_purity.py",
    "f1-setup-lab/tests/test_notices.py",
    "f1-setup-lab/tests/test_import_clean.py",
    "scripts/check-release.sh",  # contains the "no FastF1" release assertion
    "README.md", "f1-setup-lab/README.md",  # required to name the removed cache dir and the no-FastF1 position
)
ALLOWLIST_FILES = {
    "db/migrations/versions.py",   # names the dropped historical tables in migration 16
    "db/migrations/game_data.py",
    "skeleton/packages/trialforge-core/src/trialforge/errors/__init__.py",  # "historical modules" mention kept byte-identical
}

TEXT_LIMIT = 2_000_000  # skip files larger than this


def _allowed(rel: str) -> bool:
    rel = rel.replace(os.sep, "/")
    return rel in ALLOWLIST_FILES or rel.startswith(ALLOWLIST_PREFIXES)


def iter_files(root: Path):
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in EXCLUDED_DIRS and not d.endswith(".egg-info")]
        for name in filenames:
            p = Path(dirpath) / name
            rel = p.relative_to(root).as_posix()
            if p.suffix.lower() in EXCLUDED_SUFFIXES or _allowed(rel):
                continue
            try:
                if p.stat().st_size > TEXT_LIMIT or not _looks_text(p):
                    continue
            except OSError:
                continue
            yield p, rel


def _looks_text(p: Path) -> bool:
    try:
        with p.open("rb") as f:
            chunk = f.read(8192)
    except OSError:
        return False
    return b"\x00" not in chunk


def main() -> int:
    findings: list[tuple[str, int, str]] = []
    for path, rel in iter_files(ROOT):
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        low = text.lower()
        for i, line in enumerate(text.splitlines(), 1):
            ll = line.lower()
            for term in AUDIT_TERMS:
                if term.lower() in ll:
                    findings.append((rel, i, term))
    for rel, line, term in findings:
        print(f"{rel}:{line}: {term}")
    if findings:
        print(f"\n{len(findings)} finding(s) outside the allowlist", file=sys.stderr)
        return 1
    print("completion audit: 0 findings")
    return 0


if __name__ == "__main__":
    sys.exit(main())
