"""ESPN public scoreboard and box scores: the NBA data source in the cloud (D2, 18 Dec 2026).

stats.nba.com and cdn.nba.com refuse GitHub Actions' servers (probe of 18 Dec 2026: timeouts and HTTP 403);
ESPN's public site API answers. Used when NBA_EDGE_NBA_SOURCE=espn (set in the GitHub workflow); on the
owner's computer the nba_api jobs stay in use. ESPN players are matched to NBA person IDs by name and team,
so every table keeps the NBA IDs. Unmatched players are logged as gaps, never guessed (NFR-03).
"""
from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pandas as pd
import requests

from .config import ROOT, load_config
from .http import save_raw

CFG = load_config()
BASE = "https://site.api.espn.com/apis/site/v2/sports/basketball/nba"
ABBR = {"GS": "GSW", "NO": "NOP", "NY": "NYK", "SA": "SAS", "UTAH": "UTA", "WSH": "WAS"}   # ESPN -> NBA tricode
HIST = ROOT / CFG["paths"]["data_dir"] / "history"
ESPN_ROWS = HIST / "espn_current.csv.gz"     # current-season player rows from ESPN, LeagueGameLog columns
COLS = ["SEASON_ID", "PLAYER_ID", "PLAYER_NAME", "TEAM_ABBREVIATION", "GAME_ID", "GAME_DATE", "MATCHUP", "MIN", "PTS",
        "FGA", "FTA", "FG3A", "FG3M", "TOV", "OREB", "DREB", "REB", "AST", "STL", "BLK"]


def enabled() -> bool:
    return os.environ.get("NBA_EDGE_NBA_SOURCE", "").lower() == "espn"


def tricode(a: str) -> str:
    return ABBR.get(a, a)


def _get(path: str, params: dict) -> dict:
    r = requests.get(f"{BASE}/{path}", params=params, timeout=30)
    r.raise_for_status()
    return r.json()


def scoreboard(date_us: str) -> list[dict]:
    """Games on a US date: ESPN event id, tip-off (UTC), home, away, state (pre / in / post)."""
    body = _get("scoreboard", {"dates": date_us.replace("-", "")})
    out = []
    for e in body.get("events", []):
        c = e["competitions"][0]
        side = {t["homeAway"]: tricode(t["team"]["abbreviation"]) for t in c["competitors"]}
        out.append({"event_id": e["id"], "tip_utc": datetime.fromisoformat(e["date"].replace("Z", "+00:00"))
                    .strftime("%Y-%m-%dT%H:%M:%SZ"), "home": side.get("home"), "away": side.get("away"),
                    "state": c["status"]["type"]["state"], "completed": bool(c["status"]["type"].get("completed"))})
    return out


def box(event_id: str) -> tuple[list[dict], dict]:
    """Player rows of a finished game (played and did-not-play), and the raw response."""
    body = _get("summary", {"event": event_id})
    rows = []
    for team in body.get("boxscore", {}).get("players", []):
        tc = tricode(team["team"]["abbreviation"])
        for st in team.get("statistics", []):
            keys = st["keys"]
            for a in st.get("athletes", []):
                v = dict(zip(keys, a.get("stats") or []))
                made_att = lambda k: [int(x) for x in v[k].split("-")] if v.get(k) and "-" in v[k] else [0, 0]
                fgm, fga = made_att("fieldGoalsMade-fieldGoalsAttempted")
                f3m, f3a = made_att("threePointFieldGoalsMade-threePointFieldGoalsAttempted")
                ftm, fta = made_att("freeThrowsMade-freeThrowsAttempted")
                num = lambda k: int(v[k]) if v.get(k) not in (None, "", "--") else 0
                mins = num("minutes")
                rows.append({"espn_id": a["athlete"]["id"], "name": a["athlete"]["displayName"], "team": tc,
                             "played": int(not a.get("didNotPlay") and mins > 0), "reason": a.get("reason"),
                             "minutes": mins, "points": num("points"), "fga": fga, "fta": fta, "fg3a": f3a, "fg3m": f3m,
                             "tov": num("turnovers"), "oreb": num("offensiveRebounds"), "dreb": num("defensiveRebounds"),
                             "reb": num("rebounds"), "ast": num("assists"), "stl": num("steals"), "blk": num("blocks")})
    return rows, body


def event_for(game, events: list[dict]) -> dict | None:
    return next((e for e in events if e["home"] == game["home"] and e["away"] == game["away"]), None)


# ---------------------------------------------------------------- jobs (cloud versions)

def job_schedule(con) -> None:
    """Update tip-off time and status of the stored schedule from ESPN (yesterday to 3 days ahead)."""
    from .logger import iso, log, utc_now
    now = utc_now()
    changed = 0
    for k in range(-1, 4):
        d = (now - timedelta(hours=5) + timedelta(days=k)).strftime("%Y-%m-%d")
        events = scoreboard(d)
        for g in con.execute("SELECT * FROM games WHERE game_date_us = ?", (d,)).fetchall():
            e = event_for(g, events)
            if e is None:
                log("schedule", "gap", "no ESPN event for this game", g["game_id"])
                continue
            status = 3 if e["completed"] else 2 if e["state"] == "in" else 1
            if (e["tip_utc"], status) != (g["tip_utc"], g["status"]):
                con.execute("UPDATE games SET tip_utc = ?, status = ?, updated_utc = ? WHERE game_id = ?",
                            (e["tip_utc"], status, iso(now), g["game_id"]))
                changed += 1
    con.commit()
    log("schedule", "info", f"ESPN schedule checked; {changed} games updated")


def job_results(con, now: datetime | None = None) -> None:
    """Box scores of finished games without results, matched to NBA player IDs (FR-11 settlement input)."""
    from .logger import iso, log, matcher, rel, upsert_player, utc_now
    now = now or utc_now()
    cutoff = now - timedelta(hours=CFG["logger"]["results_after_hours"])
    todo = con.execute("""SELECT * FROM games g WHERE tip_utc <= ? AND tip_utc >= ? AND NOT EXISTS
                          (SELECT 1 FROM player_games p WHERE p.game_id = g.game_id) ORDER BY tip_utc""",
                       (iso(cutoff), iso(now - timedelta(days=CFG["logger"]["closing_lookback_days"])))).fetchall()
    m = matcher(con)
    cache: dict[str, list] = {}
    for g in todo:
        d = g["game_date_us"]
        cache.setdefault(d, scoreboard(d))
        e = event_for(g, cache[d])
        if e is None or not e["completed"]:
            log("results", "gap", "ESPN has no final box score yet", g["game_id"])
            continue
        rows, body = box(e["event_id"])
        path = save_raw("espn", f"box_{g['game_id']}", body, {"game_id": g["game_id"], "event_id": e["event_id"]},
                        compress=True)
        fetched, unmatched = iso(utc_now()), []
        for r in rows:
            pid, _ = m.match(r["name"], (r["team"],))
            if pid is None:
                unmatched.append(r["name"])
                continue
            if r["played"]:
                upsert_player(con, pid, r["name"], r["team"])
            con.execute("""INSERT OR REPLACE INTO player_games (game_id, player_id, team, minutes, points,
                           played, comment, fetched_utc, raw_path) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                        (g["game_id"], pid, r["team"], r["minutes"] if r["played"] else None,
                         r["points"] if r["played"] else None, r["played"], r["reason"], fetched, rel(path)))
            _append_history(g, r, pid)
        con.commit()
        log("results", "info" if not unmatched else "gap",
            f"{len(rows)} ESPN player rows ({sum(r['played'] for r in rows)} played)"
            + (f"; unmatched: {', '.join(unmatched)}" if unmatched else ""), g["game_id"])


_PENDING: list[dict] = []


def _append_history(g, r: dict, pid: int) -> None:
    """Queue a played row for the current-season history file (LeagueGameLog columns, players who appeared)."""
    if not r["played"]:
        return
    opp = g["away"] if r["team"] == g["home"] else g["home"]
    _PENDING.append({"SEASON_ID": "22026", "PLAYER_ID": pid, "PLAYER_NAME": r["name"], "TEAM_ABBREVIATION": r["team"],
                     "GAME_ID": g["game_id"], "GAME_DATE": g["game_date_us"],
                     "MATCHUP": f"{r['team']} vs. {opp}" if r["team"] == g["home"] else f"{r['team']} @ {opp}",
                     "MIN": r["minutes"], "PTS": r["points"], "FGA": r["fga"], "FTA": r["fta"], "FG3A": r["fg3a"],
                     "FG3M": r["fg3m"], "TOV": r["tov"], "OREB": r["oreb"], "DREB": r["dreb"], "REB": r["reb"],
                     "AST": r["ast"], "STL": r["stl"], "BLK": r["blk"]})
    flush_history()


def flush_history() -> None:
    global _PENDING
    if not _PENDING:
        return
    new = pd.DataFrame(_PENDING, columns=COLS)
    old = pd.read_csv(ESPN_ROWS, dtype={"GAME_ID": str}) if ESPN_ROWS.exists() else pd.DataFrame(columns=COLS)
    both = pd.concat([old, new], ignore_index=True).drop_duplicates(["GAME_ID", "PLAYER_ID"], keep="last")
    HIST.mkdir(parents=True, exist_ok=True)
    both.to_csv(ESPN_ROWS, index=False)
    _PENDING = []


def current_season_raw(nba_raw: pd.DataFrame | None) -> pd.DataFrame:
    """The current season's LeagueGameLog rows: the last nba_api download plus ESPN rows for later games."""
    esp = pd.read_csv(ESPN_ROWS, dtype={"GAME_ID": str}) if ESPN_ROWS.exists() else pd.DataFrame(columns=COLS)
    if nba_raw is None or not len(nba_raw):
        return esp
    nba_raw = nba_raw.copy()
    nba_raw["GAME_ID"] = nba_raw["GAME_ID"].astype(str).str.zfill(10)
    esp = esp[~esp["GAME_ID"].astype(str).str.zfill(10).isin(set(nba_raw["GAME_ID"]))]
    return pd.concat([nba_raw, esp[[c for c in esp.columns if c in nba_raw.columns]]], ignore_index=True)
