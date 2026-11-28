"""Provenance of Setup Engineering experiments: every experiment is labelled synthetic and carries the synthetic notice."""
import csv
import io

from conftest import wait_done

import pytest
import f1lab.provenance as prov
from f1lab.provenance import SYNTHETIC_NOTICE, guard_synthetic

SYNTH = "SYNTHETIC"


def _rows(text):
    return list(csv.DictReader(io.StringIO(text)))


def test_provenance_follows_only_the_completed_runs(make_experiment, client):
    d = make_experiment(design={"method": "ofat", "replicates": 1})
    eid = d["id"]
    # nothing completed yet: the mode decides
    d0 = client.get(f"/api/experiments/{eid}").json()
    assert d0["source_label"] == SYNTH and d0["source_counts"] == {"synthetic": 0} and d0["notice"] == SYNTHETIC_NOTICE
    assert {r["source_label"] for r in d0["runs"]} == {SYNTH}
    client.post(f"/api/experiments/{eid}/execute")
    d1 = wait_done(client, eid)
    d1 = client.get(f"/api/experiments/{eid}").json()
    assert d1["source_label"] == SYNTH and d1["source_counts"] == {"synthetic": d1["counts"]["completed"]}
    assert d1["synthetic_notice"] == SYNTHETIC_NOTICE
    html = client.get(f"/api/experiments/{eid}/report.html").text
    assert "SYNTHETIC DATA" in html
    runs = client.get(f"/api/experiments/{eid}/export/runs.csv")
    assert runs.headers["x-data-notice"].startswith("SYNTHETIC DATA")
    assert {r["source"] for r in _rows(runs.text)} == {SYNTH}
    assert "source" in _rows(client.get(f"/api/experiments/{eid}/export/measurements.csv").text)[0]


def test_synthetic_experiment_exports_say_synthetic(run_experiment, client):
    d = run_experiment(design={"method": "ofat", "replicates": 1})
    assert d["source_label"] == SYNTH and "imported" not in d["source_counts"]
    assert {r["source"] for r in _rows(client.get(f"/api/experiments/{d['id']}/export/runs.csv").text)} == {SYNTH}
    assert {r["source"] for r in _rows(client.get(f"/api/experiments/{d['id']}/export/effects.csv").text)} == {SYNTH}
    html = client.get(f"/api/experiments/{d['id']}/report.html").text
    assert "SYNTHETIC DATA" in html and "Imported measurements" not in html


def test_exactly_two_labels_and_modes():
    labels = {k: v for k, v in vars(prov).items() if k.startswith("LABEL_")}
    assert labels == {"LABEL_SYNTHETIC": "SYNTHETIC", "LABEL_SPEED_DREAMS": "SPEED DREAMS SIMULATION"}
    assert prov.MODES == ("synthetic", "speed_dreams")
    assert prov.LABELS == {"synthetic": "SYNTHETIC", "speed_dreams": "SPEED DREAMS SIMULATION"}
    assert not hasattr(prov, "LABEL_IMPORTED") and not hasattr(prov, "LABEL_MIXED")


def test_guard_synthetic_behaviour():
    assert guard_synthetic("synthetic", True) is True
    assert guard_synthetic("speed_dreams", True) is True
    assert guard_synthetic("speed_dreams", False) is False
    with pytest.raises(ValueError, match="synthetic"):
        guard_synthetic("synthetic", False)
    for bad in ("imported", "", None):
        with pytest.raises(ValueError, match="unknown data mode"):
            guard_synthetic(bad, True)
