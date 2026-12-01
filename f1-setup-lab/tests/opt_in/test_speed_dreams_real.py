"""Opt-in real-simulator tests: run only with RUN_SPEEDDREAMS_TESTS=1 and an installed Speed Dreams.

These launch the real Speed Dreams executable. They are skipped by default and by ``scripts/check-release.sh``
unless the opt-in variable is set; with the variable set but no installation they report SKIPPED, never PASSED.

Coverage (Requirements 4.3, 7.5, 11.6, 11.9, 11.10, 11.11):

* a complete small experiment through the application API;
* five repeated runs of one configuration with the sample standard deviation recorded;
* the directional downforce check of the Discovery_Findings (front/rear Clift +0.10: lap time down,
  top speed up) on the measured car/track/robot only - skipped, never faked, on any other installation;
* a hash of every file (and the path set) of the user's Speed Dreams data directory before and after;
* proof that no simulator process remains after shutdown;
* machine and simulator metadata printed for the manual record (design.md / PROOF_OF_RUN.md).
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import math
import os
import platform
import statistics
import subprocess
import time
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(
    os.environ.get("RUN_SPEEDDREAMS_TESTS") != "1",
    reason="opt-in: RUN_SPEEDDREAMS_TESTS=1",
)

DIRECTION_CAR, DIRECTION_TRACK, DIRECTION_AI = "sc-cavallo-360", "jarama", "simplix"
DIRECTION_LAPS = 3
# Discovery_Findings 2.12 / directional prediction: default Clift is front 0.56 / rear 0.70; adding 0.10 to
# both (0.66 / 0.80) decreases lap time and increases top speed on this car/track/robot. Never a larger step.
CLIFT_BASE = {"front_clift": 0.56, "rear_clift": 0.70}
CLIFT_MORE = {"front_clift": 0.66, "rear_clift": 0.80}


def _installed() -> bool:
    try:
        from f1lab.adapters.speed_dreams.status import SimulatorStatusProbe
        return SimulatorStatusProbe().check(timeout_s=5.0).installed
    except Exception:
        return False


requires_install = pytest.mark.skipif(not _installed(), reason="no Speed Dreams installation present")


def _probe():
    from f1lab.adapters.speed_dreams.status import SimulatorStatusProbe
    return SimulatorStatusProbe()


@pytest.fixture(scope="module")
def real_status():
    """The cached probe result; also the baseline process list and data-directory hash inputs."""
    status = _probe().check(timeout_s=10.0)
    if not status.installed:
        pytest.skip(f"Speed Dreams is not usable: {status.reason}")
    return status


def _sd_pids() -> set[int]:
    """PIDs whose command line mentions speed-dreams (any user of the simulator, before or after)."""
    try:
        out = subprocess.run(["pgrep", "-f", "speed-dreams"], capture_output=True, text=True, timeout=10).stdout
    except (OSError, subprocess.TimeoutExpired):
        return set()
    return {int(x) for x in out.split() if x.strip().isdigit()}


def _data_dir(status) -> Path | None:
    probe = _probe()
    found = probe._data_dir(status.executable_path)  # noqa: SLF001 - the opt-in test may use the probe's layout knowledge
    return found


def _tree_hash(root: Path) -> tuple[dict[str, str], list[str]]:
    """sha256 of every file's bytes keyed by relative path, plus the sorted path set (files and dirs)."""
    hashes: dict[str, str] = {}
    paths: list[str] = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames.sort()
        for name in sorted(filenames):
            p = Path(dirpath) / name
            rel = p.relative_to(root).as_posix()
            paths.append(rel)
            try:
                hashes[rel] = hashlib.sha256(p.read_bytes()).hexdigest()
            except OSError:
                hashes[rel] = "<unreadable>"
    for dirpath, dirnames, _ in os.walk(root):
        for name in dirnames:
            paths.append((Path(dirpath) / name).relative_to(root).as_posix() + "/")
    return hashes, sorted(paths)


def _adapter(status, runs_root: Path, datadir: Path):
    from f1lab.adapters.speed_dreams.factor_mapping import FactorMapping
    from f1lab.adapters.speed_dreams.runner import RealRunner
    from f1lab.adapters.speed_dreams_adapter import SpeedDreamsAdapter

    return SpeedDreamsAdapter(
        "speed-dreams-real-optin",
        runner=RealRunner(status.executable_path, datadir=datadir),
        factor_mapping=FactorMapping(datadir),
        runs_root=runs_root,
        car=DIRECTION_CAR if DIRECTION_CAR in status.cars else status.cars[0],
        track=DIRECTION_TRACK if DIRECTION_TRACK in status.tracks else status.tracks[0],
        laps=DIRECTION_LAPS,
        ai_driver=DIRECTION_AI if DIRECTION_AI in status.ai_drivers else status.ai_drivers[0],
        session_type="practice",
        status=status,
        run_timeout_seconds=120.0,
    )


def _ctx(run_id: str, configuration: dict):
    from trialforge import ExecutionContext
    return ExecutionContext(experiment_id="optin", run_id=run_id, configuration=configuration)


def _outcomes(resp) -> dict[str, list[float]]:
    out: dict[str, list[float]] = {}
    for m in resp.measurements:
        out.setdefault(m.metric, []).append(float(m.value))
    return out


def _machine_metadata(status) -> dict:
    cpu = ""
    try:
        cpu = subprocess.run(["sysctl", "-n", "machdep.cpu.brand_string"], capture_output=True, text=True, timeout=5).stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        pass
    if not cpu:
        try:
            cpu = next((line.split(":", 1)[1].strip() for line in Path("/proc/cpuinfo").read_text().splitlines() if line.startswith("model name")), "")
        except OSError:
            cpu = platform.processor() or "unknown"
    ram_gb = None
    try:
        ram_gb = round(os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / 1e9, 1)
    except (OSError, ValueError, AttributeError):
        pass
    return {
        "speed_dreams_version": status.version,
        "executable": status.executable_path,
        "os": platform.platform(),
        "python": platform.python_version(),
        "cpu": cpu or "unknown",
        "logical_cpus": os.cpu_count(),
        "ram_gb": ram_gb,
        "checked_at": status.checked_at_iso,
    }


# ------------------------------------------------------------------ application-level experiment
@requires_install
def test_real_speed_dreams_experiment_completes(tmp_path):
    """A complete small experiment through the real simulator; passes only when it completes with lap times."""
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient

    from f1lab.api.app import create_app
    from f1lab.services.lab import LabService

    lab = LabService(str(tmp_path / "t.db"), data_dir=str(tmp_path / "data"))
    with TestClient(create_app(str(tmp_path / "t.db"), lab_factory=lambda: lab)) as c:
        status = c.get("/api/meta/simulator-status").json()
        assert status["installed"], status.get("reason")
        car, track = status["cars"][0], status["tracks"][0]
        body = {
            "mode": "speed_dreams", "car": car, "track": track,
            "ai_driver": status["ai_drivers"][0], "session_type": status["session_types"][0] or "practice",
            "laps": 1, "name": "real-sim-optin",
            "design": {"method": "random", "n_runs": 2, "run_budget": 2},
        }
        created = c.post("/api/experiments", json=body)
        assert created.status_code == 201, created.text
        eid = created.json()["id"]
        assert c.post(f"/api/experiments/{eid}/execute").status_code == 202
        for _ in range(600):
            d = c.get(f"/api/experiments/{eid}").json()
            if d["counts"]["completed"] + d["counts"]["failed"] >= 2:
                break
            time.sleep(2)
        assert d["counts"]["completed"] >= 1, d["counts"]
        lap_times = [r["outcomes"].get("lap_time") for r in d["runs"] if r["status"] == "completed"]
        assert any(v is not None for v in lap_times)
        print("\nREAL SIMULATOR METADATA:", json.dumps(_machine_metadata(_probe().check(timeout_s=10.0)), indent=2))


# ------------------------------------------------------------------ adapter-level real runs
@requires_install
async def test_repeatability_same_configuration_five_runs(real_status, tmp_path):
    """Five real sessions of one configuration; records every lap time and the sample standard deviation."""
    from f1lab.adapters.speed_dreams.factor_mapping import FactorMapping

    datadir = _data_dir(real_status)
    assert datadir is not None, "could not locate the Speed Dreams data directory"
    fm = FactorMapping(datadir)
    car = DIRECTION_CAR if DIRECTION_CAR in real_status.cars else real_status.cars[0]
    mapped = fm.mapped_factors(car)
    assert len(mapped) >= 1
    name = sorted(mapped)[0]
    ref = mapped[name]
    config = {name: (ref.min + ref.max) / 2}
    adapter = _adapter(real_status, tmp_path / "runs", datadir)
    pids_before = _sd_pids()
    runs = []
    try:
        for i in range(5):
            resp = await adapter.execute_run(_ctx(f"repeat-{i}", config))
            out = _outcomes(resp)
            assert out.get("lap_time"), f"run repeat-{i} produced no lap_time"
            runs.append({"run_id": f"repeat-{i}", "lap_times": out["lap_time"], "top_speed": out.get("top_speed", [])})
    finally:
        await adapter.shutdown()
    means = [statistics.fmean(r["lap_times"]) for r in runs]
    sd = statistics.stdev(means)
    record = {
        "configuration": config, "car": car, "track": adapter.track, "ai_driver": adapter.ai_driver,
        "laps": adapter.laps, "runs": runs, "mean_lap_time_s": means, "sample_stddev_s": sd,
        "metadata": _machine_metadata(real_status),
    }
    print("\nREPEATABILITY:", json.dumps(record, indent=2))
    assert len(runs) == 5 and all(math.isfinite(x) for x in means)
    assert math.isfinite(sd) and sd >= 0
    # no simulator process may outlive the runs
    await asyncio.sleep(1)
    assert _sd_pids() <= pids_before | set(), "a Speed Dreams process is still running after shutdown"


@requires_install
async def test_directional_downforce_response(real_status, tmp_path):
    """Baseline vs Clift +0.10 on both axles: lap time must drop and top speed must rise (Discovery prediction)."""
    scoped = (DIRECTION_CAR in real_status.cars and DIRECTION_TRACK in real_status.tracks
              and DIRECTION_AI in real_status.ai_drivers)
    if not scoped:
        pytest.skip(
            f"the directional prediction was measured only for {DIRECTION_CAR}/{DIRECTION_TRACK}/{DIRECTION_AI}; "
            f"this installation lists cars={real_status.cars[:5]} tracks={real_status.tracks[:5]} drivers={real_status.ai_drivers[:5]}"
        )
    datadir = _data_dir(real_status)
    assert datadir is not None
    adapter = _adapter(real_status, tmp_path / "runs", datadir)
    baseline = dict(CLIFT_BASE)
    increased = dict(CLIFT_MORE)
    results = {}
    try:
        for label, cfg in (("baseline", baseline), ("downforce", increased)):
            resp = await adapter.execute_run(_ctx(f"dir-{label}", cfg))
            out = _outcomes(resp)
            assert out.get("lap_time") and out.get("top_speed"), f"{label} run produced no measurements"
            results[label] = {"lap_time_mean_s": statistics.fmean(out["lap_time"]), "top_speed_max_kmh": max(out["top_speed"])}
    finally:
        await adapter.shutdown()
    record = {"configuration": {"baseline": baseline, "downforce": increased}, "results": results,
              "metadata": _machine_metadata(real_status)}
    print("\nDIRECTIONAL:", json.dumps(record, indent=2))
    d_lap = results["downforce"]["lap_time_mean_s"] - results["baseline"]["lap_time_mean_s"]
    d_top = results["downforce"]["top_speed_max_kmh"] - results["baseline"]["top_speed_max_kmh"]
    assert d_lap < 0, f"expected lap time to decrease with more Clift, got {d_lap:+.3f} s"
    assert d_top > 0, f"expected top speed to increase with more Clift, got {d_top:+.3f} km/h"


# ------------------------------------------------------------------ user configuration protection and process cleanup
@requires_install
async def test_user_configuration_untouched_and_no_process_left(real_status, tmp_path):
    """Hash of the user's Speed Dreams data directory is identical before and after; no process remains."""
    datadir = _data_dir(real_status)
    assert datadir is not None and datadir.is_dir()
    hashes_before, paths_before = _tree_hash(datadir)
    pids_before = _sd_pids()
    adapter = _adapter(real_status, tmp_path / "runs", datadir)
    config = dict(CLIFT_BASE)
    try:
        resp = await adapter.execute_run(_ctx("protect-1", config))
        assert _outcomes(resp).get("lap_time")
    finally:
        await adapter.shutdown()
        # RealRunner.shutdown terminates any process tree still alive; give the OS a moment to reap
        await asyncio.sleep(2)
    hashes_after, paths_after = _tree_hash(datadir)
    assert hashes_after == hashes_before, "the user's Speed Dreams data directory changed during a run"
    assert paths_after == paths_before, "the path set of the user's Speed Dreams data directory changed"
    assert _sd_pids() <= pids_before, "a Speed Dreams process is still running after shutdown"
