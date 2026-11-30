"""Notice locations (Requirements 9.10, 7.8, 7.9): every notice reaches the API payloads.

The Frontend does not hard-code notice text and no longer renders a notice banner. The API still carries the
exact text in ``/api/meta`` ``notice``/``notices`` and in each experiment payload, and the fixed header keeps the
experiment's provenance label chip. The checker is run against mutated copies too, to prove it fails when any
location lacks its notice."""
from __future__ import annotations

import re
from pathlib import Path

from f1lab.provenance import NOTICES, SPEED_DREAMS_NOTICE, SYNTHETIC_NOTICE

FRONTEND = Path(__file__).resolve().parents[1] / "frontend"

# the experiment list is the single landing page; 'new' is the only other top-level route
LIST_ROUTE = "!head || head === 'dashboard' || head === 'experiments'"
TOP_LEVEL_ROUTES = {"new": "head === 'new'"}


def check_meta(meta: dict) -> list[str]:
    problems = []
    if meta.get("notice") != SPEED_DREAMS_NOTICE:
        problems.append("/api/meta notice is not SPEED_DREAMS_NOTICE")
    notices = meta.get("notices") or {}
    for mode, text in (("speed_dreams", SPEED_DREAMS_NOTICE),):
        if notices.get(mode) != text:
            problems.append(f"/api/meta notices[{mode}] missing or changed")
    return problems


def check_experiment_payload(d: dict, mode: str) -> list[str]:
    want = NOTICES[mode]
    return [f"experiment payload {k} lacks the {mode} notice" for k in ("synthetic_notice", "notice") if d.get(k) != want]


def check_frontend(index_html: str, setup_js: str, app_js: str, css: str) -> list[str]:
    problems = []
    m = re.search(r'<div class="fixed-head">(.*?)</div>\s*<main', index_html, re.S)
    head = m.group(1) if m else ""
    if not m:
        problems.append("index.html: fixed header not found")
    if 'id="banner"' in index_html:
        problems.append("index.html: the notice banner must not be rendered")
    if 'id="header-label"' not in head:
        problems.append("index.html: #header-label is not inside the fixed header")
    if not re.search(r"\.fixed-head\{[^}]*position:sticky", css):
        problems.append("style.css: .fixed-head is not sticky")
    if not re.search(re.escape(LIST_ROUTE) + r"\)[^\n]*?clearProvenance\(\)", app_js):
        problems.append("app.js: the experiment list route does not clear the previous experiment's label")
    for route, pattern in TOP_LEVEL_ROUTES.items():
        if not re.search(re.escape(pattern) + r"\)[^\n]*?clearProvenance\(\)", app_js):
            problems.append(f"app.js: route '{route}' does not clear the previous experiment's label")
    if not re.search(r"head === 'e' && parts\[1\][\s\S]*?clearProvenance\(\)", app_js):
        problems.append("app.js: experiment views do not clear the previous experiment's label")
    if "setProvenance(d)" not in setup_js or "d.source_label" not in setup_js:
        problems.append("setup_lab.js: experiment header does not set the label from the experiment")
    return problems


def read_frontend() -> tuple[str, str, str, str]:
    return tuple((FRONTEND / n).read_text(encoding="utf-8") for n in ("index.html", "setup_lab.js", "app.js", "style.css"))


def test_meta_carries_every_notice(client):
    assert check_meta(client.get("/api/meta").json()) == []


def test_experiment_payloads_carry_their_mode_notice(client, make_experiment):
    assert check_experiment_payload(make_experiment(), "speed_dreams") == []
    assert set(NOTICES) == {"synthetic", "speed_dreams"}
    assert check_experiment_payload({"synthetic_notice": SPEED_DREAMS_NOTICE, "notice": SPEED_DREAMS_NOTICE}, "speed_dreams") == []
    assert check_experiment_payload({"synthetic_notice": SYNTHETIC_NOTICE, "notice": SYNTHETIC_NOTICE}, "speed_dreams")


def test_frontend_has_no_notice_banner_and_keeps_the_label():
    assert check_frontend(*read_frontend()) == []


def test_static_frontend_is_served_without_the_banner(client):
    html = client.get("/").text
    assert 'class="fixed-head"' in html and 'id="banner"' not in html


def test_checker_detects_a_missing_notice_location(client, make_experiment):
    meta = client.get("/api/meta").json()
    assert check_meta({**meta, "notice": "x"})
    assert check_meta({**meta, "notices": {**meta["notices"], "speed_dreams": ""}})
    assert check_meta({**meta, "notices": {k: v for k, v in meta["notices"].items() if k != "speed_dreams"}})
    d = make_experiment()
    assert check_experiment_payload({**d, "synthetic_notice": "other"}, "speed_dreams")
    assert check_experiment_payload({k: v for k, v in d.items() if k != "notice"}, "speed_dreams")

    index, setup, app, css = read_frontend()
    assert check_frontend(index, setup, app, css) == []
    assert check_frontend(index + '<div class="banner" id="banner"></div>', setup, app, css)
    assert check_frontend(index.replace('id="header-label"', 'id="elsewhere"'), setup, app, css)
    assert check_frontend(index, setup.replace("d.source_label", "''"), app, css)
    assert check_frontend(index, setup, css=css.replace("position:sticky", "position:static"), app_js=app)
    assert check_frontend(index, setup, app.replace("head === 'new') { setNav('experiments'); clearProvenance();", "head === 'new') { setNav('experiments');"), css)
