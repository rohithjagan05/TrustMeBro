"""Probe (FR-16 early picks): do OddsPapi's free historical-odds show player points lines for games
that have not started yet, the day before? Costs 1 /fixtures request; historical-odds has no quota.
Usage: .venv/Scripts/python probes/probe_oddspapi_early.py"""
from datetime import datetime, timedelta, timezone
from collections import Counter

from nba_edge.config import load_config
CFG = load_config()
from nba_edge.logger import OddsPapi, closing_lines, save_raw, team_tricode

api = OddsPapi()
oc = CFG["oddspapi"]
now = datetime.now(timezone.utc)
r = api.call("fixtures", {"tournamentId": oc["nba_tournament_id"],
                          "from": now.date().isoformat(), "to": (now + timedelta(days=2)).date().isoformat()})
print("fixtures HTTP", r.status_code)
fx = r.json()
save_raw("oddspapi", "probe_fixtures_upcoming", fx)
print(len(fx), "fixtures; statusIds", Counter(f.get("statusId") for f in fx))
markets = {str(m["marketId"]): m for m in api.cached("markets", {"sportId": oc["sport_id"]}, "markets", 7)
           if m.get("marketType") == "playertotals-points" and m.get("period") == "result"}
oids = ",".join(str(o["outcomeId"]) for m in markets.values() for o in m["outcomes"])
for f in sorted(fx, key=lambda f: f["startTime"]):
    a, h = team_tricode(f.get("participant2Name", "")), team_tricode(f.get("participant1Name", ""))
    hist = api.call("historical-odds", {"fixtureId": f["fixtureId"], "bookmakers": ",".join(oc["closing_bookmakers"]),
                                        "outcomeId": oids})
    if hist.status_code != 200:
        print(f["startTime"], a, h, "HTTP", hist.status_code); continue
    rows = closing_lines(hist.json(), markets, now)
    books = Counter(x["bookmaker"] for x in rows)
    players = len({x["player_id"] for x in rows})
    newest = max((x["price_time"] for x in rows), default="-")
    print(f["startTime"], f.get("statusId"), a, "@", h, "| players", players, "| lines by book", dict(books), "| newest", newest)
