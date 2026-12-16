"""Phase 0 probe (FR-01, NFR-04): one real NBA player points snapshot from The Odds API.

Costs: /events is free; each /events/{id}/odds call costs markets x regions credits
(1 for player_points in one region), and empty responses cost nothing.
Usage: .venv/Scripts/python probes/probe_odds_api.py [region ...]   (default: us)
"""
import sys
import time

sys.path.insert(0, "src")
from nba_edge.config import get_secret, load_config  # noqa: E402
from nba_edge.http import get, save_raw  # noqa: E402

cfg = load_config()["odds_api"]
key = get_secret("ODDS_API_KEY")
if not key:
    sys.exit("ODDS_API_KEY is not set in .env")
regions = sys.argv[1:] or ["us"]
base = f"{cfg['base_url']}/sports/{cfg['sport']}"


def quota(r):
    h = r.headers
    return (f"used={h.get('x-requests-used')} remaining={h.get('x-requests-remaining')} "
            f"last={h.get('x-requests-last')}")


r = get("odds_api", f"{base}/events", {}, "apiKey", key)
r.raise_for_status()
events = r.json()
save_raw("odds_api", "events", events, {"headers": quota(r)})
print(f"/events: HTTP {r.status_code}, {len(events)} upcoming games, {quota(r)}")
if not events:
    sys.exit("No upcoming events to sample.")
ev = sorted(events, key=lambda e: e["commence_time"])[0]
print(f"sample game: {ev['away_team']} @ {ev['home_team']}, tip-off {ev['commence_time']} UTC")

for region in regions:
    time.sleep(1)
    r = get("odds_api", f"{base}/events/{ev['id']}/odds",
            {"regions": region, "markets": ",".join(cfg["markets"]),
             "oddsFormat": cfg["odds_format"]}, "apiKey", key)
    body = r.json()
    path = save_raw("odds_api", f"event_odds_{region}_{ev['id']}", body,
                    {"region": region, "headers": quota(r)})
    books = body.get("bookmakers", []) if isinstance(body, dict) else []
    print(f"\nregion={region}: HTTP {r.status_code}, {len(books)} bookmakers, {quota(r)} -> {path}")
    for b in books[:4]:
        for m in b.get("markets", []):
            outs = m.get("outcomes", [])
            print(f"  {b['key']:<14} {m['key']} last_update={m.get('last_update')} "
                  f"outcomes={len(outs)}")
            for o in outs[:4]:
                print(f"      {o.get('description')}: {o.get('name')} {o.get('point')} @ {o.get('price')}")
