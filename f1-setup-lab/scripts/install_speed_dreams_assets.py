#!/usr/bin/env python3
"""Install Speed Dreams car/track asset packs into a Speed Dreams data directory.

Speed Dreams 2.x ships only one car (``sc-cavallo-360``) and one track (``jarama``) in its
base data. The full roster is distributed as downloadable asset packs listed in the catalog
that the simulator's own download manager uses (``config/downloadservers.xml`` points at
``https://www.speed-dreams.net/assets.json``).

This script reproduces what the in-game downloader does: it downloads each pack, verifies its
sha256 hash, and unpacks it under ``<datadir>/cars/models/<directory>`` (cars) or
``<datadir>/tracks/<category>/<directory>`` (tracks) -- the same locations
``GfCars``/``GfTracks`` scan. Installed cars then appear in the app's car selector after a
simulator status re-check.

Usage:
    python3 install_speed_dreams_assets.py --datadir /app/share/games/speed-dreams-2 [--kind cars|tracks|all]
        [--filter sc-] [--catalog URL] [--dry-run]

``--datadir`` defaults to ``$SPEED_DREAMS_DATADIR``. Existing directories are skipped, so the
script is safe to re-run (it behaves like the downloader's revision check).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import sys
import tempfile
import urllib.request
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

DEFAULT_CATALOG = "https://www.speed-dreams.net/assets.json"
ENV_DATADIR = "SPEED_DREAMS_DATADIR"
_SAFE_DIR_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")


def fetch_catalog(url: str) -> dict:
    with urllib.request.urlopen(url, timeout=60) as resp:
        return json.load(resp)


def asset_target(asset: dict, kind: str, datadir: Path) -> Path:
    """Destination directory for one catalog entry, mirroring the simulator's downloader."""
    directory = asset["directory"]
    if not _SAFE_DIR_RE.match(directory):
        raise ValueError(f"unsafe directory name {directory!r}")
    if kind == "cars":
        return datadir / "cars" / "models" / directory
    if kind == "tracks":
        category = asset.get("category") or ""
        if not _SAFE_DIR_RE.match(category):
            raise ValueError(f"unsafe track category {category!r}")
        return datadir / "tracks" / category / directory
    raise ValueError(f"unknown kind {kind!r}")


def install_one(asset: dict, kind: str, datadir: Path, *, dry_run: bool) -> str:
    """Download, verify and install one pack. Returns a short status string."""
    dest = asset_target(asset, kind, datadir)
    if dest.is_dir():
        return f"skip {dest.name} (already installed)"
    if dry_run:
        return f"would install {dest} ({int(asset.get('size', 0)) / 1e6:.1f} MB)"

    fd, tmp_zip = tempfile.mkstemp(suffix=".zip", prefix="sd-asset-")
    os.close(fd)
    try:
        req = urllib.request.Request(asset["url"], headers={"User-Agent": "f1-setup-lab asset installer"})
        with urllib.request.urlopen(req, timeout=300) as resp, open(tmp_zip, "wb") as out:
            shutil.copyfileobj(resp, out, length=1 << 20)

        digest = hashlib.sha256()
        with open(tmp_zip, "rb") as fh:
            for chunk in iter(lambda: fh.read(1 << 20), b""):
                digest.update(chunk)
        expected = asset.get("hash", "")
        if expected and digest.hexdigest() != expected:
            raise RuntimeError(f"sha256 mismatch for {asset.get('name')}: {digest.hexdigest()} != {expected}")

        extract_root = Path(tempfile.mkdtemp(prefix="sd-asset-x-"))
        try:
            with zipfile.ZipFile(tmp_zip) as zf:
                zf.extractall(extract_root)
            # The archive wraps everything in a top-level directory named after the asset.
            top = extract_root / asset["directory"]
            if not top.is_dir():
                dirs = [p for p in extract_root.iterdir() if p.is_dir() and not p.name.startswith(".")]
                top = dirs[0] if len(dirs) == 1 else extract_root
            dest.parent.mkdir(parents=True, exist_ok=True)
            staging = dest.parent / (dest.name + ".staging")
            if staging.exists():
                shutil.rmtree(staging)
            shutil.move(str(top), staging)
            os.rename(staging, dest)  # fails rather than overwrite if dest appeared meanwhile
            revision = asset.get("revision")
            if revision is not None:
                (dest / ".revision").write_text(f"{revision}\n", encoding="utf-8")
            return f"installed {dest} ({asset.get('name')})"
        finally:
            shutil.rmtree(extract_root, ignore_errors=True)
    finally:
        try:
            os.unlink(tmp_zip)
        except OSError:
            pass


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--datadir", default=os.environ.get(ENV_DATADIR) or None,
                    help=f"Speed Dreams data directory (default: ${ENV_DATADIR})")
    ap.add_argument("--kind", choices=("cars", "tracks", "all"), default="cars",
                    help="which asset packs to install (default: cars)")
    ap.add_argument("--filter", default="", help="only install packs whose name or directory contains this text")
    ap.add_argument("--catalog", default=DEFAULT_CATALOG, help="assets catalog URL")
    ap.add_argument("--workers", type=int, default=4, help="parallel downloads (default: 4)")
    ap.add_argument("--dry-run", action="store_true", help="list what would be installed without downloading")
    args = ap.parse_args(argv)

    if not args.datadir:
        ap.error(f"--datadir is required (or set {ENV_DATADIR})")
    datadir = Path(args.datadir)
    if not datadir.is_dir():
        ap.error(f"data directory does not exist: {datadir}")

    catalog = fetch_catalog(args.catalog)
    kinds = ("cars", "tracks") if args.kind == "all" else (args.kind,)
    failures = 0
    for kind in kinds:
        entries = catalog.get(kind) or []
        needle = args.filter.lower()
        selected = [a for a in entries
                    if not needle or needle in a.get("name", "").lower() or needle in a.get("directory", "").lower()]
        print(f"{kind}: {len(selected)} of {len(entries)} catalog entries selected")

        def work(asset: dict) -> str:
            try:
                return install_one(asset, kind, datadir, dry_run=args.dry_run)
            except Exception as exc:  # noqa: BLE001 - report and continue with the remaining packs
                return f"FAILED {asset.get('name')} ({asset.get('directory')}): {exc}"

        with ThreadPoolExecutor(max_workers=max(1, args.workers)) as pool:
            for line in pool.map(work, selected):
                if line.startswith("FAILED"):
                    failures += 1
                    print(line, file=sys.stderr, flush=True)
                else:
                    print(line, flush=True)
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
