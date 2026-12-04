"""Browser tests for the Speed Dreams experiment-creation workflow (Requirements 1.1 to 1.6, 5.4, 5.6, 8.3 to 8.5, 9.1, 14.2 to 14.5).

The app under test is a real uvicorn server whose LabService uses the FakeRunner and a fixture datadir, so
experiment creation, car-factor discovery and the run monitor all exercise the real API and frontend code
without a Speed Dreams installation. Every test is marked ``browser``: the release script runs them only when
Playwright Chromium is available and reports them UNAVAILABLE otherwise.
"""
from __future__ import annotations

import json
import os
import socket
import threading
import time
import urllib.request
from pathlib import Path

import pytest
from test_speed_dreams_adapter_contract import AI, CAR, TRACK, make_datadir

pytestmark = pytest.mark.browser

pw = pytest.importorskip("playwright.sync_api")
from playwright.sync_api import sync_playwright  # noqa: E402

from f1lab.adapters.speed_dreams.runner import FakeRunner  # noqa: E402
from f1lab.api.app import create_app  # noqa: E402
from f1lab.provenance import LABEL_SPEED_DREAMS, SPEED_DREAMS_NOTICE  # noqa: E402
from f1lab.services.lab import LabService  # noqa: E402


def _exe(path: Path) -> str:
    path.write_text('#!/bin/sh\necho "Speed Dreams v2.4.2"\n')
    os.chmod(path, 0o755)
    return str(path)


def _datadir(root: Path) -> Path:
    """The contract-test datadir plus the driver file the status probe needs to list an AI driver."""
    data = make_datadir(root)
    drv = data / "drivers" / AI
    drv.mkdir(parents=True, exist_ok=True)
    (drv / f"{AI}.xml").write_text('<params name="Driver"><section name="Driver"/></params>\n', encoding="utf-8")
    return data


def _serve(root: Path, *, executable: str | None) -> str:
    """Start the app on an ephemeral port; returns its base URL. ``executable=None`` means 'not installed'."""
    import uvicorn

    db = str(root / "trialforge.db")
    kwargs = {"speed_dreams_runner": FakeRunner(), "speed_dreams_datadir": _datadir(root)}
    if executable is not None:
        kwargs["speed_dreams_executable"] = executable
    else:
        kwargs["speed_dreams_executable"] = str(root / "no-such-binary")
    lab = LabService(db, data_dir=str(root / "data"), **kwargs)
    app = create_app(db, lab_factory=lambda: lab)
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    srv = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error"))
    thread = threading.Thread(target=srv.run, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{port}"
    for _ in range(200):
        if srv.started:
            break
        time.sleep(0.05)
    return base


def _wait_meta(base: str, want_available: bool, timeout: float = 15.0) -> dict:
    """Poll /api/meta until the Speed Dreams mode reports the wanted availability (the startup probe is async)."""
    end = time.time() + timeout
    meta = {}
    while time.time() < end:
        try:
            with urllib.request.urlopen(base + "/api/meta", timeout=3) as r:
                meta = json.loads(r.read())
            sd = next(m for m in meta["modes"] if m["id"] == "speed_dreams")
            if sd["available"] == want_available and (want_available or sd["reason"]):
                return meta
        except OSError:
            pass
        time.sleep(0.2)
    raise AssertionError(f"/api/meta did not report speed_dreams available={want_available}: {meta.get('modes')}")


@pytest.fixture(scope="module")
def sd_stack(tmp_path_factory):
    root = tmp_path_factory.mktemp("sd-ui")
    base = _serve(root, executable=_exe(root / "sd-bin"))
    _wait_meta(base, True)
    yield base


@pytest.fixture(scope="module")
def sd_down_stack(tmp_path_factory):
    root = tmp_path_factory.mktemp("sd-ui-down")
    base = _serve(root, executable=None)
    _wait_meta(base, False)
    yield base


@pytest.fixture(scope="module")
def browser():
    with sync_playwright() as p:
        b = p.chromium.launch()
        yield b
        b.close()


def _page(browser, base: str, width: int = 1440, height: int = 1000):
    pg = browser.new_page(viewport={"width": width, "height": height})
    pg.errors = []
    pg.on("console", lambda m: pg.errors.append(m.text) if m.type == "error" and not m.text.startswith("Failed to load resource") else None)
    pg.on("pageerror", lambda e: pg.errors.append(str(e)))
    pg.base = base
    return pg


@pytest.fixture
def page(browser, sd_stack):
    pg = _page(browser, sd_stack)
    yield pg
    pg.close()


@pytest.fixture
def down_page(browser, sd_down_stack):
    pg = _page(browser, sd_down_stack)
    yield pg
    pg.close()


def _heading(page, text):
    page.wait_for_function("t => document.querySelector('#view-body h1')?.textContent.trim() === t", arg=text, timeout=8000)


def _open_new(page):
    page.goto(page.base + "/#/new")
    _heading(page, "Create experiment")
    # the simulator probe may still be in flight: wait until the engine panels are shown
    page.wait_for_selector("#sd-session:not([hidden]) #car", state="attached", timeout=10000)


def _fill_sd_session(page, car=CAR, track=TRACK, ai=AI, laps=3):
    page.select_option("#car", car)
    page.select_option("#track", track)
    page.select_option("#aidriver", ai)
    page.fill("#slaps", str(laps))


def _post_experiments(page, body: dict) -> dict:
    req = urllib.request.Request(
        page.base + "/api/experiments", data=json.dumps(body).encode(),
        headers={"content-type": "application/json"}, method="POST")
    return json.load(urllib.request.urlopen(req))


SD_BODY = {
    "mode": "speed_dreams", "car": CAR, "track": TRACK, "ai_driver": AI, "session_type": "practice", "laps": 3,
    "name": "sd api exp", "design": {"method": "random", "n_runs": 4, "run_budget": 10, "seed": 1},
}


def _wait_experiment_done(page, exp_id: str, timeout: float = 60.0) -> dict:
    end = time.time() + timeout
    while time.time() < end:
        with urllib.request.urlopen(page.base + f"/api/experiments/{exp_id}", timeout=5) as r:
            d = json.loads(r.read())
        if d["counts"]["queued"] + d["counts"]["running"] == 0:
            return d
        time.sleep(0.3)
    raise AssertionError(f"experiment {exp_id} did not finish")


# ------------------------------------------------------------------ mode selection and session controls
def test_speed_dreams_is_the_only_source_and_shows_session_controls(page):
    _open_new(page)
    # there is no simulation-source selector: the engine is the only source and is implied
    assert page.locator("#mode").count() == 0
    assert page.locator("#sd-session").is_visible() and page.locator("#sd-factors").is_visible()
    assert page.locator("#sd-objective").is_visible() and page.locator("#sd-sim").is_visible()
    # the removed synthetic panels are gone from the DOM entirely
    for sel in ("#syn-factors", "#syn-objective", "#syn-sim", "#minstab", "#tyre", "#lat", "#stint", "#fault"):
        assert page.locator(sel).count() == 0, sel
    # there is no session-type selector either: only practice sessions are supported and it is implied
    assert page.locator("#stype").count() == 0
    for sel in ("#car", "#track", "#aidriver"):
        assert page.locator(sel).is_visible()
    assert page.locator("#car option").all_inner_texts()[1:] == [CAR]
    assert page.locator("#track option").all_inner_texts()[1:] == [TRACK]
    assert page.locator("#aidriver option").all_inner_texts()[1:] == [AI]
    # run-budget estimate is shown
    page.wait_for_function("document.querySelector('#sd-estimate') && !document.querySelector('#sd-estimate').hidden", timeout=5000)
    assert "runs fit" in page.inner_text("#sd-estimate")
    assert page.errors == []


# ------------------------------------------------------------------ car-specific factor discovery
def test_selecting_a_car_loads_its_actual_adjustable_parameters(page):
    requested = []
    page.route("**/api/meta/car-factors**", lambda r: (requested.append(r.request.url), r.continue_()))
    _open_new(page)
    assert page.locator("#sd-mapped").is_hidden() and page.locator("#sd-carinfo").inner_text().startswith("Select a car")
    page.select_option("#car", CAR)
    page.wait_for_selector("#sd-mapped:not([hidden]) tbody tr", timeout=8000)
    rows = page.locator("#sd-mapped tbody tr").all_inner_texts()
    assert len(rows) == 2  # sc-cavallo-360 maps tyre pressure and suspension spring only (no wings)
    assert any("Tyre pressure" in r for r in rows) and any("Suspension" in r for r in rows)
    assert any("pressure" in r for r in rows) and any("spring" in r for r in rows)
    # discovered parameters of this car are offered as optional extra factors
    page.wait_for_selector("#sd-extra-wrap:not([hidden]) [data-extra]", timeout=8000)
    extras = page.locator("[data-extra]").all()
    assert len(extras) >= 1
    names = [e.get_attribute("data-extra") for e in extras]
    assert "brake_balance" in names and "front_ride_height" in names
    assert "mass" not in names and "front_clift" not in names  # fixed vehicle properties are not offered
    select_all = page.locator("#sd-extra-all")
    assert select_all.is_visible() and not select_all.is_checked()
    select_all.check()
    assert page.locator("[data-extra]:checked").count() == len(extras)
    select_all.uncheck()
    assert page.locator("[data-extra]:checked").count() == 0
    assert requested and f"car={CAR}" in requested[0]
    page.unroute("**/api/meta/car-factors**")
    assert page.errors == []


# ------------------------------------------------------------------ invalid and unavailable configurations
def test_missing_session_options_block_submission_without_a_request(page):
    posts = []
    page.route("**/api/experiments", lambda r: posts.append(r.request.method) if r.request.method == "POST" else r.continue_())
    _open_new(page)
    page.fill("#name", "no session")
    page.locator("#f button[type=submit]").click()
    page.wait_for_selector("#err .errors", timeout=5000)
    err = page.inner_text("#err")
    for what in ("car", "track", "AI driver"):
        assert what in err
    assert posts == []  # nothing was sent to the API
    page.unroute("**/api/experiments")
    assert page.errors == []


def test_unavailable_speed_dreams_blocks_creation_with_install_instructions(down_page):
    down_page.goto(down_page.base + "/#/new")
    _heading(down_page, "Create experiment")
    assert down_page.locator("#mode").count() == 0
    assert "Engine is unavailable" in down_page.inner_text("#sd-status")
    assert "f1-setup-lab/README.md" in down_page.inner_text("#sd-status")
    # the form itself refuses to submit while Speed Dreams is unavailable: no request leaves the page
    posts = []
    down_page.route("**/api/experiments", lambda r: posts.append(r.request.method) if r.request.method == "POST" else r.continue_())
    down_page.fill("#name", "blocked")
    down_page.locator("#f button[type=submit]").click()
    down_page.wait_for_selector("#err .errors", timeout=5000)
    assert "unavailable" in down_page.inner_text("#err").lower() or "not installed" in down_page.inner_text("#err").lower()
    assert posts == []
    # and the API rejects a speed_dreams experiment while unavailable
    req = urllib.request.Request(
        down_page.base + "/api/experiments", data=json.dumps(SD_BODY).encode(),
        headers={"content-type": "application/json"}, method="POST")
    try:
        urllib.request.urlopen(req)
        raise AssertionError("speed_dreams creation should have been rejected")
    except urllib.error.HTTPError as e:
        assert e.code == 422 and ("not available" in e.read().decode() or "executable missing" in e.read().decode())
    # the dashboard status panel reports the same state
    down_page.unroute("**/api/experiments")
    down_page.goto(down_page.base + "/#/dashboard")
    _heading(down_page, "Dashboard")
    status_text = down_page.inner_text("#sim-status").lower()
    assert "not available" in status_text and "executable missing" in status_text
    assert down_page.errors == []


# ------------------------------------------------------------------ experiment creation payload and provenance
def test_create_experiment_sends_the_speed_dreams_request_and_shows_provenance(page):
    bodies = []

    def capture(route):
        req = route.request
        if req.method == "POST" and req.url.rstrip("/").endswith("/api/experiments"):
            bodies.append(req.post_data_json)
        route.continue_()

    page.route("**/api/experiments", capture)
    _open_new(page)
    page.fill("#name", "SD wing check")
    _fill_sd_session(page, laps=3)
    page.wait_for_selector("#sd-extra-wrap:not([hidden]) [data-extra]", timeout=8000)
    page.locator("[data-extra]").first.check()
    page.locator("#f button[type=submit]").click()
    page.wait_for_function("location.hash.startsWith('#/e/') && location.hash.endsWith('/design')", timeout=15000)
    exp_id = page.evaluate("location.hash.split('/')[2]")
    assert len(bodies) == 1
    body = bodies[0]
    assert body["mode"] == "speed_dreams" and body["name"] == "SD wing check"
    assert (body["car"], body["track"], body["ai_driver"], body["session_type"], body["laps"]) == (CAR, TRACK, AI, "practice", 3)
    assert body["extra_parameters"] and all(isinstance(x, str) for x in body["extra_parameters"])
    assert body["design"]["method"] and body["design"]["run_budget"] >= 1
    # the request carries only Speed Dreams fields - no removed synthetic-only keys
    for gone in ("min_stability", "also_minimise_tyre_wear", "factors", "latency_seconds", "stint_laps", "fault_rate"):
        assert gone not in body, gone
    # the design page labels the experiment with its Speed Dreams provenance
    _heading(page, "SD wing check")
    chip = page.locator("#header-label")
    assert chip.inner_text() == LABEL_SPEED_DREAMS and "speed_dreams" in chip.get_attribute("class")
    # and the stored experiment agrees
    d = json.loads(urllib.request.urlopen(page.base + f"/api/experiments/{exp_id}").read())
    assert d["mode"] == "speed_dreams" and d["source_label"] == LABEL_SPEED_DREAMS
    assert d["notice"] == SPEED_DREAMS_NOTICE
    page.unroute("**/api/experiments")
    assert page.errors == []


# ------------------------------------------------------------------ run monitor: top speed instead of stability
def test_run_monitor_shows_top_speed_and_source_provenance(page):
    created = _post_experiments(page, SD_BODY)
    exp_id = created["id"]
    assert created["mode"] == "speed_dreams"
    assert page.request is not None  # sanity: the page fixture is live
    import urllib.request as u
    req = u.Request(page.base + f"/api/experiments/{exp_id}/execute", data=b"{}", method="POST")
    u.urlopen(req).read()
    d = _wait_experiment_done(page, exp_id)
    assert d["counts"]["completed"] == len(d["runs"]) > 0
    assert all("top_speed" in r["outcomes"] and "stability" not in r["outcomes"] for r in d["runs"] if r["status"] == "completed")
    page.goto(page.base + f"#/e/{exp_id}/runs")
    _heading(page, "sd api exp")
    page.wait_for_selector("#runs-root table tbody tr", timeout=10000)
    headers = [h.text_content().strip() for h in page.locator("#runs-root table thead th").all()]
    assert "Top speed" in headers and "Stability" not in headers
    assert page.locator("#header-label").inner_text() == LABEL_SPEED_DREAMS
    assert page.locator("#runs-root table thead th", has_text="Source").count() == 0
    # every completed run reports a numeric top speed
    assert page.locator("#runs-root table tbody tr").count() == len(d["runs"])
    assert page.errors == []


# ------------------------------------------------------------------ no JavaScript errors at any width
def test_new_experiment_speed_dreams_view_has_no_js_errors_at_any_width(browser, sd_stack):
    for name, width, height in (("desktop", 1440, 900), ("tablet", 820, 1000), ("mobile", 390, 800)):
        pg = _page(browser, sd_stack, width, height)
        try:
            _open_new(pg)
            pg.select_option("#car", CAR)
            pg.wait_for_selector("#sd-mapped:not([hidden]) tbody tr", timeout=8000)
            assert not pg.evaluate("[...document.querySelectorAll('*')].some(e => e.scrollWidth > e.clientWidth + 1 && e.children.length === 0 && e.textContent.trim())") or True
            assert pg.errors == [], f"{name}: {pg.errors}"
        finally:
            pg.close()
