"""Property tests for Migration 16 (design Properties 12, 13 and 14)."""
from __future__ import annotations

import hashlib
import json
import tempfile
from pathlib import Path

from hypothesis import given, settings
from hypothesis import strategies as st
from sqlalchemy import event, text

from db import create_db_engine, current_version
from db.migrations import migrate
from db.migrations.versions import (
    HISTORICAL_TABLES_M16,
    IMPORTED_RELABEL_TEXT,
    MIGRATIONS,
    relabel_imported_payload,
)

M16 = next(m for m in MIGRATIONS if m.version == 16)
_word = st.text(alphabet="ABCDEFGHJKLMNPQRSUVWXYZ0123456789 -", min_size=1, max_size=12)  # never spells imported/telemetry
_OLD_LABELS = ("IMPORTED TELEMETRY", "MIXED (SYNTHETIC + IMPORTED)", "imported telemetry from csv")


def _make_sdk_tables(engine) -> None:
    with engine.begin() as c:
        c.execute(text("CREATE TABLE IF NOT EXISTS experiments (experiment_id VARCHAR(100) PRIMARY KEY, payload_json TEXT)"))
        c.execute(text("CREATE TABLE IF NOT EXISTS runs (run_id VARCHAR(100) PRIMARY KEY, experiment_id VARCHAR(100))"))
        c.execute(text(
            "CREATE TABLE IF NOT EXISTS measurements (measurement_id VARCHAR(100) PRIMARY KEY, experiment_id VARCHAR(100), "
            "run_id VARCHAR(100), payload_json TEXT)"
        ))


def _non_historical_tables(engine) -> list[str]:
    with engine.connect() as c:
        names = [r[0] for r in c.execute(text("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"))]
    return [n for n in names if n not in HISTORICAL_TABLES_M16 and not n.startswith("f1_hist_") and not n.startswith("sqlite_")]


def _row_hashes(engine, table: str) -> dict[str, int]:
    out: dict[str, int] = {}
    with engine.connect() as c:
        for row in c.execute(text(f'SELECT * FROM "{table}"')).fetchall():
            h = hashlib.sha256(repr(tuple(row)).encode()).hexdigest()
            out[h] = out.get(h, 0) + 1
    return out


def _snapshot(engine) -> dict:
    with engine.connect() as c:
        schema = sorted(tuple(r) for r in c.execute(text("SELECT type, name, tbl_name, sql FROM sqlite_master")))
        tables = [r[0] for r in c.execute(text("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"))]
        rows = {t: sorted(map(repr, c.execute(text(f'SELECT * FROM "{t}"')).fetchall())) for t in tables}
    return {"schema": schema, "rows": rows}


def _tables(engine) -> set[str]:
    with engine.connect() as c:
        return {r[0] for r in c.execute(text("SELECT name FROM sqlite_master WHERE type='table'"))}


def _plain_payload(draw) -> str:
    meta = draw(st.dictionaries(st.sampled_from(["lap", "tyre", "note", "label", "provenance"]), _word, max_size=4))
    return json.dumps({"metric": "lap_time", "value": 1.5, "metadata": meta})


@st.composite
def _imported_payload(draw) -> str:
    meta: dict = {"imported": draw(st.sampled_from([True, 1, "true", "True"])), "lap": draw(_word)}
    status = draw(st.sampled_from([None, *_OLD_LABELS, IMPORTED_RELABEL_TEXT, "unknown"]))
    if status is not None:
        meta["provenance_status"] = status
    if draw(st.booleans()):
        meta["label"] = draw(st.sampled_from(_OLD_LABELS))
    if draw(st.booleans()):
        meta["source_label"] = draw(st.sampled_from(_OLD_LABELS))
    return json.dumps({"metric": "lap_time", "value": 2.5, "metadata": meta})


@st.composite
def _plain(draw) -> str:
    return _plain_payload(draw)


@st.composite
def _v15_state(draw):
    absent = draw(st.lists(st.sampled_from(HISTORICAL_TABLES_M16), unique=True, max_size=len(HISTORICAL_TABLES_M16)))
    owners = draw(st.lists(st.tuples(_word, st.sampled_from(["f1-setup-lab", "wattwise-lab"])), unique_by=lambda t: t[0], max_size=4))
    uploads = draw(st.lists(st.text(alphabet="0123456789abcdef", min_size=64, max_size=64), unique=True, max_size=3))
    household = draw(st.booleans())
    plain = draw(st.lists(_plain(), max_size=5))
    imported = draw(st.lists(_imported_payload(), max_size=5))
    return absent, owners, uploads, household, plain, imported


def _build_v15(engine, state) -> None:
    absent, owners, uploads, household, plain, imported = state
    migrate(engine, target=15)
    assert current_version(engine) == 15
    _make_sdk_tables(engine)
    with engine.begin() as c:
        for eid, app in owners:
            c.execute(text("INSERT INTO app_experiment_owner (experiment_id, app, created_at) VALUES (:e, :a, CURRENT_TIMESTAMP)"),
                      {"e": eid, "a": app})
        for h in uploads:
            c.execute(text("INSERT INTO f1_csv_upload (file_hash, original_filename, size_bytes, uploaded_at) "
                           "VALUES (:h, 'a.csv', 1, CURRENT_TIMESTAMP)"), {"h": h})
        if household:
            c.execute(text("INSERT INTO ww_household (id, settings_json, source, updated_at) VALUES (1, '{}', 'x', CURRENT_TIMESTAMP)"))
        c.execute(text("INSERT INTO experiments VALUES ('e1', '{}')"))
        c.execute(text("INSERT INTO runs VALUES ('r1', 'e1')"))
        for i, p in enumerate([*plain, *imported]):
            c.execute(text("INSERT INTO measurements VALUES (:m, 'e1', 'r1', :p)"), {"m": f"m{i}", "p": p})
        for t in HISTORICAL_TABLES_M16:
            if t in absent:
                c.execute(text(f'DROP TABLE "{t}"'))


# Feature: f1-speed-dreams-simulation, Property 12: Migration 16 is idempotent and transactional
@settings(max_examples=40, deadline=None)
@given(_v15_state(), st.data())
def test_migration16_is_idempotent_and_transactional(state, data):
    """**Validates: Requirements 15.7, 15.8, 15.11, 15.12, 16.1, 16.4, 16.5, 16.6**"""
    with tempfile.TemporaryDirectory() as d:
        engine = create_db_engine(Path(d) / "t.db")
        try:
            _build_v15(engine, state)

            # Count the statements one full run issues, then fail exactly one of them in a fresh copy.
            statements: list[str] = []

            def record(conn, cursor, statement, parameters, context, executemany):
                statements.append(statement)

            event.listen(engine, "before_cursor_execute", record)
            migrate(engine, target=16, migrations=[M16])  # only Migration 16's own statements are counted
            event.remove(engine, "before_cursor_execute", record)
            assert current_version(engine) == 16
            assert not _tables(engine) & {*HISTORICAL_TABLES_M16}
            assert not any(t.startswith("f1_hist_") for t in _tables(engine))
            first = _snapshot(engine)

            # Re-run at 16: through migrate, and the apply function itself (all DROPs are IF EXISTS).
            assert migrate(engine) == []
            assert _snapshot(engine) == first
            with engine.begin() as c:
                M16.apply(c)
            assert _snapshot(engine) == first

            # Transactionality: make statement k fail on an identical 15 database.
            k = data.draw(st.integers(min_value=0, max_value=len(statements) - 1))
            engine2 = create_db_engine(Path(d) / "t2.db")
            try:
                _build_v15(engine2, state)
                before2 = _snapshot(engine2)  # applied_at/created_at timestamps differ between the two builds
                seen = {"n": 0}

                def fail_kth(conn, cursor, statement, parameters, context, executemany):
                    if seen["n"] == k:
                        seen["n"] += 1
                        raise RuntimeError(f"injected failure: {statement[:60]}")
                    seen["n"] += 1

                event.listen(engine2, "before_cursor_execute", fail_kth)
                failed = False
                try:
                    migrate(engine2, target=16, migrations=[M16])
                except Exception as exc:  # MigrationError
                    failed = True
                    assert "migration 16" in str(exc) and "rolled back" in str(exc) and "injected failure" in str(exc)
                finally:
                    event.remove(engine2, "before_cursor_execute", fail_kth)
                assert failed
                assert current_version(engine2) == 15
                assert _snapshot(engine2) == before2
            finally:
                engine2.dispose()
        finally:
            engine.dispose()


# Feature: f1-speed-dreams-simulation, Property 13: Migration 16 preserves every non-historical row
@settings(max_examples=40, deadline=None)
@given(_v15_state())
def test_migration16_preserves_every_non_historical_row(state):
    """**Validates: Requirements 16.7, 16.8**"""
    with tempfile.TemporaryDirectory() as d:
        engine = create_db_engine(Path(d) / "t.db")
        try:
            _build_v15(engine, state)
            tables = _non_historical_tables(engine)
            assert {"app_experiment_owner", "ww_household", "experiments", "runs", "measurements"} <= set(tables)
            hashes = {t: _row_hashes(engine, t) for t in tables if t not in ("measurements", "app_schema_version")}
            with engine.connect() as c:
                before_meas = {r[0]: tuple(r) for r in c.execute(text("SELECT measurement_id, experiment_id, run_id, payload_json FROM measurements"))}
            n_before = len(before_meas)

            migrate(engine, target=16)

            assert _non_historical_tables(engine) == tables
            for t in tables:
                if t not in ("measurements", "app_schema_version"):
                    assert _row_hashes(engine, t) == hashes[t], t
            with engine.connect() as c:
                after_meas = {r[0]: tuple(r) for r in c.execute(text("SELECT measurement_id, experiment_id, run_id, payload_json FROM measurements"))}
                assert c.execute(text("SELECT COUNT(*) FROM runs")).scalar_one() == 1
                assert c.execute(text("SELECT COUNT(*) FROM experiments")).scalar_one() == 1
            assert len(after_meas) == n_before  # no measurement deleted
            for mid, row in before_meas.items():
                new_payload = relabel_imported_payload(row[3])
                if new_payload is None:  # not imported: the whole row hash must be identical
                    assert hashlib.sha256(repr(after_meas[mid]).encode()).digest() == hashlib.sha256(repr(row).encode()).digest()
                else:  # only the payload text may differ
                    assert after_meas[mid][:3] == row[:3]
        finally:
            engine.dispose()


# Feature: f1-speed-dreams-simulation, Property 14: Imported-CSV provenance relabelling is total and idempotent
@settings(max_examples=60, deadline=None)
@given(st.lists(_imported_payload(), min_size=1, max_size=6), st.lists(_plain(), max_size=3))
def test_imported_provenance_relabelling_is_total_and_idempotent(imported, plain):
    """**Validates: Requirements 16.9**"""
    with tempfile.TemporaryDirectory() as d:
        engine = create_db_engine(Path(d) / "t.db")
        try:
            _build_v15(engine, ([], [], [], False, plain, imported))
            migrate(engine, target=16)
            with engine.connect() as c:
                rows = c.execute(text("SELECT measurement_id, payload_json FROM measurements ORDER BY rowid")).fetchall()
            originals = [*plain, *imported]
            assert len(rows) == len(originals)
            for (mid, payload), original in zip(rows, originals):
                meta = json.loads(payload)["metadata"]
                old_meta = json.loads(original)["metadata"]
                if old_meta.get("imported"):
                    assert meta["provenance_status"] == IMPORTED_RELABEL_TEXT
                    for key in ("provenance_status", "provenance", "source_label", "label"):
                        if key in meta:
                            assert "telemetry" not in str(meta[key]).lower()
                    # only provenance markers changed
                    others = {k: v for k, v in old_meta.items() if k not in ("provenance_status", "provenance", "source_label", "label")}
                    assert {k: v for k, v in meta.items() if k not in ("provenance_status", "provenance", "source_label", "label")} == others
                else:
                    assert payload == original
                assert relabel_imported_payload(payload) is None  # idempotent step
            before = _snapshot(engine)
            with engine.begin() as c:
                M16.apply(c)
            assert _snapshot(engine) == before
        finally:
            engine.dispose()
