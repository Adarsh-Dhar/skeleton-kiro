"""SimulatorStatusProbe: reasons in order, empty lists on failure, timeout keeps the last success."""
from __future__ import annotations

import os
import stat
from pathlib import Path

import pytest

from f1lab.adapters.speed_dreams.status import SimulatorStatusProbe


@pytest.fixture(autouse=True)
def _no_env(monkeypatch):
    monkeypatch.delenv("SPEED_DREAMS_BIN", raising=False)


def _script(path: Path, body: str) -> Path:
    path.write_text("#!/bin/sh\n" + body + "\n")
    path.chmod(path.stat().st_mode | stat.S_IXUSR)
    return path


def _datadir(root: Path) -> Path:
    d = root / "data"
    car = d / "cars" / "models" / "sc-cavallo-360"
    car.mkdir(parents=True)
    (car / "sc-cavallo-360.xml").write_text("<x/>")
    (d / "cars" / "models" / "broken-car").mkdir()  # no Setup_File: the simulator ignores it
    (d / "tracks" / "road" / "jarama").mkdir(parents=True)
    (d / "drivers" / "simplix").mkdir(parents=True)
    (d / "drivers" / "simplix" / "simplix.xml").write_text("<x/>")
    (d / "drivers" / "human").mkdir()
    return d


def test_success_lists_cars_tracks_drivers(tmp_path):
    exe = _script(tmp_path / "sd", 'echo "Speed Dreams v2.4.2"')
    st = SimulatorStatusProbe(exe, datadir=_datadir(tmp_path)).check()
    assert st.installed and st.reason is None and st.version == "2.4.2"
    assert st.executable_path == str(exe)
    assert (st.cars, st.tracks, st.ai_drivers) == (["sc-cavallo-360"], ["jarama"], ["simplix"])
    assert st.checked_at.utcoffset() is not None and "+" in st.checked_at_iso or "-" in st.checked_at_iso[10:]


def test_data_only_driver_dirs_are_not_listed(tmp_path):
    """A drivers/ subdirectory without a compiled <module>.so cannot race ("No competitor")."""
    prefix = tmp_path / "prefix"
    data = prefix / "share" / "games" / "speed-dreams-2"
    car = data / "cars" / "models" / "sc-cavallo-360"
    car.mkdir(parents=True)
    (car / "sc-cavallo-360.xml").write_text("<x/>")
    (data / "tracks" / "road" / "jarama").mkdir(parents=True)
    for mod in ("simplix", "urbanski"):
        (data / "drivers" / mod).mkdir(parents=True)
    modules = prefix / "lib" / "games" / "speed-dreams-2" / "drivers"
    (modules / "simplix").mkdir(parents=True)
    (modules / "simplix" / "simplix.so").write_text("")
    (modules / "urbanski").mkdir(parents=True)  # data dir exists but no urbanski.so
    exe = _script(tmp_path / "sd", 'echo "Speed Dreams v2.4.2"')
    st = SimulatorStatusProbe(exe, datadir=data).check()
    assert st.ai_drivers == ["simplix"]


def test_env_var_wins_over_settings(tmp_path, monkeypatch):
    exe = _script(tmp_path / "sd", 'echo "Speed Dreams v2.4.2"')
    monkeypatch.setenv("SPEED_DREAMS_BIN", str(exe))
    st = SimulatorStatusProbe(tmp_path / "nope", datadir=_datadir(tmp_path)).check()
    assert st.installed


def test_reason_order_and_empty_lists(tmp_path):
    data = _datadir(tmp_path)
    st = SimulatorStatusProbe(tmp_path / "missing", datadir=data).check()
    assert (st.installed, st.reason, st.cars, st.tracks, st.ai_drivers) == (False, "executable missing", [], [], [])

    plain = tmp_path / "plain"
    plain.write_text("x")
    os.chmod(plain, 0o644)
    assert SimulatorStatusProbe(plain, datadir=data).check().reason == "not executable"

    old = _script(tmp_path / "old", 'echo "Speed Dreams v1.0"')
    st = SimulatorStatusProbe(old, datadir=data).check()
    assert st.reason == "version unsupported" and st.version == "1.0" and st.cars == []

    ok = _script(tmp_path / "ok", 'echo "Speed Dreams v2.4.2"')
    st = SimulatorStatusProbe(ok, datadir=tmp_path / "nodata").check()
    assert st.reason == "data directory missing" and st.cars == []

    # all four conditions at once: the first reason wins
    assert SimulatorStatusProbe(tmp_path / "missing", datadir=tmp_path / "nodata").check().reason == "executable missing"


def test_timeout_keeps_previous_success(tmp_path):
    data = _datadir(tmp_path)
    exe = _script(tmp_path / "sd", 'if [ -f "$0.slow" ]; then sleep 5; fi\necho "Speed Dreams v2.4.2"')
    probe = SimulatorStatusProbe(exe, datadir=data)
    first = probe.check()
    assert first.installed
    (tmp_path / "sd.slow").write_text("")
    st = probe.check(timeout_s=0.3)
    assert st.reason == "check timed out"
    assert st.installed and st.version == "2.4.2" and st.cars == ["sc-cavallo-360"]
    assert st.checked_at >= first.checked_at
    assert probe.last_success is first


def test_timeout_without_previous_success(tmp_path):
    exe = _script(tmp_path / "sd", "sleep 5")
    st = SimulatorStatusProbe(exe, datadir=_datadir(tmp_path)).check(timeout_s=0.3)
    assert st.reason == "check timed out" and not st.installed and st.cars == []
