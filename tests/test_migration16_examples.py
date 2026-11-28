"""Migration 16 example tests: removal of the Historical_Tables with a backup first, in one transaction.

Covers a fresh database, an upgrade from 15 with a real row in every Historical_Table, an upgrade with WATTWISE data, the
backup, a re-run at 16, tables already absent, a backup failure, a mid-migration failure, and /api/health of both apps.
(Property tests of the same migration live in their own file.)
"""
from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from pathlib import Path

import pytest

from db import create_db_engine, current_version, latest_version
from db.backup import backup_hook
from db.migrations import MigrationError, migrate
from db.migrations.versions import HISTORICAL_TABLES_M16, IMPORTED_RELABEL_TEXT

BACKUP_NAME = "trialforge.before-migration-16.db"
STAMP = re.compile(r"^\d{8}T\d{6}Z$")
F1_APP, WW_APP = "f1-setup-lab", "wattwise-lab"


# ----------------------------------------------------------------------------------------------- helpers
def _tables(path: Path) -> set[str]:
    c = sqlite3.connect(f"{Path(path).resolve().as_uri()}?mode=ro", uri=True)
    try:
        return {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    finally:
        c.close()


def _counts(path: Path) -> dict[str, int]:
    c = sqlite3.connect(f"{Path(path).resolve().as_uri()}?mode=ro", uri=True)
    try:
        names = [r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]
        return {n: c.execute(f'SELECT COUNT(*) FROM "{n}"').fetchone()[0] for n in names}
    finally:
        c.close()


def _row_hashes(path: Path, table: str) -> list[str]:
    c = sqlite3.connect(f"{Path(path).resolve().as_uri()}?mode=ro", uri=True)
    try:
        rows = c.execute(f'SELECT * FROM "{table}"').fetchall()
    finally:
        c.close()
    return sorted(hashlib.sha256(json.dumps(r, default=repr).encode()).hexdigest() for r in rows)


def _all_hashes(path: Path, exclude: set[str]) -> dict[str, list[str]]:
    return {t: _row_hashes(path, t) for t in sorted(_tables(path) - exclude)}


def _version(path: Path) -> int:
    c = sqlite3.connect(f"{Path(path).resolve().as_uri()}?mode=ro", uri=True)
    try:
        return c.execute("SELECT COALESCE(MAX(version), 0) FROM app_schema_version").fetchone()[0]
    finally:
        c.close()


def _backups(db: Path) -> list[Path]:
    return sorted((db.parent / "backups").glob(f"*/{BACKUP_NAME}"))


def _fill(conn: sqlite3.Connection, table: str, n: int = 2) -> None:
    """Insert ``n`` rows with a value for every column, chosen from the column type (foreign keys are off on this connection)."""
    cols = conn.execute(f'PRAGMA table_info("{table}")').fetchall()
    for i in range(1, n + 1):
        values = []
        for _cid, name, ctype, _nn, _dflt, _pk in cols:
            t = (ctype or "").upper()
            if name == "session_id":
                values.append(f"sess-{i}")
            elif name.endswith("_json"):
                values.append("{}")
            elif "INT" in t or "BOOL" in t:
                values.append(i)
            elif any(k in t for k in ("FLOAT", "REAL", "NUM", "DOUBLE")):
                values.append(i + 0.5)
            elif "DATE" in t or "TIME" in t:
                values.append("2026-01-01 00:00:00")
            else:
                values.append(f"{table}.{name}.{i}")
        conn.execute(f'INSERT INTO "{table}" VALUES ({",".join("?" * len(cols))})', values)


def _imported_payload() -> str:
    return json.dumps({"value": 1.0, "metadata": {"imported": True, "provenance_status": "IMPORTED TELEMETRY", "source_label": "telemetry csv"}})


def _plain_payload() -> str:
    return json.dumps({"value": 2.0, "metadata": {"provenance_status": "SYNTHETIC"}})


def _seed_sdk(conn: sqlite3.Connection, imported: bool = True) -> None:
    """SDK tables with one F1 experiment (with runs and measurements) and one WATTWISE experiment."""
    conn.execute("CREATE TABLE experiments (experiment_id VARCHAR(100) PRIMARY KEY, name VARCHAR(300))")
    conn.execute("CREATE TABLE runs (run_id VARCHAR(100) PRIMARY KEY, experiment_id VARCHAR(100) REFERENCES experiments(experiment_id))")
    conn.execute("CREATE TABLE measurements (measurement_id INTEGER PRIMARY KEY, experiment_id VARCHAR(100), run_id VARCHAR(100), payload_json TEXT)")
    for eid, app in (("f1-exp", F1_APP), ("ww-exp", WW_APP)):
        conn.execute("INSERT INTO experiments VALUES (?, 'x')", (eid,))
        conn.execute("INSERT INTO app_experiment_owner (experiment_id, app, created_at) VALUES (?, ?, CURRENT_TIMESTAMP)", (eid, app))
        for i in range(3):
            conn.execute("INSERT INTO runs VALUES (?, ?)", (f"{eid}-r{i}", eid))
            payload = _imported_payload() if (imported and eid == "f1-exp" and i == 0) else _plain_payload()
            conn.execute("INSERT INTO measurements (experiment_id, run_id, payload_json) VALUES (?, ?, ?)", (eid, f"{eid}-r{i}", payload))


def _build_v15(path: Path, *, wattwise: bool = True, imported: bool = True, sdk: bool = True) -> Path:
    """A database at version 15 with at least one row in each Historical_Table, SDK rows and (optionally) WATTWISE rows."""
    e = create_db_engine(str(path))
    migrate(e, target=15)
    e.dispose()
    c = sqlite3.connect(str(path))  # foreign keys are off by default on a plain connection
    try:
        for t in HISTORICAL_TABLES_M16:
            _fill(c, t)
        if wattwise:
            for (t,) in c.execute("SELECT name FROM sqlite_master WHERE type='table' AND name LIKE 'ww\\_%' ESCAPE '\\'").fetchall():
                _fill(c, t)
        if sdk:
            _seed_sdk(c, imported)
        c.commit()
        c.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    finally:
        c.close()
    assert _version(path) == 15
    return path


def _upgrade(path: Path):
    e = create_db_engine(str(path))
    try:
        return migrate(e, before_apply=backup_hook)
    finally:
        e.dispose()


@pytest.fixture
def db(tmp_path) -> Path:
    return tmp_path / "trialforge.db"


# ----------------------------------------------------------------------------------------------- fresh database
def test_fresh_database_migrates_0_to_16_without_historical_tables_or_backup(db):
    e = create_db_engine(str(db))
    try:
        applied = migrate(e, before_apply=backup_hook)
        assert [a.version for a in applied] == list(range(1, 17))
        assert current_version(e) == 16 == latest_version()
    finally:
        e.dispose()
    assert not set(HISTORICAL_TABLES_M16) & _tables(db)
    assert not any(t.startswith("f1_hist_") for t in _tables(db))
    # the file exists once version 15 is reached, so the hook backs up that still-empty version 15 schema before migration 16
    for backup in _backups(db):
        assert _version(backup) == 15 and sum(_counts(backup).values()) == len(range(1, 16))  # only the 15 version rows


# ----------------------------------------------------------------------------------------------- upgrade from 15
def test_upgrade_from_15_drops_every_historical_table_and_keeps_every_other_row(db):
    _build_v15(db)
    before = _counts(db)
    assert all(before[t] >= 1 for t in HISTORICAL_TABLES_M16)  # real rows in every Historical_Table
    hashes = _all_hashes(db, set(HISTORICAL_TABLES_M16) | {"app_schema_version", "measurements"})

    applied = _upgrade(db)

    assert [a.version for a in applied] == [16]
    assert _version(db) == 16
    after = _counts(db)
    assert not set(HISTORICAL_TABLES_M16) & set(after)
    for t, n in before.items():
        if t not in HISTORICAL_TABLES_M16 and t != "app_schema_version":
            assert after[t] == n, t
    assert _all_hashes(db, {"app_schema_version", "measurements"}) == hashes  # identical SHA-256 per row, SDK, ww_* and owner table
    # F1 experiment and measurement row counts are equal; runs are not deleted
    assert after["experiments"] == before["experiments"] and after["measurements"] == before["measurements"] and after["runs"] == before["runs"]
    c = sqlite3.connect(str(db))
    try:
        assert c.execute("SELECT COUNT(*) FROM app_experiment_owner WHERE app = ?", (F1_APP,)).fetchone()[0] == 1
        assert c.execute("SELECT COUNT(*) FROM measurements WHERE experiment_id = 'f1-exp'").fetchone()[0] == 3
    finally:
        c.close()


def test_imported_csv_measurements_are_relabelled_and_others_stay_byte_identical(db):
    _build_v15(db)
    plain_before = [h for h in _row_hashes(db, "measurements")]
    _upgrade(db)
    c = sqlite3.connect(str(db))
    try:
        payloads = [json.loads(p) for (p,) in c.execute("SELECT payload_json FROM measurements WHERE experiment_id = 'f1-exp' ORDER BY measurement_id")]
        raw = " ".join(p for (p,) in c.execute("SELECT payload_json FROM measurements"))
    finally:
        c.close()
    assert payloads[0]["metadata"]["provenance_status"] == IMPORTED_RELABEL_TEXT
    assert payloads[0]["metadata"]["source_label"] == IMPORTED_RELABEL_TEXT
    assert payloads[0]["value"] == 1.0
    assert "telemetry" not in raw.lower()
    # exactly the one imported row changed
    assert len(set(plain_before) - set(_row_hashes(db, "measurements"))) == 1


def test_upgrade_with_wattwise_data_leaves_every_ww_row_identical(db):
    _build_v15(db, wattwise=True)
    ww = [t for t in _tables(db) if t.startswith("ww_")]
    assert ww and all(_counts(db)[t] >= 1 for t in ww)
    before = {t: _row_hashes(db, t) for t in ww}
    _upgrade(db)
    assert {t: _row_hashes(db, t) for t in ww} == before


# ----------------------------------------------------------------------------------------------- backup
def test_backup_is_taken_before_the_migration_and_matches_the_source(db):
    _build_v15(db)
    source_counts = _counts(db)
    source_hashes = _all_hashes(db, set())
    _upgrade(db)
    found = _backups(db)
    assert len(found) == 1
    assert found[0].parent.parent == db.parent / "backups" and STAMP.match(found[0].parent.name)
    assert _counts(found[0]) == source_counts  # same row count for every table, Historical_Tables included
    assert _all_hashes(found[0], set()) == source_hashes
    assert _version(found[0]) == 15
    assert set(HISTORICAL_TABLES_M16) <= _tables(found[0])


# ----------------------------------------------------------------------------------------------- re-run at 16
def test_rerun_at_16_changes_nothing_and_creates_no_backup(db):
    _build_v15(db)
    _upgrade(db)
    snapshot = (_counts(db), _all_hashes(db, set()), _backups(db))
    assert _upgrade(db) == []
    assert (_counts(db), _all_hashes(db, set()), _backups(db)) == snapshot
    assert len(snapshot[2]) == 1


# ----------------------------------------------------------------------------------------------- tables already absent
def test_some_historical_tables_already_absent_are_skipped_without_error(db):
    _build_v15(db)
    c = sqlite3.connect(str(db))
    try:
        for t in ("f1_hist_telemetry", "f1_csv_upload", "f1_hist_weather"):
            c.execute(f'DROP TABLE "{t}"')
        c.commit()
    finally:
        c.close()
    assert [a.version for a in _upgrade(db)] == [16]
    assert _version(db) == 16
    assert not any(t.startswith("f1_hist_") for t in _tables(db)) and not {"f1_csv_upload", "f1_import_job"} & _tables(db)


# ----------------------------------------------------------------------------------------------- failures
def test_backup_failure_aborts_before_any_statement_and_leaves_version_15(db):
    _build_v15(db)
    (db.parent / "backups").write_bytes(b"not a directory")  # the backup directory cannot be created
    e = create_db_engine(str(db))
    try:
        with pytest.raises(MigrationError) as info:
            migrate(e, before_apply=backup_hook)
    finally:
        e.dispose()
    assert "backup" in str(info.value).lower() and "16" in str(info.value)
    assert _version(db) == 15
    assert set(HISTORICAL_TABLES_M16) <= _tables(db)
    assert all(n >= 1 for t, n in _counts(db).items() if t in HISTORICAL_TABLES_M16)
    assert (db.parent / "backups").is_file() and _backups(db) == []  # nothing that looks like a backup


def test_failed_backup_copy_leaves_no_complete_looking_file(db, monkeypatch):
    _build_v15(db)
    import db.backup as backup_mod

    def boom(self, target):
        target.execute("CREATE TABLE half (x)")
        raise sqlite3.OperationalError("disk full")

    class Proxy:
        def __init__(self, c):
            self._c = c

        def backup(self, target):
            return boom(self, target)

        def __getattr__(self, n):
            return getattr(self._c, n)

    real = backup_mod._ro_connect
    monkeypatch.setattr(backup_mod, "_ro_connect", lambda f: Proxy(real(f)))
    e = create_db_engine(str(db))
    try:
        with pytest.raises(MigrationError, match="disk full"):
            migrate(e, before_apply=backup_hook)
    finally:
        e.dispose()
    assert _version(db) == 15
    assert list((db.parent / "backups").glob("*/*")) == []  # neither the .db nor a leftover .tmp
    assert set(HISTORICAL_TABLES_M16) <= _tables(db)


def test_mid_migration_failure_rolls_back_to_15_and_names_the_failing_statement(db):
    _build_v15(db)
    c = sqlite3.connect(str(db))
    try:
        # a non-historical table that references f1_csv_upload makes "DROP TABLE f1_csv_upload" fail (foreign_keys is ON in the engine),
        # after the relabel and the earlier drops have already run in the same transaction
        c.execute("CREATE TABLE blocker (id INTEGER PRIMARY KEY, upload VARCHAR(64) REFERENCES f1_csv_upload(file_hash))")
        c.execute("INSERT INTO blocker (upload) SELECT file_hash FROM f1_csv_upload LIMIT 1")
        c.commit()
        c.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    finally:
        c.close()
    counts, hashes = _counts(db), _all_hashes(db, set())

    e = create_db_engine(str(db))
    try:
        with pytest.raises(MigrationError) as info:
            migrate(e, before_apply=backup_hook)
    finally:
        e.dispose()

    message = str(info.value)
    assert "migration 16" in message and "rolled back" in message
    assert 'DROP TABLE IF EXISTS "f1_csv_upload"' in message  # names the failing statement
    assert _version(db) == 15
    assert _counts(db) == counts
    assert _all_hashes(db, set()) == hashes  # relabel and earlier drops were undone, every row unchanged
    assert len(_backups(db)) == 1  # the backup was taken before the failed attempt


# ----------------------------------------------------------------------------------------------- /api/health
def test_both_apps_answer_health_200_on_a_version_16_database(db):
    from f1lab.api.app import create_app as create_f1_app
    from fastapi.testclient import TestClient
    from wattwise.api.app import create_app as create_ww_app

    _build_v15(db, sdk=False)  # the apps create the SDK tables themselves
    _upgrade(db)
    assert _version(db) == 16
    for factory, app_name in ((create_f1_app, F1_APP), (create_ww_app, WW_APP)):
        with TestClient(factory(str(db))) as client:
            r = client.get("/api/health")
            assert r.status_code == 200, r.text
            assert r.json()["status"] == "ok"
            if app_name == WW_APP:
                assert r.json()["app"] == WW_APP
    assert _version(db) == 16
