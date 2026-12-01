#!/usr/bin/env python3
"""Seed a hosted WATTWISE LAB instance with the demo meter readings.

The hosted app ships empty: wattwise-lab/demo-sandbox/run_demo.py uses its own database, so it does not fill the
hosted one. This script posts demo-sandbox/02_demo_meter_readings_30min.csv through the app's real import API
(POST /api/meter/import), exactly as a user uploading a meter export would.

The demo file is synthetic, and WATTWISE refuses to label new imports "synthetic" — so it is imported with
provenance "unknown" and shows the UNVERIFIED SOURCE badge, same as any unlabelled upload.

Usage:
    python scripts/seed-wattwise-meter.py [base_url]        # default http://localhost:8002
    WATTWISE_URL=https://yourname-wattwise.fly.dev python scripts/seed-wattwise-meter.py
"""
from __future__ import annotations

import json
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CSV_PATH = ROOT / "wattwise-lab" / "demo-sandbox" / "02_demo_meter_readings_30min.csv"


def main() -> int:
    base = (sys.argv[1] if len(sys.argv) > 1 else "http://localhost:8002").rstrip("/")
    if not CSV_PATH.exists():
        print(f"error: {CSV_PATH} not found", file=sys.stderr)
        return 1

    csv_text = CSV_PATH.read_text()
    payload = {
        "csv": csv_text,
        "file_name": CSV_PATH.name,
        "source": "demo-sandbox dataset (synthetic)",
        "provenance": "unknown",
        "options": {},
        "force": True,
    }
    req = urllib.request.Request(
        f"{base}/api/meter/import",
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            body = json.loads(resp.read())
    except urllib.error.HTTPError as exc:
        print(f"error: HTTP {exc.code}: {exc.read().decode()[:500]}", file=sys.stderr)
        return 1

    print(f"imported {body.get('rows_used')} readings "
          f"({body.get('first_utc')} -> {body.get('last_utc')}) as {body.get('import_id')}")
    print(f"verify: {base}/api/meter/imports")
    return 0


if __name__ == "__main__":
    sys.exit(main())
