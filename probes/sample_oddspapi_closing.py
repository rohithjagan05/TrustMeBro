"""Phase 0 extra: show real pre-tip player points lines from saved OddsPapi historical odds.

Reads only files saved by probe_oddspapi.py and the /v4/players lookup; makes no requests.
Main line = both Over and Under active at the last update before the actual tip-off.
"""
import glob
import json
from datetime import datetime

RAW = "data/raw/oddspapi/"


def load(pattern):
    return json.load(open(sorted(glob.glob(RAW + pattern))[-1], encoding="utf-8"))["data"]


def ts(s):
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


markets = {str(m["marketId"]): m for m in load("*markets_basketball.json")
           if m.get("marketType") == "playertotals-points" and m["period"] == "result"}
names = {str(p["playerId"]): p["playerName"]
         for team in load("*players_nba.json")["participants"].values() for p in team["players"]}
fixture = load("*fixtures_finished.json")[-1]
tip = ts(fixture["trueStartTime"])
hist = load("*historical_*.json")

print(f"{fixture['participant1Name']} vs {fixture['participant2Name']}, tip-off {tip:%Y-%m-%d %H:%M:%S} UTC")
for book, b in hist["bookmakers"].items():
    for mid, m in b["markets"].items():
        if mid not in markets:
            continue
        sides = {}
        for oid, o in m["outcomes"].items():
            side = next(x["outcomeName"] for x in markets[mid]["outcomes"] if str(x["outcomeId"]) == oid)
            for pid, prices in o["players"].items():
                pre = [p for p in prices if ts(p["createdAt"]) < tip]
                if pre and pre[-1]["active"]:
                    sides.setdefault(pid, {})[side] = pre[-1]
        for pid, s in sides.items():
            if len(s) == 2:
                o, u = s["Over"], s["Under"]
                margin = 1 / o["price"] + 1 / u["price"] - 1
                print(f"  {names.get(pid, '?' + pid):<24} {book:<10} {markets[mid]['handicap']:>5}  "
                      f"Over {o['price']:<6} Under {u['price']:<6} margin {margin:5.1%}  "
                      f"last update {max(o['createdAt'], u['createdAt'])[:19]}Z")
