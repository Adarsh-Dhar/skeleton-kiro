"""The ordered migration list. Append only; never edit or reorder a released migration."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from sqlalchemy import Connection

from db.base import Base
from db.migrations.game_data import GAME_TABLES, SDK_EXPERIMENT_TABLES, create_game_tables, remove_game_data


@dataclass(frozen=True)
class Migration:
    version: int
    name: str
    apply: Callable[[Connection], None]


def create_tables(conn: Connection, *names: str) -> None:
    """Create the named model tables (and their indexes) if missing."""
    import db.models  # noqa: F401  (registers every table on Base.metadata)

    for name in names:
        try:
            Base.metadata.tables[name].create(conn, checkfirst=True)
        except Exception as exc:
            raise RuntimeError(f"creating table {name} failed: {exc}") from exc


def _run_ddl(conn: Connection, statements: tuple[str, ...]) -> None:
    """Run literal DDL statements (frozen: independent of the current models)."""
    for statement in statements:
        conn.exec_driver_sql(statement)


def _m001_owner(conn: Connection) -> None:
    create_tables(conn, "app_experiment_owner")


# Frozen DDL of migration 2 (written from db/tests/fixtures/schema_0_to_15.json). f1_hist_session is created with the four columns
# migration 15 adds, in their final order, so the stored table text equals the recorded snapshot; migration 15 adds them only if missing.
_M002_DDL = (
        "CREATE TABLE IF NOT EXISTS f1_hist_session (\n"
        "\tsession_id VARCHAR(200) NOT NULL, \n"
        "\tstatus VARCHAR(20) NOT NULL, \n"
        "\tprovider VARCHAR(40) NOT NULL, \n"
        "\tyear INTEGER, \n"
        "\tevent VARCHAR(200), \n"
        "\tsession_type VARCHAR(10), \n"
        "\tmanifest_json TEXT NOT NULL, \n"
        "\timported_at DATETIME NOT NULL, \n"
        "\tmetadata_json TEXT, \n"
        "\tsource_type VARCHAR(40), \n"
        "\tverification VARCHAR(20), \n"
        "\tfile_hash VARCHAR(64), \n"
        "\tCONSTRAINT pk_f1_hist_session PRIMARY KEY (session_id)\n"
        ")",
        "CREATE INDEX IF NOT EXISTS ix_f1_hist_session_status ON f1_hist_session (status)",
        "CREATE INDEX IF NOT EXISTS ix_f1_hist_session_file_hash ON f1_hist_session (file_hash)",  # the model created it here, so versions 2-14 keep it
        "CREATE TABLE IF NOT EXISTS f1_hist_frame (\n"
        "\tsession_id VARCHAR(200) NOT NULL, \n"
        "\tkind VARCHAR(20) NOT NULL, \n"
        "\tdriver VARCHAR(20) NOT NULL, \n"
        "\tcolumns_json TEXT NOT NULL, \n"
        "\trows INTEGER NOT NULL, \n"
        "\tCONSTRAINT pk_f1_hist_frame PRIMARY KEY (session_id, kind, driver), \n"
        "\tCONSTRAINT fk_f1_hist_frame_session_id_f1_hist_session FOREIGN KEY(session_id) REFERENCES f1_hist_session (session_id) ON DELETE CASCADE\n"
        ")",
        "CREATE TABLE IF NOT EXISTS f1_hist_lap (\n"
        "\tsession_id VARCHAR(200) NOT NULL, \n"
        "\trow_idx INTEGER NOT NULL, \n"
        "\textra_json TEXT, \n"
        "\tdriver VARCHAR, \n"
        "\tdriver_number INTEGER, \n"
        "\tteam VARCHAR, \n"
        "\tlap_number INTEGER, \n"
        "\tstint INTEGER, \n"
        "\tlap_time_s FLOAT, \n"
        "\tsector_1_s FLOAT, \n"
        "\tsector_2_s FLOAT, \n"
        "\tsector_3_s FLOAT, \n"
        "\tsector_4_s FLOAT, \n"
        "\tcompound VARCHAR, \n"
        "\ttyre_life INTEGER, \n"
        "\tis_personal_best BOOLEAN, \n"
        "\tis_deleted BOOLEAN, \n"
        "\tis_accurate BOOLEAN, \n"
        "\tdeleted_reason VARCHAR, \n"
        "\tis_valid BOOLEAN, \n"
        "\tpits BOOLEAN, \n"
        "\tCONSTRAINT pk_f1_hist_lap PRIMARY KEY (session_id, row_idx), \n"
        "\tCONSTRAINT fk_f1_hist_lap_session_id_f1_hist_session FOREIGN KEY(session_id) REFERENCES f1_hist_session (session_id) ON DELETE CASCADE\n"
        ")",
        "CREATE TABLE IF NOT EXISTS f1_hist_weather (\n"
        "\tsession_id VARCHAR(200) NOT NULL, \n"
        "\trow_idx INTEGER NOT NULL, \n"
        "\textra_json TEXT, \n"
        "\ttime_s FLOAT, \n"
        "\tair_temp_c FLOAT, \n"
        "\ttrack_temp_c FLOAT, \n"
        "\thumidity_pct FLOAT, \n"
        "\twind_speed_ms FLOAT, \n"
        "\trainfall_mm FLOAT, \n"
        "\tpressure_hpa FLOAT, \n"
        "\tCONSTRAINT pk_f1_hist_weather PRIMARY KEY (session_id, row_idx), \n"
        "\tCONSTRAINT fk_f1_hist_weather_session_id_f1_hist_session FOREIGN KEY(session_id) REFERENCES f1_hist_session (session_id) ON DELETE CASCADE\n"
        ")",
        "CREATE TABLE IF NOT EXISTS f1_hist_telemetry (\n"
        "\tsession_id VARCHAR(200) NOT NULL, \n"
        "\trow_idx INTEGER NOT NULL, \n"
        "\textra_json TEXT, \n"
        "\tdriver VARCHAR(20) NOT NULL, \n"
        "\tlap_number INTEGER, \n"
        "\tdistance_m FLOAT, \n"
        "\tsession_time_s FLOAT, \n"
        "\tspeed_kph FLOAT, \n"
        "\tthrottle_pct FLOAT, \n"
        "\tbrake_applied FLOAT, \n"
        "\tbrake_pct FLOAT, \n"
        "\tsteer_pct FLOAT, \n"
        "\tgear FLOAT, \n"
        "\trpm FLOAT, \n"
        "\tdrs FLOAT, \n"
        "\tCONSTRAINT pk_f1_hist_telemetry PRIMARY KEY (session_id, row_idx, driver), \n"
        "\tCONSTRAINT fk_f1_hist_telemetry_session_id_f1_hist_session FOREIGN KEY(session_id) REFERENCES f1_hist_session (session_id) ON DELETE CASCADE\n"
        ")",
        "CREATE INDEX IF NOT EXISTS ix_f1_hist_telemetry_session_driver_lap ON f1_hist_telemetry (session_id, driver, lap_number)",
        "CREATE TABLE IF NOT EXISTS f1_hist_position (\n"
        "\tsession_id VARCHAR(200) NOT NULL, \n"
        "\trow_idx INTEGER NOT NULL, \n"
        "\textra_json TEXT, \n"
        "\tdriver VARCHAR(20) NOT NULL, \n"
        "\tlap_number INTEGER, \n"
        "\tdistance_m FLOAT, \n"
        "\tsession_time_s FLOAT, \n"
        "\tx_m FLOAT, \n"
        "\ty_m FLOAT, \n"
        "\tz_m FLOAT, \n"
        "\tspeed_kph FLOAT, \n"
        "\tCONSTRAINT pk_f1_hist_position PRIMARY KEY (session_id, row_idx, driver), \n"
        "\tCONSTRAINT fk_f1_hist_position_session_id_f1_hist_session FOREIGN KEY(session_id) REFERENCES f1_hist_session (session_id) ON DELETE CASCADE\n"
        ")",
        "CREATE INDEX IF NOT EXISTS ix_f1_hist_position_session_driver_lap ON f1_hist_position (session_id, driver, lap_number)",
)


def _m002_f1_historical(conn: Connection) -> None:
    _run_ddl(conn, _M002_DDL)


# Frozen DDL of migration 3.
_M003_DDL = (
        "CREATE TABLE IF NOT EXISTS f1_import_job (\n"
        "\timport_id VARCHAR(40) NOT NULL, \n"
        "\tstate VARCHAR(20) NOT NULL, \n"
        "\tdetail TEXT NOT NULL, \n"
        "\terror TEXT, \n"
        "\terror_code VARCHAR(40), \n"
        "\trequest_json TEXT NOT NULL, \n"
        "\tdedupe_key VARCHAR(300) NOT NULL, \n"
        "\tsession_id VARCHAR(200), \n"
        "\tattempts INTEGER NOT NULL, \n"
        "\tcancel_requested BOOLEAN NOT NULL, \n"
        "\tretry_of VARCHAR(40), \n"
        "\tcreated_at DATETIME NOT NULL, \n"
        "\tupdated_at DATETIME NOT NULL, \n"
        "\tfinished_at DATETIME, \n"
        "\tCONSTRAINT pk_f1_import_job PRIMARY KEY (import_id)\n"
        ")",
        "CREATE INDEX IF NOT EXISTS ix_f1_import_job_dedupe_key ON f1_import_job (dedupe_key)",
        "CREATE INDEX IF NOT EXISTS ix_f1_import_job_state ON f1_import_job (state)",
)


def _m003_f1_import_jobs(conn: Connection) -> None:
    _run_ddl(conn, _M003_DDL)


def _m004_f1_retired(conn: Connection) -> None:
    """Retired. It created F1 tables for a feature that has since been removed (see migration 8, which drops them). It stays in
    the list, doing nothing, so the version numbers of existing databases keep their meaning. Migration 9 recreates the tables
    that migration 8 removed."""


def _m005_ww_household_tariffs(conn: Connection) -> None:
    create_tables(conn, "ww_household", "ww_tariff")


# Frozen version-6 DDL of the WATTWISE meter library. Migration 6 must not build these tables from the current models: the models
# now carry the columns migration 11 adds (provenance, total_import_kwh, total_export_kwh, export_kwh, export_kw), so a database
# stopped at version 6-10 would already have them. Migration 11 adds them.
_M006_DDL = (
    """CREATE TABLE IF NOT EXISTS ww_meter_import (
        import_id VARCHAR(40) NOT NULL, file_name VARCHAR(300) NOT NULL, imported_at DATETIME NOT NULL, source VARCHAR(120) NOT NULL,
        timezone VARCHAR(60) NOT NULL, reading_kind VARCHAR(20) NOT NULL, unit VARCHAR(10) NOT NULL, interval_minutes FLOAT,
        resample_minutes FLOAT, first_ts_utc VARCHAR(40), last_ts_utc VARCHAR(40), rows_total INTEGER NOT NULL,
        rows_used INTEGER NOT NULL, rows_skipped INTEGER NOT NULL, content_sha256 VARCHAR(64) NOT NULL, options_json TEXT NOT NULL,
        warnings_json TEXT NOT NULL, row_log_json TEXT NOT NULL, gaps_json TEXT NOT NULL,
        CONSTRAINT pk_ww_meter_import PRIMARY KEY (import_id))""",
    "CREATE INDEX IF NOT EXISTS ix_ww_meter_import_content_sha256 ON ww_meter_import (content_sha256)",
    """CREATE TABLE IF NOT EXISTS ww_meter_reading (
        import_id VARCHAR(40) NOT NULL, seq INTEGER NOT NULL, ts_utc VARCHAR(40) NOT NULL, original_ts VARCHAR(80),
        source_row INTEGER, interval_minutes FLOAT NOT NULL, power_kw FLOAT NOT NULL, energy_kwh FLOAT NOT NULL, flags VARCHAR(200),
        CONSTRAINT pk_ww_meter_reading PRIMARY KEY (import_id, seq),
        CONSTRAINT fk_ww_meter_reading_import_id_ww_meter_import FOREIGN KEY(import_id)
            REFERENCES ww_meter_import (import_id) ON DELETE CASCADE)""",
    "CREATE INDEX IF NOT EXISTS ix_ww_meter_reading_import_ts ON ww_meter_reading (import_id, ts_utc)",
)
def _m006_ww_meter_library(conn: Connection) -> None:
    """Create the version-6 meter tables from frozen DDL (not the current models). Migration 11 adds the later columns."""
    for statement in _M006_DDL:
        conn.exec_driver_sql(statement)


# Frozen DDL of migration 7.
_M007_DDL = (
        "CREATE TABLE IF NOT EXISTS f1_hist_dataset (\n"
        "\tsession_id VARCHAR(200) NOT NULL, \n"
        "\tname VARCHAR(40) NOT NULL, \n"
        "\trows_json TEXT NOT NULL, \n"
        "\trows INTEGER NOT NULL, \n"
        "\tfetched_at VARCHAR(40), \n"
        "\tCONSTRAINT pk_f1_hist_dataset PRIMARY KEY (session_id, name), \n"
        "\tCONSTRAINT fk_f1_hist_dataset_session_id_f1_hist_session FOREIGN KEY(session_id) REFERENCES f1_hist_session (session_id) ON DELETE CASCADE\n"
        ")",
)


def _m007_f1_hist_datasets(conn: Connection) -> None:
    _run_ddl(conn, _M007_DDL)


F1_RETIRED_TABLES = GAME_TABLES  # the tables migration 8 dropped (and migration 9 recreated)


def _m008_f1_openf1_only(conn: Connection) -> None:
    """F1 SETUP LAB keeps only OpenF1 historical data: remove its setup experiments (every SDK row of the experiments the
    ``app_experiment_owner`` table assigns to F1 SETUP LAB), drop its retired tables, and remove historical sessions and import
    jobs of any provider other than OpenF1. WATTWISE LAB experiments are not touched. This was a one-time cleanup."""
    import json

    from sqlalchemy import text

    existing = {r[0] for r in conn.execute(text("SELECT name FROM sqlite_master WHERE type = 'table'"))}
    if "app_experiment_owner" in existing:
        ids = [r[0] for r in conn.execute(text("SELECT experiment_id FROM app_experiment_owner WHERE app = 'f1-setup-lab'"))]
        for table in SDK_EXPERIMENT_TABLES:
            if table in existing:
                for eid in ids:
                    conn.execute(text(f'DELETE FROM "{table}" WHERE experiment_id = :e'), {"e": eid})
        conn.execute(text("DELETE FROM app_experiment_owner WHERE app = 'f1-setup-lab'"))
    for table in F1_RETIRED_TABLES:
        conn.execute(text(f'DROP TABLE IF EXISTS "{table}"'))
    if "f1_hist_session" in existing:
        conn.execute(text("DELETE FROM f1_hist_session WHERE provider <> 'openf1'"))  # frames, rows and datasets cascade
    if "f1_import_job" in existing:
        for import_id, request in conn.execute(text("SELECT import_id, request_json FROM f1_import_job")).all():
            try:
                provider = json.loads(request).get("provider") or "fastf1"  # requests from before providers existed were FastF1
            except ValueError:
                provider = "unknown"
            if provider != "openf1":
                conn.execute(text("DELETE FROM f1_import_job WHERE import_id = :i"), {"i": import_id})


def _m009_f1_setup_restored(conn: Connection) -> None:
    """Restore the F1 SETUP LAB setup-engineering tables (parents first). Idempotent: existing tables are left alone."""
    create_tables(conn, "app_experiment_owner")
    create_game_tables(conn)  # frozen DDL: these six tables have no models any more (see migration 10)


def _m010_remove_game_data(conn: Connection) -> None:
    """Remove the Live Simulator feature's data: its experiments (every SDK row) and the six game tables. The caller backs the
    database up first (``db.backup.backup_hook``). Historical F1, synthetic experiments and WATTWISE data are not touched."""
    remove_game_data(conn)


def _m011_ww_provenance_and_export(conn: Connection) -> None:
    """Add the meter-file provenance label, import/export totals and per-reading export quantities. Each column is added only
    if missing (migration 6 creates the version-6 tables without them; a database that an earlier build created from the current
    models already has them). Existing
    imports get provenance 'unknown', ``total_import_kwh`` = the sum of their ``energy_kwh`` and ``total_export_kwh`` = 0."""
    from sqlalchemy import text

    def columns(table: str) -> set[str]:
        return {r[1] for r in conn.execute(text(f'PRAGMA table_info("{table}")'))}

    imp = columns("ww_meter_import")
    if "provenance" not in imp:
        conn.execute(text("ALTER TABLE ww_meter_import ADD COLUMN provenance VARCHAR(20) NOT NULL DEFAULT 'unknown'"))
    if "total_import_kwh" not in imp:
        conn.execute(text("ALTER TABLE ww_meter_import ADD COLUMN total_import_kwh REAL"))
    if "total_export_kwh" not in imp:
        conn.execute(text("ALTER TABLE ww_meter_import ADD COLUMN total_export_kwh REAL"))
    rdg = columns("ww_meter_reading")
    if "export_kwh" not in rdg:
        conn.execute(text("ALTER TABLE ww_meter_reading ADD COLUMN export_kwh REAL NOT NULL DEFAULT 0"))
    if "export_kw" not in rdg:
        conn.execute(text("ALTER TABLE ww_meter_reading ADD COLUMN export_kw REAL NOT NULL DEFAULT 0"))
    conn.execute(text(
        "UPDATE ww_meter_import SET total_import_kwh = COALESCE((SELECT SUM(energy_kwh) FROM ww_meter_reading r "
        "WHERE r.import_id = ww_meter_import.import_id), 0) WHERE total_import_kwh IS NULL"
    ))
    conn.execute(text("UPDATE ww_meter_import SET total_export_kwh = 0 WHERE total_export_kwh IS NULL"))


def _m012_ww_source_evidence(conn: Connection) -> None:
    """Archive of source documents (retrieved by WATTWISE or attached by the owner) that back a source record. Additive only."""
    create_tables(conn, "ww_source_evidence")
def _m013_ww_bill_reconciliation(conn: Connection) -> None:
    """Bill reconciliations: a billing period priced from meter readings vs the real bill. Additive only."""
    create_tables(conn, "ww_bill_reconciliation")


# Frozen DDL of migration 14.
_M014_DDL = (
        "CREATE TABLE IF NOT EXISTS f1_csv_upload (\n"
        "\tfile_hash VARCHAR(64) NOT NULL, \n"
        "\toriginal_filename VARCHAR(255) NOT NULL, \n"
        "\tsize_bytes INTEGER NOT NULL, \n"
        "\tuploaded_at DATETIME NOT NULL, \n"
        "\tCONSTRAINT pk_f1_csv_upload PRIMARY KEY (file_hash)\n"
        ")",
)


def _m014_f1_csv_upload(conn: Connection) -> None:
    """Registry of staged CSV uploads (hash, file name, size). Additive only."""
    _run_ddl(conn, _M014_DDL)


# Frozen DDL of migration 15 (the column-mapping table).
_M015_DDL = (
        "CREATE TABLE IF NOT EXISTS f1_hist_column_mapping (\n"
        "\tsession_id VARCHAR(200) NOT NULL, \n"
        "\tmapping_json TEXT NOT NULL, \n"
        "\tunits_json TEXT NOT NULL, \n"
        "\tduplicate_policy VARCHAR(30) NOT NULL, \n"
        "\torder_policy VARCHAR(30) NOT NULL, \n"
        "\tCONSTRAINT pk_f1_hist_column_mapping PRIMARY KEY (session_id), \n"
        "\tCONSTRAINT fk_f1_hist_column_mapping_session_id_f1_hist_session FOREIGN KEY(session_id) REFERENCES f1_hist_session (session_id) ON DELETE CASCADE\n"
        ")",
)


def _m015_f1_hist_csv_metadata(conn: Connection) -> None:
    """Add ``metadata_json``, ``source_type``, ``verification`` and ``file_hash`` to ``f1_hist_session`` (each only if missing,
    because migration 2 already creates the table with them), backfill existing OpenF1 rows, and create the column-mapping
    table. Additive only: no existing row is removed or changed except the NULL backfill columns of OpenF1 sessions."""
    from sqlalchemy import text

    existing = {r[1] for r in conn.execute(text('PRAGMA table_info("f1_hist_session")'))}
    for name, ddl in (("metadata_json", "TEXT"), ("source_type", "VARCHAR(40)"), ("verification", "VARCHAR(20)"), ("file_hash", "VARCHAR(64)")):
        if name not in existing:
            conn.execute(text(f'ALTER TABLE f1_hist_session ADD COLUMN {name} {ddl}'))
    conn.execute(text("CREATE INDEX IF NOT EXISTS ix_f1_hist_session_file_hash ON f1_hist_session (file_hash)"))
    conn.execute(text(
        "UPDATE f1_hist_session SET source_type = 'external_provider' WHERE provider = 'openf1' AND source_type IS NULL"
    ))
    conn.execute(text("UPDATE f1_hist_session SET verification = 'verified' WHERE provider = 'openf1' AND verification IS NULL"))
    _run_ddl(conn, _M015_DDL)


# Migration 16: Historical_Tables, children before parents. Frozen name list (not model-derived).
HISTORICAL_TABLES_M16 = (
    "f1_hist_frame", "f1_hist_lap", "f1_hist_weather", "f1_hist_telemetry", "f1_hist_position",
    "f1_hist_dataset", "f1_hist_column_mapping", "f1_hist_session",
    "f1_csv_upload", "f1_import_job",
)  # fmt: skip
IMPORTED_RELABEL_TEXT = "imported measurement (source removed)"
_OLD_IMPORTED_LABELS = ("IMPORTED TELEMETRY", "MIXED (SYNTHETIC + IMPORTED)")
_PROVENANCE_KEYS = ("provenance_status", "provenance", "source_label", "label")


def relabel_imported_payload(payload_json: str) -> str | None:
    """Return the new ``payload_json`` of an imported-CSV measurement, or None when it needs no change.
    Parses the JSON and edits only provenance markers inside ``metadata``: ``provenance_status`` becomes the new text for a
    measurement whose ``metadata.imported`` is truthy, and any provenance-like string that still names the old imported or
    telemetry labels is replaced. Idempotent."""
    import json

    try:
        payload = json.loads(payload_json)
    except (TypeError, ValueError):
        return None
    meta = payload.get("metadata") if isinstance(payload, dict) else None
    if not isinstance(meta, dict):
        return None
    changed = False
    if meta.get("imported") in (True, 1, "true", "True"):
        if meta.get("provenance_status") != IMPORTED_RELABEL_TEXT:
            meta["provenance_status"] = IMPORTED_RELABEL_TEXT
            changed = True
    for key in _PROVENANCE_KEYS:
        value = meta.get(key)
        if isinstance(value, str) and value != IMPORTED_RELABEL_TEXT and (
            value in _OLD_IMPORTED_LABELS or "telemetry" in value.lower()
        ):
            meta[key] = IMPORTED_RELABEL_TEXT
            changed = True
    return json.dumps(payload, ensure_ascii=False) if changed else None


def _relabel_imported_measurements(conn: Connection) -> None:
    from sqlalchemy import text

    if "payload_json" not in {r[1] for r in conn.execute(text('PRAGMA table_info("measurements")'))}:
        return  # no SDK measurements table yet (fresh database)
    rows = conn.execute(text("SELECT rowid, payload_json FROM measurements WHERE payload_json LIKE '%imported%' OR payload_json LIKE '%elemetry%'")).all()
    for rowid, payload_json in rows:
        new = relabel_imported_payload(payload_json)
        if new is not None:
            conn.execute(text("UPDATE measurements SET payload_json = :p WHERE rowid = :r"), {"p": new, "r": rowid})


def _m016_remove_historical_and_telemetry(conn: Connection) -> None:
    """Relabel imported-CSV measurement provenance (runs are kept, decision 2 confirmed 2026-11-28), then drop every
    Historical_Table. Same transaction as the runner's version row. Touches no SDK table other than the provenance text of
    ``measurements.payload_json``, no ``ww_*`` table and not ``app_experiment_owner``. The backup is taken by ``db.backup.backup_hook``."""
    from sqlalchemy import text

    _relabel_imported_measurements(conn)
    existing = [r[0] for r in conn.execute(text("SELECT name FROM sqlite_master WHERE type='table' AND name LIKE 'f1\\_hist\\_%' ESCAPE '\\'"))]
    for table in (*HISTORICAL_TABLES_M16, *sorted(set(existing) - set(HISTORICAL_TABLES_M16))):
        conn.execute(text(f'DROP TABLE IF EXISTS "{table}"'))


MIGRATIONS: list[Migration] = [
    Migration(1, "experiment owner table", _m001_owner),
    Migration(2, "f1 historical sessions", _m002_f1_historical),
    Migration(3, "f1 import jobs", _m003_f1_import_jobs),
    Migration(4, "f1 retired tables (dropped by migration 8)", _m004_f1_retired),
    Migration(5, "wattwise household settings and tariff library", _m005_ww_household_tariffs),
    Migration(6, "wattwise historical meter-data library", _m006_ww_meter_library),
    Migration(7, "f1 historical per-session datasets (race position, results, grid, intervals, ...)", _m007_f1_hist_datasets),
    Migration(8, "f1 keeps only OpenF1 historical data: remove its experiments and retired tables", _m008_f1_openf1_only),
    Migration(9, "f1 setup lab restored: owner table and six setup-engineering tables", _m009_f1_setup_restored),
    Migration(10, "remove live simulator data: its experiments and the six game tables", _m010_remove_game_data),
    Migration(11, "wattwise meter provenance and solar export", _m011_ww_provenance_and_export),
    Migration(12, "wattwise source evidence archive", _m012_ww_source_evidence),
    Migration(13, "wattwise bill reconciliation", _m013_ww_bill_reconciliation),
    Migration(14, "f1 csv upload registry", _m014_f1_csv_upload),
    Migration(15, "f1 historical csv metadata columns and column mapping", _m015_f1_hist_csv_metadata),
    Migration(16, "remove historical/telemetry tables; relabel imported-CSV provenance", _m016_remove_historical_and_telemetry),
]
