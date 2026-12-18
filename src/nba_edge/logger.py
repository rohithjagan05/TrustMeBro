"""Phase 1 data logger (FR-01, FR-02, NFR-03, NFR-04).

Jobs: schedule, injuries, pick-odds, results, closing, rematch.
Groups: `pick` (before tip-off), `settle` (once a day), `run` (everything).
Every missing piece is written to the run log with a reason (data/run_log.jsonl).

Usage: .venv/Scripts/python -m nba_edge.logger pick|settle|run|<job> [--window MIN]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sqlite3
import time
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests

from . import db as dbmod
from .config import ROOT, get_secret, load_config
from .http import get, save_raw, utc_now
from .injuries import game_date_iso, parse_pdf, player_rows, report_time_from_url
from .names import Matcher

CFG = load_config()
UA = {"User-Agent": "Mozilla/5.0"}


# ---------------------------------------------------------------- helpers

def iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_utc(s: str) -> datetime:
    return datetime.fromisoformat(s.replace("Z", "+00:00")).astimezone(timezone.utc)


def log(job: str, level: str, msg: str, game_id: str | None = None, **extra) -> None:
    """level: info, gap (data missing, with reason) or error."""
    path = ROOT / CFG["paths"]["run_log"]
    path.parent.mkdir(parents=True, exist_ok=True)
    rec = {"utc": iso(utc_now()), "job": job, "level": level, "game_id": game_id, "msg": msg, **extra}
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(rec) + "\n")
    print(f"[{job}] {level}: {msg}" + (f" ({game_id})" if game_id else ""))


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def rel(path: Path) -> str:
    return path.relative_to(ROOT).as_posix()


_TEAMS = None


def team_tricode(name: str) -> str | None:
    """Map a full or short team name ('Los Angeles Lakers', 'LA Clippers') to a tricode."""
    global _TEAMS
    if _TEAMS is None:
        from nba_api.stats.static import teams
        _TEAMS = teams.get_teams()
    n = name.lower().strip()
    for t in _TEAMS:
        if n in (t["full_name"].lower(), t["abbreviation"].lower()) or n.endswith(" " + t["nickname"].lower()):
            return t["abbreviation"]
    return None


def matcher(con) -> Matcher:
    return Matcher(con.execute("SELECT player_id, full_name, team FROM players").fetchall())


def upsert_player(con, pid: int, full: str, team: str | None) -> None:
    from .names import name_key
    con.execute("""INSERT INTO players (player_id, full_name, name_key, team, updated_utc)
                   VALUES (?, ?, ?, ?, ?)
                   ON CONFLICT(player_id) DO UPDATE SET full_name=excluded.full_name,
                   name_key=excluded.name_key, team=COALESCE(excluded.team, players.team),
                   updated_utc=excluded.updated_utc""",
                (int(pid), full, name_key(full), team or None, iso(utc_now())))


# ---------------------------------------------------------------- schedule

def job_schedule(con) -> None:
    """Refresh the season schedule and the current player list from nba_api."""
    from nba_api.stats.endpoints import commonallplayers, scheduleleaguev2

    season = CFG["logger"].get("season", "2026-27")
    sched = scheduleleaguev2.ScheduleLeagueV2(league_id="00", season=season, timeout=60)
    save_raw("nba_api", f"schedule_{season}", sched.get_dict())
    df = sched.get_data_frames()[0]
    df = df[df["gameId"].str[:3].isin(CFG["logger"]["game_id_prefixes"])]
    now = iso(utc_now())
    for r in df.itertuples():
        con.execute("""INSERT INTO games (game_id, game_date_us, tip_utc, home, away, status, updated_utc)
                       VALUES (?, ?, ?, ?, ?, ?, ?)
                       ON CONFLICT(game_id) DO UPDATE SET game_date_us=excluded.game_date_us,
                       tip_utc=excluded.tip_utc, status=excluded.status, updated_utc=excluded.updated_utc""",
                    (r.gameId, datetime.strptime(r.gameDate[:10], "%m/%d/%Y").date().isoformat(),
                     r.gameDateTimeUTC, r.homeTeam_teamTricode, r.awayTeam_teamTricode,
                     int(r.gameStatus), now))
    time.sleep(1)
    cap = commonallplayers.CommonAllPlayers(is_only_current_season=1, season=season, timeout=60)
    save_raw("nba_api", f"players_{season}", cap.get_dict())
    pl = cap.get_data_frames()[0]
    for r in pl.itertuples():
        upsert_player(con, r.PERSON_ID, r.DISPLAY_FIRST_LAST, r.TEAM_ABBREVIATION)
    con.commit()
    log("schedule", "info", f"{len(df)} games and {len(pl)} current players refreshed")


# ---------------------------------------------------------------- injuries

def job_injuries(con, max_reports: int = 200, links: list[str] | None = None) -> None:
    """Download every listed injury report not yet stored, and store its player rows."""
    if links is None:
        page = CFG["injury_report"]["season_page"]
        html = requests.get(page, headers=UA, timeout=30).text
        links = re.findall(r"https?://[^\"' ]+Injury-Report_[^\"' ]+\.pdf", html)
    links = sorted(set(links), key=report_time_from_url)
    raw_dir = ROOT / CFG["paths"]["raw_dir"] / "injury_report"
    raw_dir.mkdir(parents=True, exist_ok=True)
    m = matcher(con)
    new = 0
    for url in links:
        name = url.rsplit("/", 1)[1]
        path = raw_dir / name
        if path.exists():
            continue
        if new >= max_reports:
            break
        r = requests.get(url, headers=UA, timeout=60)
        if r.status_code != 200 or r.content[:4] != b"%PDF":
            log("injuries", "gap", f"{name}: HTTP {r.status_code}, not a PDF")
            continue
        path.write_bytes(r.content)
        rt = iso(report_time_from_url(url))
        fetched = iso(utc_now())
        players, other = player_rows(parse_pdf(r.content))
        unmatched = []
        for p in players:
            team = team_tricode(p["team"]) or p["team"]
            teams = tuple(t for t in re.split(r"@", p["matchup"] or "") if t)
            pid, how = m.match(p["player"], teams)
            if pid is None:
                unmatched.append(f"{p['player']} ({team}): {how}")
            con.execute("""INSERT OR IGNORE INTO injuries (report_time_utc, game_date_us, matchup, team,
                           player_name_raw, player_id, status, reason, fetched_utc, raw_path)
                           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                        (rt, game_date_iso(p["game_date"]), p["matchup"], team, p["player"], pid,
                         p["status"], p["reason"], fetched, rel(path)))
        con.commit()
        new += 1
        not_sub = sum(1 for o in other if o.get("reason") == "NOT YET SUBMITTED")
        log("injuries", "info", f"{name}: {len(players)} player rows, {not_sub} teams not yet submitted, "
                                f"{len(unmatched)} unmatched names", unmatched=unmatched)
        time.sleep(0.5)
    if new == 0:
        log("injuries", "info", "no new reports")


def job_injuries_backfill(con, now: datetime | None = None) -> None:
    """Fallback: fetch 15-minute reports missed in the last hours (older PDFs stay online)."""
    now = now or utc_now()
    hours = CFG["logger"]["injury_backfill_hours"]
    raw_dir = ROOT / CFG["paths"]["raw_dir"] / "injury_report"
    raw_dir.mkdir(parents=True, exist_ok=True)
    missing_file = ROOT / CFG["paths"]["data_dir"] / "injury_reports_not_published.txt"
    known_missing = set(missing_file.read_text().split()) if missing_file.exists() else set()
    from .injuries import ET
    t = (now - timedelta(hours=hours)).astimezone(ET).replace(second=0, microsecond=0)
    t = t.replace(minute=t.minute - t.minute % 15)
    end = (now - timedelta(hours=1)).astimezone(ET)      # the newest slots may not be published yet
    slots = []
    while t <= end:
        name = f"Injury-Report_{t:%Y-%m-%d_%I_%M%p}.pdf"
        if not (raw_dir / name).exists() and name not in known_missing:
            slots.append(name)
        t += timedelta(minutes=15)
    if not slots:
        log("injuries-backfill", "info", "no missed reports")
        return
    urls, not_pub = [], []
    for name in slots:
        url = f"https://ak-static.cms.nba.com/referee/injury/{name}"
        r = requests.head(url, headers=UA, timeout=30)
        (urls if r.status_code == 200 else not_pub).append(url if r.status_code == 200 else name)
        time.sleep(0.3)
    with open(missing_file, "a") as f:
        f.writelines(n + "\n" for n in not_pub)
    if urls:
        job_injuries(con, links=urls)
    log("injuries-backfill", "info", f"{len(urls)} missed reports fetched; {len(not_pub)} slots had no report")


# ---------------------------------------------------------------- pick-time odds (The Odds API)

def parse_event_odds(body: dict, market: str) -> list[dict]:
    """Rows with both Over and Under at the same line, per bookmaker and player."""
    rows = []
    for b in body.get("bookmakers", []):
        for mk in b.get("markets", []):
            if mk.get("key") != market:
                continue
            pairs: dict[tuple, dict] = {}
            for o in mk.get("outcomes", []):
                if o.get("point") is None or o.get("name") not in ("Over", "Under"):
                    continue
                pairs.setdefault((o.get("description"), float(o["point"])), {})[o["name"]] = o["price"]
            for (player, line), s in pairs.items():
                if player and "Over" in s and "Under" in s:
                    rows.append({"bookmaker": b["key"], "player": player, "line": line,
                                 "over": float(s["Over"]), "under": float(s["Under"]),
                                 "price_time": mk.get("last_update") or b.get("last_update")})
    return rows


def job_pick_odds(con, window_min: int | None = None, now: datetime | None = None) -> None:
    oc = CFG["odds_api"]
    key = get_secret("ODDS_API_KEY")
    if not key:
        log("pick-odds", "error", "ODDS_API_KEY missing from .env; no odds taken")
        return
    now = now or utc_now()
    window = timedelta(minutes=window_min or oc["pick_window_minutes"])
    # Due: tips off within the window and has no snapshot taken inside the window yet.
    due = [g for g in con.execute("""SELECT * FROM games WHERE status = 1 AND tip_utc > ? AND tip_utc <= ?
                                     ORDER BY tip_utc""", (iso(now), iso(now + window))).fetchall()
           if not con.execute("""SELECT 1 FROM odds_snapshots WHERE game_id = ? AND source = 'odds_api'
                                 AND snapshot_type = 'pick' AND fetched_utc >= ?""",
                              (g["game_id"], iso(parse_utc(g["tip_utc"]) - window))).fetchone()]
    if not due:
        log("pick-odds", "info", f"no games tip off in the next {window} without a snapshot")
        return
    base = f"{oc['base_url']}/sports/{oc['sport']}"
    r = get("odds_api", f"{base}/events", {}, "apiKey", key)          # free
    if r.status_code != 200:
        log("pick-odds", "error", f"/events HTTP {r.status_code}; no odds taken")
        return
    events = r.json()
    used = int(r.headers.get("x-requests-used", 0))
    cost = len(oc["markets"]) * len(oc["regions"])
    m = matcher(con)
    for g in due:
        ev = next((e for e in events if team_tricode(e["home_team"]) == g["home"]
                   and team_tricode(e["away_team"]) == g["away"]
                   and abs(parse_utc(e["commence_time"]) - parse_utc(g["tip_utc"])) < timedelta(hours=3)), None)
        if ev is None:
            log("pick-odds", "gap", "no matching Odds API event", g["game_id"])
            continue
        if used + cost > oc["monthly_budget"]:
            log("pick-odds", "gap", f"monthly budget reached ({used} of {oc['monthly_budget']} credits); "
                                    "no snapshot (NFR-04)", g["game_id"])
            continue
        time.sleep(1)
        r = get("odds_api", f"{base}/events/{ev['id']}/odds",
                {"regions": ",".join(oc["regions"]), "markets": ",".join(oc["markets"]),
                 "oddsFormat": oc["odds_format"]}, "apiKey", key)
        used = int(r.headers.get("x-requests-used", used))
        if r.status_code != 200:
            log("pick-odds", "gap", f"event odds HTTP {r.status_code}", g["game_id"])
            continue
        body = r.json()
        path = save_raw("odds_api", f"pick_{g['game_id']}", body,
                        {"game_id": g["game_id"], "credits_used": used})
        digest, fetched = sha256(path), iso(utc_now())
        con.execute("UPDATE games SET odds_api_event_id = ? WHERE game_id = ?", (ev["id"], g["game_id"]))
        rows = parse_event_odds(body, oc["markets"][0])
        if not rows:
            log("pick-odds", "gap", "no player points prices offered yet", g["game_id"])
            continue
        for x in rows:
            pid, _ = m.match(x["player"], (g["home"], g["away"]))
            con.execute("""INSERT OR IGNORE INTO odds_snapshots (source, snapshot_type, game_id, bookmaker,
                           market, player_name_raw, player_id, line, over_price, under_price, price_time_utc,
                           fetched_utc, raw_path, raw_sha256)
                           VALUES ('odds_api', 'pick', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                        (g["game_id"], x["bookmaker"], oc["markets"][0], x["player"], pid, x["line"],
                         x["over"], x["under"], x["price_time"], fetched, rel(path), digest))
        con.commit()
        books = len({x["bookmaker"] for x in rows})
        log("pick-odds", "info", f"{len(rows)} lines from {books} books; {used} credits used this month",
            g["game_id"])


# ---------------------------------------------------------------- results (nba_api box scores)

def minutes_value(s: str) -> float | None:
    if not s or not str(s).strip():
        return None
    mm, _, ss = str(s).partition(":")
    return int(mm) + (int(ss) if ss else 0) / 60


def job_results(con, now: datetime | None = None) -> None:
    from nba_api.stats.endpoints import boxscoretraditionalv3

    now = now or utc_now()
    cutoff = now - timedelta(hours=CFG["logger"]["results_after_hours"])
    todo = con.execute("""SELECT game_id FROM games g WHERE tip_utc <= ? AND tip_utc >= ?
                          AND NOT EXISTS (SELECT 1 FROM player_games p WHERE p.game_id = g.game_id)
                          ORDER BY tip_utc""",
                       (iso(cutoff), iso(now - timedelta(days=CFG["logger"]["closing_lookback_days"])))).fetchall()
    for (gid,) in todo:
        time.sleep(1)
        try:
            box = boxscoretraditionalv3.BoxScoreTraditionalV3(game_id=gid, timeout=60)
            df = box.get_data_frames()[0]
        except Exception as exc:  # nba_api raises on empty or malformed payloads
            log("results", "gap", f"box score not available: {type(exc).__name__}", gid)
            continue
        if df.empty:
            log("results", "gap", "box score empty (not published yet)", gid)
            continue
        path = save_raw("nba_api", f"boxscore_{gid}", box.get_dict(), {"game_id": gid})
        fetched = iso(utc_now())
        for r in df.itertuples():
            mins = minutes_value(r.minutes)
            upsert_player(con, r.personId, f"{r.firstName} {r.familyName}".strip(), r.teamTricode)
            con.execute("""INSERT OR REPLACE INTO player_games (game_id, player_id, team, minutes, points,
                           played, comment, fetched_utc, raw_path) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                        (gid, int(r.personId), r.teamTricode, mins, int(r.points) if mins else None,
                         1 if mins else 0, (r.comment or "").strip() or None, fetched, rel(path)))
        con.commit()
        log("results", "info", f"{len(df)} player rows ({int((df['minutes'].astype(str).str.strip() != '').sum())} played)", gid)


# ---------------------------------------------------------------- closing lines (OddsPapi)

class OddsPapi:
    WAIT = {"historical-odds": 3.2, "odds": 0.3}

    def __init__(self):
        self.key = get_secret("ODDSPAPI_KEY")
        self.base = CFG["oddspapi"]["base_url"]
        self.last: dict[str, float] = {}

    def call(self, path: str, params: dict):
        wait = self.WAIT.get(path, 0.6)
        gap = time.time() - self.last.get(path, 0)
        if gap < wait:
            time.sleep(wait - gap)
        r = get("oddspapi", f"{self.base}/{path}", params, "apiKey", self.key)
        self.last[path] = time.time()
        return r

    def cached(self, path: str, params: dict, name: str, max_age_days: float):
        """Reference data (markets, players) is cached locally to save requests."""
        f = ROOT / CFG["paths"]["data_dir"] / f"oddspapi_{name}.json"
        if f.exists() and time.time() - f.stat().st_mtime < max_age_days * 86400:
            return json.loads(f.read_text(encoding="utf-8"))
        r = self.call(path, params)
        r.raise_for_status()
        f.write_text(r.text, encoding="utf-8")
        save_raw("oddspapi", name, r.json())
        return r.json()


def closing_lines(hist: dict, markets: dict, tip: datetime) -> list[dict]:
    """Last price before `tip` for each player/line where Over and Under were both active.

    Pass tip-off for closing lines, or an earlier time to rebuild the prices as they stood then."""
    rows = []
    for book, b in hist.get("bookmakers", {}).items():
        for mid, mk in b.get("markets", {}).items():
            d = markets.get(mid)
            if not d:
                continue
            sides: dict[str, dict] = {}
            for oid, o in mk.get("outcomes", {}).items():
                side = next((x["outcomeName"] for x in d["outcomes"] if str(x["outcomeId"]) == oid), None)
                for pid, prices in o.get("players", {}).items():
                    pre = [p for p in prices if parse_utc(p["createdAt"]) < tip]
                    if pre and pre[-1]["active"] and side in ("Over", "Under"):
                        sides.setdefault(pid, {})[side] = pre[-1]
            for pid, s in sides.items():
                if len(s) == 2:
                    rows.append({"bookmaker": book, "market_id": mid, "player_id": pid, "line": float(d["handicap"]),
                                 "over": float(s["Over"]["price"]), "under": float(s["Under"]["price"]),
                                 "price_time": max(s["Over"]["createdAt"], s["Under"]["createdAt"])})
    return rows


def job_closing(con, now: datetime | None = None) -> None:
    api = OddsPapi()
    if not api.key:
        log("closing", "error", "ODDSPAPI_KEY missing from .env; no closing lines")
        return
    now = now or utc_now()
    lb = CFG["logger"]["closing_lookback_days"]
    todo = con.execute("""SELECT * FROM games g WHERE tip_utc <= ? AND tip_utc >= ?
                          AND (NOT EXISTS (SELECT 1 FROM odds_snapshots s WHERE s.game_id = g.game_id
                                               AND s.source = 'oddspapi' AND s.snapshot_type = 'closing')
                               OR NOT EXISTS (SELECT 1 FROM odds_snapshots s WHERE s.game_id = g.game_id
                                              AND s.snapshot_type IN ('pick', 'backfill')))
                          ORDER BY tip_utc""",
                       (iso(now - timedelta(hours=CFG["logger"]["results_after_hours"])),
                        iso(now - timedelta(days=lb)))).fetchall()
    if not todo:
        log("closing", "info", "no finished games without closing lines")
        return
    oc = CFG["oddspapi"]
    frm = min(parse_utc(g["tip_utc"]) for g in todo) - timedelta(days=1)
    tournaments = [oc["nba_tournament_id"]]
    if any(g["game_id"].startswith("006") for g in todo):
        tournaments.append(oc["cup_final_tournament_id"])
    fixtures = []
    for tid in tournaments:
        r = api.call("fixtures", {"tournamentId": tid, "statusId": 2,
                                  "from": frm.date().isoformat(), "to": (now + timedelta(days=1)).date().isoformat()})
        if r.status_code != 200:
            log("closing", "error", f"/fixtures HTTP {r.status_code} (tournament {tid})")
            continue
        fixtures += r.json()
        save_raw("oddspapi", f"fixtures_finished_{tid}", r.json())
    remember_teams(fixtures)
    markets = {str(m["marketId"]): m for m in api.cached("markets", {"sportId": oc["sport_id"]}, "markets", 7)
               if m.get("marketType") == "playertotals-points" and m.get("period") == "result"}
    players = api.cached("players", {"sportId": oc["sport_id"], "tournamentId": oc["nba_tournament_id"]},
                         "players", 1)
    outcome_ids = ",".join(str(o["outcomeId"]) for m in markets.values() for o in m["outcomes"])
    names = {str(p["playerId"]): p["playerName"] for t in players["participants"].values() for p in t["players"]}
    m = matcher(con)
    for g in todo:
        fx = next((f for f in fixtures if team_tricode(f.get("participant1Name", "")) in (g["home"], g["away"])
                   and team_tricode(f.get("participant2Name", "")) in (g["home"], g["away"])
                   and abs(parse_utc(f["startTime"]) - parse_utc(g["tip_utc"])) < timedelta(hours=3)), None)
        if fx is None:
            log("closing", "gap", "no finished OddsPapi fixture matched", g["game_id"])
            continue
        tip = parse_utc(fx.get("trueStartTime") or fx["startTime"])
        con.execute("UPDATE games SET oddspapi_fixture_id = ?, true_tip_utc = ? WHERE game_id = ?",
                    (fx["fixtureId"], iso(tip), g["game_id"]))
        # Only full-game player points outcomes: the unfiltered response is ~130 MB per game.
        r = api.call("historical-odds", {"fixtureId": fx["fixtureId"], "bookmakers": ",".join(oc["closing_bookmakers"]),
                                         "outcomeId": outcome_ids})
        if r.status_code != 200:
            log("closing", "gap", f"historical-odds HTTP {r.status_code}", g["game_id"])
            continue
        hist = r.json()
        path = save_raw("oddspapi", f"historical_{g['game_id']}", hist, {"game_id": g["game_id"],
                        "fixture_id": fx["fixtureId"], "outcome_filter": "playertotals-points, period result"},
                        compress=True)
        digest, fetched = sha256(path), iso(utc_now())
        rows = closing_lines(hist, markets, tip)
        if not rows:
            log("closing", "gap", "no pre-tip player points lines with both sides", g["game_id"])
            con.commit()
            continue

        def store(kind, xs):
            for x in xs:
                raw_name = names.get(x["player_id"], f"oddspapi:{x['player_id']}")
                pid, _ = m.match(raw_name, (g["home"], g["away"]))
                con.execute("""INSERT OR IGNORE INTO odds_snapshots (source, snapshot_type, game_id, bookmaker,
                               market, player_name_raw, player_id, line, over_price, under_price, price_time_utc,
                               fetched_utc, raw_path, raw_sha256)
                               VALUES ('oddspapi', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                            (kind, g["game_id"], x["bookmaker"], f"playertotals-points:{x['market_id']}", raw_name,
                             pid, x["line"], x["over"], x["under"], iso(parse_utc(x["price_time"])),
                             fetched, rel(path), digest))

        has_closing = con.execute("""SELECT 1 FROM odds_snapshots WHERE game_id = ? AND source = 'oddspapi'
                                     AND snapshot_type = 'closing' LIMIT 1""", (g["game_id"],)).fetchone()
        if not has_closing:
            store("closing", rows)
        has_pick = con.execute("""SELECT 1 FROM odds_snapshots WHERE game_id = ? AND snapshot_type = 'pick'
                                  LIMIT 1""", (g["game_id"],)).fetchone()
        if not has_pick:   # fallback: the PC was off at pick time
            mins = CFG["logger"]["backfill_minutes_before_tip"]
            back = closing_lines(hist, markets, tip - timedelta(minutes=mins))
            store("backfill", back)
            log("closing", "gap", f"no pick-time snapshot (PC off or job missed); backfilled {len(back)} lines "
                                  f"as of {mins} min before tip-off from OddsPapi history", g["game_id"])
        con.commit()
        by_book = {}
        for x in rows:
            by_book[x["bookmaker"]] = by_book.get(x["bookmaker"], 0) + 1
        log("closing", "info", f"{len(rows)} closing lines {by_book}", g["game_id"])
    acct = api.call("account", {})
    if acct.status_code == 200:
        sub = acct.json()["subscriptions"][0]
        log("closing", "info", f"OddsPapi requests used this month: {sub['request_count']} of {sub['request_limit']}")


# ---------------------------------------------------------------- early odds, the evening before (OddsPapi)

TEAMS_CACHE = ROOT / CFG["paths"]["data_dir"] / "oddspapi_teams.json"
EARLY_STATE = ROOT / CFG["paths"]["data_dir"] / "early_state.json"


def remember_teams(fixtures: list[dict]) -> dict[str, str]:
    """OddsPapi participant ID -> tricode, learned from any /fixtures response (team IDs do not change)."""
    known = json.loads(TEAMS_CACHE.read_text(encoding="utf-8")) if TEAMS_CACHE.exists() else {}
    for f in fixtures:
        for i in ("1", "2"):
            pid, name = f.get(f"participant{i}Id"), f.get(f"participant{i}Name")
            if pid is not None and name and team_tricode(name):
                known[str(pid)] = team_tricode(name)
    TEAMS_CACHE.parent.mkdir(parents=True, exist_ok=True)
    TEAMS_CACHE.write_text(json.dumps(known, indent=1, sort_keys=True), encoding="utf-8")
    return known


def parse_bulk_points(fixture: dict, book: str, markets: dict) -> list[dict]:
    """Player points lines in one fixture of an /odds-by-tournaments response where both sides are active."""
    rows = []
    for mid, mk in (fixture.get("bookmakerOdds", {}).get(book, {}).get("markets") or {}).items():
        d = markets.get(str(mid))
        if not d:
            continue
        side_of = {str(o["outcomeId"]): o["outcomeName"] for o in d["outcomes"]}
        sides: dict[str, dict] = {}
        for oid, o in (mk.get("outcomes") or {}).items():
            side = side_of.get(str(oid))
            for pid, p in (o.get("players") or {}).items():
                if side in ("Over", "Under") and p.get("active") and p.get("price"):
                    sides.setdefault(str(pid), {})[side] = p
        for pid, s in sides.items():
            if len(s) == 2 and s["Over"]["price"] > 1 and s["Under"]["price"] > 1:
                rows.append({"bookmaker": book, "market_id": str(mid), "player": s["Over"].get("playerName") or
                             f"oddspapi:{pid}", "line": float(d["handicap"]), "over": float(s["Over"]["price"]),
                             "under": float(s["Under"]["price"]),
                             "price_time": max(s["Over"]["changedAt"], s["Under"]["changedAt"])})
    return rows


def early_due(con, now: datetime, state: dict) -> dict[str, list]:
    """US date -> games still lacking early odds, for dates whose first try time has come."""
    ec = CFG["early"]
    games = con.execute("""SELECT * FROM games g WHERE status = 1 AND tip_utc > ? AND tip_utc <= ?
                           AND NOT EXISTS (SELECT 1 FROM odds_snapshots s WHERE s.game_id = g.game_id
                                           AND s.snapshot_type IN ('early', 'pick')) ORDER BY tip_utc""",
                        (iso(now + timedelta(minutes=CFG["odds_api"]["pick_window_minutes"])),
                         iso(now + timedelta(hours=30)))).fetchall()
    out: dict[str, list] = {}
    for g in games:
        out.setdefault(g["game_date_us"], []).append(g)
    due = {}
    for d, gs in out.items():
        first = min(parse_utc(g["tip_utc"]) for g in gs)
        tries = state.get(d, [])
        if now < first - timedelta(hours=ec["hours_before_first_tip"]) or len(tries) >= ec["max_tries_per_date"]:
            continue
        if tries and now < parse_utc(tries[-1]) + timedelta(hours=ec["retry_after_hours"]):
            continue
        due[d] = gs
    return due


def job_early_odds(con, now: datetime | None = None) -> None:
    """FR-16 early picks: player points lines the evening before (IST), from OddsPapi's free live odds.

    One /odds-by-tournaments request per bookmaker covers every NBA game with odds. Stored as snapshot_type
    'early': used only for early FR-16 picks, never for a bet (ledger.lock_pick accepts only 'pick')."""
    api = OddsPapi()
    if not api.key:
        log("early-odds", "error", "ODDSPAPI_KEY missing from .env; no early odds")
        return
    now = now or utc_now()
    state = json.loads(EARLY_STATE.read_text(encoding="utf-8")) if EARLY_STATE.exists() else {}
    due = early_due(con, now, state)
    if not due:
        log("early-odds", "info", "no game date due early odds")
        return
    oc, ec = CFG["oddspapi"], CFG["early"]
    acct = api.call("account", {})
    used = acct.json()["subscriptions"][0]["request_count"] if acct.status_code == 200 else None
    books = oc["closing_bookmakers"]
    if used is None:
        log("early-odds", "error", f"OddsPapi account check failed (HTTP {acct.status_code}; 401 = key rejected): "
                                   "no early odds, tries not used")
        return
    if used + len(books) > ec["request_budget"]:
        log("early-odds", "gap", f"OddsPapi requests used {used}; early budget {ec['request_budget']}: "
                                 "no early odds (NFR-04)")
        return
    for d in due:
        state.setdefault(d, []).append(iso(now))
    EARLY_STATE.write_text(json.dumps(state, indent=1), encoding="utf-8")
    markets = {str(m["marketId"]): m for m in api.cached("markets", {"sportId": oc["sport_id"]}, "markets", 7)
               if m.get("marketType") == "playertotals-points" and m.get("period") == "result"}
    teams = remember_teams([])
    want = [g for gs in due.values() for g in gs]
    m = matcher(con)
    stored: Counter = Counter()
    for book in books:
        r = api.call("odds-by-tournaments", {"bookmaker": book, "tournamentIds": oc["nba_tournament_id"]})
        if r.status_code != 200:
            log("early-odds", "gap", f"odds-by-tournaments HTTP {r.status_code} ({book})")
            continue
        body = r.json()
        path = save_raw("oddspapi", f"early_{book}", body, {"bookmaker": book}, compress=True)
        digest, fetched = sha256(path), iso(utc_now())
        if any(str(f.get(k)) not in teams for f in body for k in ("participant1Id", "participant2Id")):
            fr = api.call("fixtures", {"tournamentId": oc["nba_tournament_id"], "from": now.date().isoformat(),
                                       "to": (now + timedelta(days=2)).date().isoformat()})
            if fr.status_code == 200:
                teams = remember_teams(fr.json())
        for g in want:
            fx = next((f for f in body if {teams.get(str(f.get("participant1Id"))),
                                           teams.get(str(f.get("participant2Id")))} == {g["home"], g["away"]}
                       and abs(parse_utc(f["startTime"]) - parse_utc(g["tip_utc"])) < timedelta(hours=3)), None)
            if fx is None:
                continue
            for x in parse_bulk_points(fx, book, markets):
                pid, _ = m.match(x["player"], (g["home"], g["away"]))
                con.execute("""INSERT OR IGNORE INTO odds_snapshots (source, snapshot_type, game_id, bookmaker,
                               market, player_name_raw, player_id, line, over_price, under_price, price_time_utc,
                               fetched_utc, raw_path, raw_sha256)
                               VALUES ('oddspapi', 'early', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                            (g["game_id"], book, f"playertotals-points:{x['market_id']}", x["player"], pid,
                             x["line"], x["over"], x["under"], iso(parse_utc(x["price_time"])), fetched,
                             rel(path), digest))
                stored[g["game_id"]] += 1
        con.commit()
    for g in want:
        log("early-odds", "info" if stored[g["game_id"]] else "gap",
            f"{stored[g['game_id']]} early lines" if stored[g["game_id"]] else "no early lines offered yet",
            g["game_id"])


# ---------------------------------------------------------------- re-match names

def job_rematch(con) -> None:
    """Fill player_id where a name was unmatched, e.g. after adding an alias."""
    m = matcher(con)
    fixed = left = 0
    for table, teams_sql in (("odds_snapshots", "SELECT home, away FROM games WHERE game_id = ?"),
                             ("injuries", None)):
        key = "game_id" if table == "odds_snapshots" else "matchup"
        for rowid, name, k in con.execute(f"SELECT rowid, player_name_raw, {key} FROM {table} "
                                          "WHERE player_id IS NULL").fetchall():
            teams = tuple(con.execute(teams_sql, (k,)).fetchone()) if teams_sql else tuple(k.split("@"))
            pid, how = m.match(name, teams)
            if pid is None:
                left += 1
                continue
            con.execute(f"UPDATE {table} SET player_id = ? WHERE rowid = ?", (pid, rowid))
            fixed += 1
    con.commit()
    log("rematch", "info" if left == 0 else "gap", f"{fixed} names newly matched, {left} still unmatched")


# ---------------------------------------------------------------- Phase 2: decide, settle, report

def job_decide(con, now: datetime | None = None) -> None:
    """Run the comparison portfolios for games with a live pick snapshot, before tip-off (FR-10, FR-13)."""
    from .portfolios import decide_game
    now = now or utc_now()
    window = timedelta(minutes=CFG["odds_api"]["pick_window_minutes"])
    max_age = timedelta(minutes=CFG["portfolio"]["max_snapshot_age_minutes"])
    games = con.execute("""SELECT * FROM games WHERE tip_utc > ? AND tip_utc <= ?""",
                        (iso(now), iso(now + window))).fetchall()
    dec = ROOT / CFG["paths"]["data_dir"] / "decisions"
    for g in games:
        if (dec / g["game_date_us"] / f"{g['game_id']}.json").exists():
            continue
        last = con.execute("""SELECT MAX(fetched_utc) FROM odds_snapshots WHERE game_id = ?
                              AND snapshot_type = 'pick'""", (g["game_id"],)).fetchone()[0]
        if last is None or parse_utc(last) < now - max_age:
            log("decide", "gap", f"no bet: latest pick-time odds {'missing' if last is None else 'taken ' + last} "
                                 f"are older than {max_age} (NFR-03)", g["game_id"])
            continue
        r = decide_game(con, g, iso(now))
        sel = {pf: sum(1 for x in r[pf] if x.get("selected")) for pf in ("market_only", "random")}
        log("decide", "info", f"{r['candidates']} candidates; bets placed {sel}", g["game_id"])


def job_settle_picks(con, now: datetime | None = None) -> None:
    """Settle open picks in both books once the box score is in (FR-11, FR-15, void rule of 17 Dec 2026)."""
    from .ledger import BOOKS, settle_pick
    for book, (P, L) in BOOKS.items():
        open_picks = con.execute(f"""SELECT p.* FROM {P} p WHERE NOT EXISTS
                                     (SELECT 1 FROM {L} l WHERE l.pick_id = p.pick_id AND l.kind != 'stake')""").fetchall()
        done = Counter()
        for p in open_picks:
            if not con.execute("SELECT 1 FROM player_games WHERE game_id = ?", (p["game_id"],)).fetchone():
                continue                                      # box score not in yet
            r = con.execute("SELECT points, played FROM player_games WHERE game_id = ? AND player_id = ?",
                            (p["game_id"], p["player_id"])).fetchone()
            res = settle_pick(con, p, r["points"] if r else None, bool(r and r["played"]), iso(utc_now()), book=book)
            done[res] += 1
        con.commit()
        log("settle-picks", "info", f"{book}: settled {dict(done) or 'nothing'}; "
                                    f"{len(open_picks) - sum(done.values())} still open")


def job_report(con, now: datetime | None = None) -> None:
    from .report import write
    now = now or utc_now()
    dates = [r[0] for r in con.execute("""SELECT DISTINCT game_date_us FROM games WHERE tip_utc <= ?
                                          ORDER BY game_date_us DESC LIMIT 2""",
                                       (iso(now + timedelta(hours=12)),))]
    for d in dates:
        log("report", "info", f"wrote {rel(write(con, d))}")


# ---------------------------------------------------------------- CLI

def job_history(con) -> None:
    """Refresh the current season's game logs used by the model's features (FR-02, FR-14)."""
    from .history import build
    pg, _ = build(refresh_current=True)
    log("history", "info", f"history refreshed: {len(pg)} player-game rows, last game date {pg['game_date'].max()}")


def job_notify(con, now: datetime | None = None) -> None:
    from .notify import job_notify as run
    run(con, now)


def job_backup(con) -> None:
    """Daily local backup of data/ (owner decision, 17 Dec 2026)."""
    from .backup import run
    out = run()
    log("backup", "info", f"backup written: {out} ({out.stat().st_size // 1_000_000} MB)")


def job_board(con, now: datetime | None = None) -> None:
    from .board import job_board as run
    run(con, now)


def job_model_only(con, now: datetime | None = None) -> None:
    from .model_only import job_model_only as run
    run(con, now)


JOBS = {"schedule": job_schedule, "injuries": job_injuries, "pick-odds": job_pick_odds,
        "results": job_results, "closing": job_closing, "injuries-backfill": job_injuries_backfill,
        "rematch": job_rematch, "decide": job_decide, "settle-picks": job_settle_picks, "report": job_report,
        "history": job_history, "board": job_board,
        "model-only": job_model_only, "backup": job_backup,
        "notify": job_notify, "early-odds": job_early_odds}
# pick: run often before tip-off (free calls plus 1 Odds API credit per game; early-odds: 3 OddsPapi requests a try).
# settle: run once a day (closing spends 1 OddsPapi request per run).
GROUPS = {"pick": ["injuries", "early-odds", "pick-odds", "decide", "board", "model-only", "report", "notify"],
          "settle": ["schedule", "results", "settle-picks", "closing", "injuries-backfill", "rematch", "history",
                     "report", "backup"],
          "run": list(JOBS)}


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(description="NBA Edge data logger (Phase 1)")
    ap.add_argument("job", choices=[*JOBS, *GROUPS])
    ap.add_argument("--window", type=int, help="pick-odds: minutes ahead to look (default from config)")
    args = ap.parse_args(argv)
    con = dbmod.connect()
    from . import espn
    if espn.enabled():   # cloud (D2): the NBA's own servers refuse GitHub's, so schedule and results come from ESPN
        JOBS.update({"schedule": espn.job_schedule, "results": espn.job_results})
    for name in GROUPS.get(args.job, [args.job]):
        try:
            if name == "pick-odds" and args.window:
                JOBS[name](con, window_min=args.window)
            else:
                JOBS[name](con)
        except Exception as exc:  # one failing job must not stop the others (NFR-03)
            from .http import redact
            log(name, "error", redact(f"{type(exc).__name__}: {exc}"))
    con.close()


if __name__ == "__main__":
    main()
