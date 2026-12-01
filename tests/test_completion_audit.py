"""Tests for scripts/completion_audit.py (Requirement 19.1, 19.5): the audit exists, its constants are
declared, it finds planted terms outside the allowlist, and the real repository currently audits clean."""
from __future__ import annotations

import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("completion_audit", ROOT / "scripts" / "completion_audit.py")
audit = importlib.util.module_from_spec(spec)
spec.loader.exec_module(audit)


def test_audit_constants_declared():
    assert len(audit.AUDIT_TERMS) == 17
    assert {".git", ".venv", ".run", ".hypothesis", ".pytest_cache", ".ruff_cache", "node_modules", "data"} <= audit.EXCLUDED_DIRS
    for allowed in (".kiro/specs/f1-speed-dreams-simulation/", "wattwise-lab/", "tests/test_completion_audit.py"):
        assert audit.ALLOWLIST_PREFIXES.count(allowed) == 1 or allowed in audit.ALLOWLIST_FILES


def test_term_search_finds_a_planted_finding(tmp_path):
    (tmp_path / "pkg").mkdir()
    (tmp_path / "pkg" / "mod.py").write_text('x = "OpenF1"\n')
    found = [(rel, line, term) for path, rel in audit.iter_files(tmp_path) for line, term in
             [(i, t) for i, line_text in enumerate(path.read_text().splitlines(), 1) for t in audit.AUDIT_TERMS if t.lower() in line_text.lower()]]
    assert found == [("pkg/mod.py", 1, "openf1")]


def test_allowlist_hides_a_planted_finding(tmp_path, monkeypatch):
    monkeypatch.setattr(audit, "ROOT", tmp_path)
    monkeypatch.setattr(audit, "ALLOWLIST_PREFIXES", ("pkg/",))
    (tmp_path / "pkg").mkdir()
    (tmp_path / "pkg" / "mod.py").write_text('x = "openf1"\n')
    assert list(audit.iter_files(tmp_path)) == []


def test_repository_audits_clean():
    """The audit is part of the release suite: the real tree must produce 0 findings."""
    assert audit.main() == 0
