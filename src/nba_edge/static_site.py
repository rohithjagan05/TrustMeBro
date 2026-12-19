"""Public website (D2, owner decision 18 Dec 2026): the FR-17 app as static files for GitHub Pages.

Writes site/ with the app's front end and the same JSON the local app serves (api/meta.json, api/day/<date>.json,
api/board/<date>/<game>.json, api/record.json, api/ledgers.json), computed by the local app's own functions, so
every number matches the local app. Only derived picks, results and virtual ledgers are published: no keys,
no raw responses, no database. Rebuilt after every cloud run.

Usage: python -m nba_edge.static_site [OUT_DIR]
"""
from __future__ import annotations

import json
import shutil
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import ui
from .config import ROOT

DAYS_AHEAD = 3


def write(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, default=str, separators=(",", ":")), encoding="utf-8")


def build(out: Path) -> int:
    if out.exists():
        shutil.rmtree(out)
    shutil.copytree(ui.STATIC, out)
    html = (out / "index.html").read_text(encoding="utf-8")
    html = html.replace('<script src="app.js"></script>',
                        '<script>window.NBA_STATIC = true;</script>\n<script src="app.js"></script>')
    html = html.replace('<meta name="color-scheme"', '<meta name="robots" content="noindex, nofollow">\n<meta name="color-scheme"')
    (out / "index.html").write_text(html, encoding="utf-8")
    (out / ".nojekyll").write_text("", encoding="utf-8")

    meta = ui.api_meta()
    last = (datetime.now(timezone.utc) - timedelta(hours=5) + timedelta(days=DAYS_AHEAD)).strftime("%Y-%m-%d")
    dates = [d for d in meta["dates"] if d <= last]
    meta["dates"] = dates
    meta["built_utc"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    health = ROOT / "data" / "health.json"      # cloud.health(): problems a green run can hide (NFR-03)
    meta["health"] = json.loads(health.read_text(encoding="utf-8")) if health.exists() else None
    write(out / "api" / "meta.json", meta)
    n = 0
    for d in dates:
        day = ui.api_day(d)
        write(out / "api" / "day" / f"{d}.json", day)
        for g in day["games"]:
            if g["board"]:
                write(out / "api" / "board" / d / f"{g['game_id']}.json", ui.api_board(d, g["game_id"]))
        n += 1
    write(out / "api" / "record.json", ui.api_record())
    write(out / "api" / "ledgers.json", ui.api_ledgers())
    return n


if __name__ == "__main__":
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "site"
    print(f"site written to {out}: {build(out)} game dates")
