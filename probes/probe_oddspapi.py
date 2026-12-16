"""Phase 0 extra probe: does OddsPapi's free tier return past NBA player points odds,
with timestamps and bookmaker names? Saves every raw response; spends about 6 requests.

Usage: .venv/Scripts/python probes/probe_oddspapi.py [bookmaker slugs, comma-separated]
"""
import json
import sys
import time
from datetime import timedelta

sys.path.insert(0, "src")
from nba_edge.config import get_secret, load_config  # noqa: E402
from nba_edge.http import get, save_raw, utc_now  # noqa: E402

cfg = load_config()["oddspapi"]
key = get_secret("ODDSPAPI_KEY")
if not key:
    sys.exit("ODDSPAPI_KEY is not set in .env")
B = cfg["base_url"]


def call(path, params, name, wait=0.6):
    time.sleep(wait)
    r = get("oddspapi", f"{B}{path}", params, "apiKey", key)
    try:
        body = r.json()
    except ValueError:
        body = {"non_json": r.text[:500]}
    saved = save_raw("oddspapi", name, body, {"status": r.status_code})
    print(f"{path}: HTTP {r.status_code} -> {saved.name}")
    if r.status_code != 200:
        print("  body:", json.dumps(body)[:400])
    return r.status_code, body


def first(seq, n=3):
    return json.dumps(seq[:n] if isinstance(seq, list) else seq, default=str)[:700]


st, tours = call("/tournaments", {"sportId": cfg["sport_id"], "language": "en"}, "tournaments")
nba = [t for t in tours if isinstance(t, dict) and "nba" in json.dumps(t).lower()] if st == 200 else []
print("NBA-like tournaments:", first(nba, 5))
if not nba:
    sys.exit("No NBA tournament found; inspect the saved tournaments file.")
tid = nba[0]["tournamentId"]

st, books = call("/bookmakers", {}, "bookmakers")
print("bookmakers sample:", first(books, 5))

to = utc_now().date()
frm = to - timedelta(days=5)
st, fx = call("/fixtures", {"tournamentId": tid, "statusId": 2, "from": str(frm), "to": str(to)},
              "fixtures_finished")
print(f"finished NBA fixtures {frm}..{to}:", len(fx) if isinstance(fx, list) else fx)
if st != 200 or not fx:
    sys.exit("No finished fixtures; inspect the saved file.")
fixture = fx[-1]
print("fixture:", first(fixture))

st, mk = call("/markets", {"sportId": cfg["sport_id"]}, "markets_basketball")
points = [m for m in mk if "points" in json.dumps(m).lower() and "player" in json.dumps(m).lower()] \
    if isinstance(mk, list) else []
print(f"player points market definitions: {len(points)}; sample:", first(points, 3))

slugs = sys.argv[1] if len(sys.argv) > 1 else "pinnacle,draftkings,fanduel"
st, hist = call("/historical-odds", {"fixtureId": fixture["fixtureId"], "bookmakers": slugs},
                f"historical_{fixture['fixtureId']}", wait=3.2)
print("historical-odds top-level:", list(hist)[:10] if isinstance(hist, dict) else type(hist))
print("historical-odds sample:", json.dumps(hist, default=str)[:1500])
