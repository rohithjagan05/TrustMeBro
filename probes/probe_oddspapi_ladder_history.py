"""Probe for FR-18 (planned): does OddsPapi's free historical-odds return the milestone ladder
('players-points', '10+ points' style, one price per mark) for a finished game, with timestamps
before tip-off, and does the call count against the 250 monthly requests?

Run: python probes/probe_oddspapi_ladder_history.py [game_id]
Saves the raw answer under data/raw/oddspapi/. Prints counts only, never the key.
"""
from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path

from nba_edge.config import ROOT
from nba_edge.http import save_raw
from nba_edge.logger import OddsPapi, parse_utc

FIX = ROOT / "data/backtest/fixtures_132_2026-09-15_2026-12-16.json"
BOOKS = "draftkings,fanduel,pinnacle"


def used(api: OddsPapi):
    r = api.call("account", {})
    return r.json()["subscriptions"][0]["request_count"] if r.status_code == 200 else None


def main():
    markets = json.loads((ROOT / "data/oddspapi_markets.json").read_text(encoding="utf-8"))
    ladder = {m["marketId"]: m for m in markets if m.get("marketType") == "players-points" and m.get("period") == "result"}
    names = {o["outcomeId"]: o["outcomeName"] for m in ladder.values() for o in m["outcomes"]}
    fixtures = json.loads(FIX.read_text(encoding="utf-8"))
    fixtures = fixtures.get("data", fixtures) if isinstance(fixtures, dict) else fixtures
    hist = sorted((ROOT / "data/backtest/hist").glob("00226*.json.gz"))
    gid = sys.argv[1] if len(sys.argv) > 1 else hist[-1].name.split(".")[0]
    import gzip
    fx = json.load(gzip.open(ROOT / f"data/backtest/hist/{gid}.json.gz", "rt", encoding="utf-8"))["fixture"]
    tip = parse_utc(fx["startTime"])
    api = OddsPapi()
    before = used(api)
    r = api.call("historical-odds", {"fixtureId": fx["fixtureId"], "bookmakers": BOOKS,
                                     "outcomeId": ",".join(str(o) for o in names)})
    after = used(api)
    print(f"game {gid} fixture {fx['fixtureId']} tip {tip.isoformat()} HTTP {r.status_code}")
    print(f"requests used: before {before}, after {after}")
    if r.status_code != 200:
        print(r.text[:300])
        return
    body = r.json()
    save_raw("oddspapi", f"ladder_history_{gid}", body)
    for book, b in body.get("bookmakers", {}).items():
        players, marks, pre, last_pre = set(), Counter(), 0, []
        for mid, mk in b.get("markets", {}).items():
            for oid, o in mk.get("outcomes", {}).items():
                for pid, pl in o.get("players", {}).items():
                    prices = pl if isinstance(pl, list) else [pl]
                    ok = [p for p in prices if p.get("createdAt") and parse_utc(p["createdAt"]) < tip and p.get("price")]
                    if ok:
                        players.add(pid); marks[names.get(int(oid), oid)] += 1; pre += len(ok)
                        last_pre.append((pid, names.get(int(oid), oid), max(ok, key=lambda p: p["createdAt"])["price"]))
        print(f"{book}: {len(players)} players, {sum(marks.values())} player-marks with a pre-tip price, {pre} price changes")
        print("  marks:", dict(sorted(marks.items(), key=lambda kv: int(str(kv[0]).rstrip('+') or 0))[:30]))
        print("  sample:", last_pre[:6])


if __name__ == "__main__":
    main()
