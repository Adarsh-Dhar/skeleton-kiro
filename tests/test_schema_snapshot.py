"""A fresh 0 -> 15 migration must produce exactly the schema recorded in db/tests/fixtures/schema_0_to_15.json.

Regenerate the snapshot only from code that is known to be correct:
    python tests/test_schema_snapshot.py
"""
from __future__ import annotations

import json
from pathlib import Path

from db import create_db_engine, current_version
from db.migrations import migrate

SNAPSHOT = Path(__file__).resolve().parent.parent / "db" / "tests" / "fixtures" / "schema_0_to_15.json"
def _rows(conn, sql):
    cur = conn.exec_driver_sql(sql)
    keys = list(cur.keys())
    return [dict(zip(keys, (list(r))), strict=True) for r in cur.fetchall()]
def capture_schema(engine) -> dict:
    out: dict = {}
    with engine.connect() as c:
        tables = _rows(c, "SELECT name, sql FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%' ORDER BY name")
        for t in tables:
            n = t["name"]
            indexes = _rows(c, f'PRAGMA index_list("{n}")')
            for ix in indexes:
                ix.pop("seq")  # creation order of indexes is not part of the schema
                ix["columns"] = _rows(c, f'PRAGMA index_info("{ix["name"]}")')
            ix_sql = _rows(c, f"SELECT name, sql FROM sqlite_master WHERE type = 'index' AND tbl_name = '{n}' ORDER BY name")
            out[n] = {
                "sql": t["sql"],
                "table_info": _rows(c, f'PRAGMA table_info("{n}")'),
                "index_list": sorted(indexes, key=lambda i: i["name"]),
                "index_sql": ix_sql,
                "foreign_key_list": _rows(c, f'PRAGMA foreign_key_list("{n}")'),
            }
    return out
def _fresh(tmp_path) -> dict:
    e = create_db_engine(tmp_path / "fresh.db")
    migrate(e, target=15)
    assert current_version(e) == 15
    snap = capture_schema(e)
    e.dispose()
    return json.loads(json.dumps(snap))
def test_fresh_0_to_15_matches_recorded_snapshot(tmp_path):
    expected = json.loads(SNAPSHOT.read_text(encoding="utf-8"))
    actual = _fresh(tmp_path)
    assert sorted(actual) == sorted(expected)
    for name in expected:
        assert actual[name] == expected[name], name
if __name__ == "__main__":
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        snap = _fresh(Path(d))
    SNAPSHOT.parent.mkdir(parents=True, exist_ok=True)
    SNAPSHOT.write_text(json.dumps(snap, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(f"wrote {len(snap)} tables to {SNAPSHOT}")
