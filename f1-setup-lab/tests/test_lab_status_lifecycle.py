"""LabService status caching, startup probe, shutdown and recovery (Requirements 9.2, 9.3, 10.4, 10.5, 7.5)."""

from __future__ import annotations

import os
import time

import pytest

from f1lab.services.lab import LabService


def _script(path, body):
    path.write_text(f"#!/bin/sh\n{body}\n")
    os.chmod(path, 0o755)
    return path


def _datadir(tmp_path):
    d = tmp_path / "data"
    (d / "cars" / "models" / "car1").mkdir(parents=True)
    (d / "cars" / "models" / "car1" / "car1.xml").write_text("<x/>")
    return d


@pytest.mark.asyncio
async def test_startup_caches_status_and_check_refreshes(tmp_path, monkeypatch):
    monkeypatch.delenv("SPEED_DREAMS_BIN", raising=False)
    exe = _script(tmp_path / "sd", 'echo "Speed Dreams v2.4.2"')
    lab = LabService(str(tmp_path / "t.db"), speed_dreams_executable=str(exe), speed_dreams_datadir=_datadir(tmp_path))
    assert lab.cached_simulator_status() is None
    t0 = time.monotonic()
    await lab.startup()
    assert time.monotonic() - t0 < 6
    first = lab.cached_simulator_status()
    assert first is not None and first.installed and first.version == "2.4.2"
    again = await lab.check_simulator_status()
    assert again.checked_at >= first.checked_at and lab.cached_simulator_status() is again
    await lab.shutdown()


@pytest.mark.asyncio
async def test_startup_with_missing_simulator_still_succeeds(tmp_path, monkeypatch):
    monkeypatch.delenv("SPEED_DREAMS_BIN", raising=False)
    lab = LabService(str(tmp_path / "t.db"), speed_dreams_executable=str(tmp_path / "nope"))
    assert await lab.startup() == []
    assert lab.cached_simulator_status().reason == "executable missing"
    await lab.shutdown()
