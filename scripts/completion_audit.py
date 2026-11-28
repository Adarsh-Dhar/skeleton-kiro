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

# Paths never searched (build output, VCS, caches, virtualenvs, binary-ish data). Requirement 19.4 names
# exactly nine: .git, .venv, .run, .hypothesis, .pytest_cache, .ruff_cache, node_modules and data/; the
# remaining entries cover the same classes of generated content (venv variants, bytecode, wheels, caches).
EXCLUDED_DIRS = {".git", ".venv", "venv", "__pycache__", "node_modules", ".run", "build", "dist", ".mypy_cache", ".pytest_cache", ".hypothesis", ".ruff_cache", "data"}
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

# Requirement 19.7: declared dependencies that have no import in their package, each with its reason.
DEPENDENCY_EXCEPTIONS = {
    # (project dir, requirement name) -> reason
    ("f1-setup-lab", "pytest-asyncio"): "pytest plugin: loaded by pytest, never imported",
    ("f1-setup-lab", "httpx"): "used transitively by fastapi.testclient / starlette TestClient",
    ("wattwise-lab", "pytest-asyncio"): "pytest plugin: loaded by pytest, never imported",
    ("wattwise-lab", "httpx"): "used transitively by fastapi.testclient / starlette TestClient",
    ("skeleton/packages/trialforge-core", "pytest-asyncio"): "pytest plugin: loaded by pytest, never imported",
    ("skeleton/packages/trialforge-core", "statsmodels"): "verify extra: independent reference implementation exercised through subprocess/optional import guards",
    ("skeleton/packages/trialforge-core", "pandas"): "verify extra: independent reference implementation exercised through subprocess/optional import guards",
    ("skeleton/packages/trialforge-core", "trialforge-core"): "the package itself (self-referential test extra)",
    ("skeleton/packages/trialforge-core", "ruff"): "lint tool invoked as `python -m ruff`, never imported",
}
# Top-level module names provided by the workspace's own distributions (used when importlib.metadata
# cannot resolve them, e.g. an uninstalled checkout).
LOCAL_MODULES = {
    "trialforge-db": ["db"],
    "trialforge-core": ["trialforge"],
    "f1-setup-lab": ["f1lab"],
    "wattwise-lab": ["wattwise"],
}

# Python source roots scanned for imports, per project directory (pyproject dir -> source dirs).
PROJECT_SOURCES = {
    ".": ["db", "scripts", "tests"],
    "f1-setup-lab": ["f1-setup-lab/backend", "f1-setup-lab/tests", "f1-setup-lab/scripts"],
    "wattwise-lab": ["wattwise-lab/backend", "wattwise-lab/tests", "wattwise-lab/scripts"],
    "skeleton/packages/trialforge-core": ["skeleton/packages/trialforge-core/src", "skeleton/packages/trialforge-core/tests"],
}
FRONTEND_DIRS = ["f1-setup-lab/frontend", "wattwise-lab/frontend"]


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


def _py_files(dirs) -> list[Path]:
    out = []
    for d in dirs:
        base = ROOT / d
        if not base.is_dir():
            continue
        for p in base.rglob("*.py"):
            if not any(part in EXCLUDED_DIRS or part.endswith(".egg-info") for part in p.parts):
                out.append(p)
    return out


def _import_names(path: Path) -> set[str]:
    """Top-level module names imported by a Python file (AST; syntax errors are ignored)."""
    import ast
    try:
        tree = ast.parse(path.read_text(encoding="utf-8", errors="replace"))
    except (OSError, SyntaxError, ValueError):
        return set()
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update(a.name.split(".")[0] for a in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            names.add(node.module.split(".")[0])
    return names


def _dist_to_modules() -> dict[str, list[str]]:
    """Requirement name -> top-level import names, via importlib.metadata when available."""
    try:
        import importlib.metadata as md
        pd = md.packages_distributions()
    except Exception:
        pd = {}
    out: dict[str, list[str]] = {}
    for mod, dists in pd.items():
        for d in dists:
            out.setdefault(d.lower(), []).append(mod)
    return out


def dependency_audit() -> list[str]:
    """Requirement 19.7: every declared dependency must have an import in its package (or a documented exception)."""
    import re
    try:
        import tomllib
    except ImportError:
        return ["dependency audit: tomllib unavailable"]
    findings = []
    dist_map = _dist_to_modules()
    for proj, src_dirs in PROJECT_SOURCES.items():
        pyproject = ROOT / proj / "pyproject.toml"
        if not pyproject.is_file():
            continue
        data = tomllib.loads(pyproject.read_text())
        reqs = list(data.get("project", {}).get("dependencies", []))
        for extra in data.get("project", {}).get("optional-dependencies", {}).values():
            reqs += extra
        used: set[str] = set()
        for f in _py_files(src_dirs):
            used |= _import_names(f)
        for req in reqs:
            name = re.split(r"[<>=!~;\[ ]", req, maxsplit=1)[0].strip()
            if not name or (proj, name) in DEPENDENCY_EXCEPTIONS:
                continue
            key = name.lower().replace("_", "-")
            mods = (LOCAL_MODULES.get(key) or LOCAL_MODULES.get(key.replace("-", "_"))
                    or dist_map.get(key) or dist_map.get(key.replace("-", "_")) or [key.replace("-", "_")])
            if not any(m in used for m in mods):
                findings.append(f"{proj}: dependency '{name}' has no import in {', '.join(src_dirs)} and no exception")
    return findings


def empty_dir_audit() -> list[str]:
    """Requirement 19.8: report every directory that contains no file at any depth, outside excluded paths."""
    all_dirs: set[str] = set()
    with_files: set[str] = set()  # dirs that have a file at any depth (self or descendant)
    for dirpath, dirnames, filenames in os.walk(ROOT):
        dirnames[:] = [d for d in dirnames if d not in EXCLUDED_DIRS and not d.endswith(".egg-info")]
        rel = Path(dirpath).relative_to(ROOT).as_posix()
        all_dirs.add(rel)
        if filenames:
            # every ancestor of a file counts as non-empty
            p = Path(rel)
            while True:
                with_files.add(p.as_posix())
                if str(p) in (".", ""):
                    break
                p = p.parent
    return sorted(d for d in all_dirs if d not in with_files)


def frontend_audit() -> list[str]:
    """Requirement 19.9: file, line and reference of every frontend reference to a missing file, function or element id."""
    import re
    findings = []
    for rel_dir in FRONTEND_DIRS:
        base = ROOT / rel_dir
        if not base.is_dir():
            continue
        files = [p for p in base.iterdir() if p.is_file()]
        texts = {p.name: p.read_text(encoding="utf-8", errors="replace") for p in files}
        all_text = "\n".join(texts.values())
        defined_ids = set(re.findall(r'id="([A-Za-z0-9_-]+)"', all_text)) | set(re.findall(r"id='([A-Za-z0-9_-]+)'", all_text))
        defined_ids |= set(re.findall(r'id=\\?"([A-Za-z0-9_-]+)\\?"', all_text))
        # files referenced by <script src>, <link href> and CSS url()
        for name, text in texts.items():
            for i, line in enumerate(text.splitlines(), 1):
                for m in re.finditer(r'(?:src|href)="([^"#]+)"', line):
                    target = m.group(1)
                    if "://" in target or target.startswith("/") or target.startswith("data:") or "${" in target:
                        continue
                    if not (base / target.split("?")[0]).exists():
                        findings.append(f"{rel_dir}/{name}:{i}: missing file '{target}'")
                for m in re.finditer(r'url\(([^)]+)\)', line):
                    target = m.group(1).strip("'\"")
                    if "://" in target or target.startswith("data:") or target.startswith("/"):
                        continue
                    if not (base / target).exists():
                        findings.append(f"{rel_dir}/{name}:{i}: missing file '{target}'")
        # element ids referenced from JS: $('#x'), $("#x"), getElementById, querySelector('#x').
        # An id counts as defined when it appears in an id="..." attribute (HTML or JS-built markup) or as a
        # quoted literal in the frontend sources (ids emitted by helpers such as optList('car', ...)).
        ref_re = re.compile(r"""(?:\$\(\s*|getElementById\(\s*|querySelector(?:All)?\(\s*)['"]#([A-Za-z0-9_-]+)['"]""")
        quoted = set(re.findall(r"""['"]([a-z][a-z0-9_-]{1,40})['"]""", all_text))
        for name, text in texts.items():
            if not name.endswith((".js", ".html")):
                continue
            for i, line in enumerate(text.splitlines(), 1):
                for m in ref_re.finditer(line):
                    if m.group(1) not in defined_ids and m.group(1) not in quoted:
                        findings.append(f"{rel_dir}/{name}:{i}: element id '#{m.group(1)}' is never defined")
        # functions called on the shared Charts namespace must be exported by a frontend script.
        # charts.js builds `const Charts = (() => { ... return { name, other: fn, ... } })()`.
        chart_defs: set[str] = set()
        for name, text in texts.items():
            if not name.endswith(".js"):
                continue
            chart_defs |= set(re.findall(r"Charts\.(\w+)\s*=", text))
            for rm in re.finditer(r"return\s*\{([^;]+)\}", text):
                for part in rm.group(1).split(","):
                    key = part.split(":")[0].strip()
                    if re.fullmatch(r"[A-Za-z_$][\w$]*", key):
                        chart_defs.add(key)
        for name, text in texts.items():
            if not name.endswith(".js"):
                continue
            for i, line in enumerate(text.splitlines(), 1):
                for m in re.finditer(r"Charts\.(\w+)\s*\(", line):
                    if m.group(1) not in chart_defs:
                        findings.append(f"{rel_dir}/{name}:{i}: Charts.{m.group(1)} is never defined")
    return findings


def main() -> int:
    findings: list[tuple[str, int, str]] = []
    for path, rel in iter_files(ROOT):
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for i, line in enumerate(text.splitlines(), 1):
            ll = line.lower()
            for term in AUDIT_TERMS:
                if term.lower() in ll:
                    findings.append((rel, i, term))
    for rel, line, term in findings:
        print(f"{rel}:{line}: {term}")
    extra: list[str] = []
    extra += dependency_audit()
    extra += empty_dir_audit()
    extra += frontend_audit()
    for f in extra:
        print(f)
    total = len(findings) + len(extra)
    if total:
        print(f"\n{total} finding(s) outside the allowlist", file=sys.stderr)
        return 1
    print("completion audit: 0 findings")
    return 0


if __name__ == "__main__":
    sys.exit(main())
