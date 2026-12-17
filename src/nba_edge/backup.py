"""Daily local backup of data/ (owner decision, 17 Dec 2026; NFR-01 data kept safe).

Takes a consistent snapshot of the SQLite database with SQLite's backup API (safe while the logger is
writing), then zips it with the rest of data/ into BACKUP_DIR/nba-edge-data-<UTC time>.zip and keeps the
newest KEEP archives. .env is never included. Runs as the last job of the daily settle group.

Usage: .venv/Scripts/python -m nba_edge.backup
"""
from __future__ import annotations

import sqlite3
import tempfile
import zipfile
from datetime import datetime, timezone
from pathlib import Path

from .config import ROOT, load_config

CFG = load_config()
DATA = ROOT / CFG["paths"]["data_dir"]
DB = ROOT / CFG["paths"]["database"]
BACKUP_DIR = Path.home() / "nba-edge-backups"
KEEP = 7


def run(dest: Path = BACKUP_DIR, keep: int = KEEP) -> Path:
    dest.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out = dest / f"nba-edge-data-{stamp}.zip"
    tmp = out.with_suffix(".part")
    with tempfile.TemporaryDirectory() as td:
        snap = Path(td) / DB.name
        src, dst = sqlite3.connect(DB), sqlite3.connect(snap)
        with dst:
            src.backup(dst)
        src.close()
        dst.close()
        with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
            z.write(snap, Path(CFG["paths"]["data_dir"]) / DB.relative_to(DATA))
            for f in DATA.rglob("*"):
                if f.is_file() and f != DB and not f.name.startswith(DB.name) and f.name != ".env":
                    z.write(f, Path(CFG["paths"]["data_dir"]) / f.relative_to(DATA))
    with zipfile.ZipFile(tmp) as z:                       # refuse to keep a broken archive
        bad = z.testzip()
        if bad:
            raise RuntimeError(f"backup archive damaged at {bad}")
    tmp.rename(out)
    for old in sorted(dest.glob("nba-edge-data-*.zip"))[:-keep]:
        old.unlink()
    return out


if __name__ == "__main__":
    print(run())
