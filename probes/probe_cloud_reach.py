"""Probe (D2, 18 Dec 2026): can each data source be reached from GitHub Actions' cloud servers?

stats.nba.com is known to stall requests from cloud providers, so this checks it against the NBA's public CDN
files as a fallback. Uses no API keys: the odds APIs are only checked for reachability (401/403 without a key
is a pass). Prints one GitHub annotation per check, readable on the public run page.
"""
from __future__ import annotations

import time

import requests

HEAD = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0 Safari/537.36",
        "Referer": "https://www.nba.com/", "Origin": "https://www.nba.com", "Accept": "application/json, text/plain, */*"}
GAME = "0022600382"     # DAL @ PHI, 17 Dec 2026 (final)


def check(name, fn):
    t = time.time()
    try:
        ok, info = fn()
    except Exception as e:      # noqa: BLE001 - report every failure kind
        ok, info = False, f"{type(e).__name__}: {str(e)[:120]}"
    print(f"::{'notice' if ok else 'warning'} title={name}::{'PASS' if ok else 'FAIL'} in {time.time() - t:.1f}s - {info}")


def get(url, **kw):
    r = requests.get(url, headers=HEAD, timeout=30, **kw)
    return r


def nba_api_schedule():
    from nba_api.stats.endpoints import scheduleleaguev2
    d = scheduleleaguev2.ScheduleLeagueV2(season="2026-27", timeout=30).get_dict()
    return True, f"{len(str(d))} bytes"


def nba_api_box():
    from nba_api.stats.endpoints import boxscoretraditionalv3
    d = boxscoretraditionalv3.BoxScoreTraditionalV3(game_id=GAME, timeout=30).get_dict()
    return True, f"{len(str(d))} bytes"


def nba_api_gamelog():
    from nba_api.stats.endpoints import leaguegamelog
    df = leaguegamelog.LeagueGameLog(season="2026-27", player_or_team_abbreviation="P", timeout=30).get_data_frames()[0]
    return len(df) > 0, f"{len(df)} rows"


def cdn_schedule():
    r = get("https://cdn.nba.com/static/json/staticData/scheduleLeagueV2.json")
    return r.ok, f"HTTP {r.status_code}, {len(r.content)} bytes"


def cdn_box():
    r = get(f"https://cdn.nba.com/static/json/liveData/boxscore/boxscore_{GAME}.json")
    return r.ok, f"HTTP {r.status_code}, {len(r.content)} bytes"


def injury_page():
    r = get("https://official.nba.com/nba-injury-report-2026-27-season/")
    return r.ok, f"HTTP {r.status_code}, {len(r.content)} bytes"


def odds_api():
    r = requests.get("https://api.the-odds-api.com/v4/sports", timeout=30)
    return r.status_code in (200, 401), f"HTTP {r.status_code} (no key sent)"


def oddspapi():
    r = requests.get("https://api.oddspapi.io/v4/sports", timeout=30)
    return r.status_code in (200, 401, 403), f"HTTP {r.status_code} (no key sent)"


def espn_scoreboard():
    r = requests.get("https://site.api.espn.com/apis/site/v2/sports/basketball/nba/scoreboard",
                     params={"dates": "20261217"}, timeout=30)
    return r.ok and len(r.json().get("events", [])) == 3, f"HTTP {r.status_code}, {len(r.json().get('events', []))} games"


def espn_summary():
    r = requests.get("https://site.api.espn.com/apis/site/v2/sports/basketball/nba/summary",
                     params={"event": "401910131"}, timeout=30)
    n = sum(len(s["athletes"]) for t in r.json()["boxscore"]["players"] for s in t["statistics"])
    return r.ok and n > 0, f"HTTP {r.status_code}, {n} player rows"


for name, fn in [("ESPN scoreboard", espn_scoreboard), ("ESPN box score", espn_summary), ("cdn schedule", cdn_schedule), ("cdn boxscore", cdn_box), ("injury report page", injury_page),
                 ("The Odds API", odds_api), ("OddsPapi", oddspapi), ("nba_api schedule", nba_api_schedule),
                 ("nba_api boxscore", nba_api_box), ("nba_api game log", nba_api_gamelog)]:
    check(name, fn)
