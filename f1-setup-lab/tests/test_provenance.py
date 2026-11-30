"""Provenance of Setup Engineering experiments: every experiment is labelled with its simulation source.

Speed Dreams is the only production source; the synthetic label remains only for historical records.
"""
import csv
import io

from conftest import wait_done

from f1lab.provenance import LABEL_SPEED_DREAMS, SPEED_DREAMS_NOTICE, notice_for

SD_LABEL = LABEL_SPEED_DREAMS


def _rows(text):
    return list(csv.DictReader(io.StringIO(text)))


def test_provenance_follows_the_experiment_mode(make_experiment, client):
    d = make_experiment()
    eid = d["id"]
    # nothing completed yet: the mode decides
    d0 = client.get(f"/api/experiments/{eid}").json()
    assert d0["source_label"] == SD_LABEL and d0["notice"] == SPEED_DREAMS_NOTICE
    assert {r["source_label"] for r in d0["runs"]} == {SD_LABEL}
    client.post(f"/api/experiments/{eid}/execute")
    wait_done(client, eid)
    d1 = client.get(f"/api/experiments/{eid}").json()
    assert d1["source_label"] == SD_LABEL and d1["source_counts"] == {"speed_dreams": d1["counts"]["completed"]}
    assert d1["synthetic_notice"] == SPEED_DREAMS_NOTICE
    html = client.get(f"/api/experiments/{eid}/report.html").text
    assert "SIMULATION" in html
    runs = client.get(f"/api/experiments/{eid}/export/runs.csv")
    assert runs.headers["x-data-notice"].startswith("SIMULATED DATA")
    assert {r["source"] for r in _rows(runs.text)} == {SD_LABEL}
    assert "source" in _rows(client.get(f"/api/experiments/{eid}/export/measurements.csv").text)[0]


def test_speed_dreams_experiment_exports_say_speed_dreams(run_experiment, client):
    d = run_experiment()
    assert d["source_label"] == SD_LABEL and "imported" not in d["source_counts"]
    assert {r["source"] for r in _rows(client.get(f"/api/experiments/{d['id']}/export/runs.csv").text)} == {SD_LABEL}
    assert {r["source"] for r in _rows(client.get(f"/api/experiments/{d['id']}/export/effects.csv").text)} == {SD_LABEL}
    html = client.get(f"/api/experiments/{d['id']}/report.html").text
    assert "simulation" in html


def test_labels_cover_production_and_historical_modes():
    import f1lab.provenance as prov

    assert prov.LABEL_SPEED_DREAMS == "SIMULATION"
    # the synthetic entries remain so historical experiments keep their original labels
    assert prov.LABELS["synthetic"] == "SYNTHETIC" and prov.LABELS["speed_dreams"] == "SIMULATION"
    assert notice_for("speed_dreams") is prov.SPEED_DREAMS_NOTICE
    assert notice_for("synthetic") is prov.SYNTHETIC_NOTICE
    with __import__("pytest").raises(ValueError, match="unknown data mode"):
        notice_for("imported")
