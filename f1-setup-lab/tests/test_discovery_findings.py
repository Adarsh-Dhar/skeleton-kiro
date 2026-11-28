"""Discovery completeness: design.md must carry every required Discovery_Findings subsection (Requirement 2),
every "not confirmed" item needs a fallback, and the fixtures directory must agree with the fixtures subsection."""
from __future__ import annotations

import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
DESIGN = REPO / ".kiro" / "specs" / "f1-speed-dreams-simulation" / "design.md"
FIXTURES = Path(__file__).resolve().parent / "fixtures" / "speed_dreams"

# Required topic -> regex that must match a "###" heading inside Discovery Findings.
REQUIRED = {
    "launch": r"non-interactive launch",
    "platforms": r"windows and macos",
    "setup files": r"setup file",
    "results": r"result/log",
    "community projects": r"community",
    "determinism": r"determinism",
    "duration": r"session duration",
    "parallel": r"parallel",
    "derivable metrics": r"derivable metrics",
    "default car and track": r"default car and track",
    "fixtures": r"fixtures",
}


def _findings() -> str:
    text = DESIGN.read_text(encoding="utf-8")
    match = re.search(r"^## Discovery Findings\n(.*?)(?=^## )", text, re.S | re.M)
    assert match, "design.md has no '## Discovery Findings' section"
    return match.group(1)


def _subsections(body: str) -> dict[str, str]:
    """Split on '### ' headings (deeper '####' headings stay inside their parent)."""
    parts = re.split(r"^### (.+)$", body, flags=re.M)
    return {parts[i].strip(): parts[i + 1] for i in range(1, len(parts), 2)}


def test_every_required_subsection_is_present():
    subs = _subsections(_findings())
    missing = []
    for topic, pattern in REQUIRED.items():
        found = False
        for title, content in subs.items():
            # Community projects live as rows and a decision paragraph inside the results subsection.
            haystack = title if topic != "community projects" else title + "\n" + content
            if re.search(pattern, haystack, re.I):
                found = bool(content.strip())
                if found:
                    break
        if not found:
            missing.append(topic)
    assert not missing, f"Discovery_Findings is missing subsections: {missing}"


def test_every_not_confirmed_item_has_a_fallback():
    offenders = [
        title
        for title, content in _subsections(_findings()).items()
        if re.search(r"not confirmed", content, re.I) and not re.search(r"fall\s?back", content, re.I)
    ]
    assert not offenders, f"'not confirmed' without a fallback in: {offenders}"


def test_fixture_directory_matches_the_fixtures_subsection():
    subs = _subsections(_findings())
    title = next(t for t in subs if re.search(r"fixtures", t, re.I))
    content = subs[title]
    files = [p for p in FIXTURES.glob("*") if p.is_file()] if FIXTURES.exists() else []
    says_not_captured = re.search(r"not captured", content, re.I) is not None
    if says_not_captured:
        assert not files, f"findings say 'not captured' but fixtures exist: {[p.name for p in files]}"
    else:
        assert re.search(r"captured", content, re.I), "fixtures subsection states neither captured nor not captured"
        assert files, "findings say fixtures were captured but the directory has no files"
        for name in re.findall(r"^\| `([^`]+)` \|", content, re.M):
            assert (FIXTURES / name).is_file(), f"fixture listed in design.md is missing: {name}"
            assert (FIXTURES / f"{name}.version").is_file(), f"no version file next to {name}"
