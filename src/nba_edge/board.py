"""Daily picks board (FR-14): the model's own prediction for every player points line.

For each game whose pick-time odds have arrived (and before tip-off), every player with a line gets:
predicted points, calibrated P(Over) and P(Under) at the consensus line, and the model's lean.
The market's fair probability is shown beside it for context only. Players without enough data are
listed with the reason, so "every line with enough data appears" can be checked.

Each game's board is written once, before tip-off, to data/boards/<US date>/<game_id>.json and never
changed afterwards. data/boards/<US date>.md is rebuilt from those files. Times shown in IST.

Early boards (FR-16 early picks, owner 17 Dec 2026): the evening before (IST), a game with 'early' odds gets
data/boards/<US date>/early/<game_id>.json, rewritten if newer early odds arrive. It is a preview from older
odds and injury news; the final board above replaces it once pick-time odds arrive. boards_for() returns the
final board where there is one, else the early one, each marked with its "stage".
The model is the v3 walk-forward model for the current season (the setup evaluated in Phase 3),
trained once and cached in data/models/. Not a ledger; places no bets.
"""
from __future__ import annotations

import json
import pickle
from collections import Counter
from datetime import datetime, timedelta, timezone
from statistics import median
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

from . import features as F
from .config import ROOT, load_config
from .history import CURRENT
from .market import devig
from .model import GRID, VERSION, PointsModel

CFG = load_config()
DATA = ROOT / CFG["paths"]["data_dir"]
BOARDS = DATA / "boards"
MODELS = DATA / "models"
IST = ZoneInfo(CFG["time"]["display_tz"])
MIN_PRIOR_GAMES = 5
MAX_AGE = CFG["portfolio"]["max_snapshot_age_minutes"]


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def ist(utc: str) -> str:
    return datetime.fromisoformat(utc.replace("Z", "+00:00")).astimezone(IST).strftime("%d %b %H:%M")


# ---------------------------------------------------------------- model and features

def load_history() -> tuple[pd.DataFrame, pd.DataFrame]:
    H = DATA / "history"
    return (pd.read_csv(H / "player_games.csv.gz", dtype={"game_id": str}),
            pd.read_csv(H / "team_games.csv.gz", dtype={"game_id": str}))


def load_model(season: str = CURRENT) -> PointsModel:
    """The walk-forward model for `season`: fit on seasons before the previous one, calibrated on the previous one."""
    from . import evaluate as E

    MODELS.mkdir(parents=True, exist_ok=True)
    path = MODELS / f"{VERSION.split()[0]}_{season}.pkl"
    if path.exists():
        return pickle.loads(path.read_bytes())
    fit_df, calib, _ = E.split(E.load(), season)
    model = PointsModel().fit(fit_df, calib)
    path.write_bytes(pickle.dumps(model))
    return model


def add_tonight(pg: pd.DataFrame, tg: pd.DataFrame, game: dict, players: list[tuple[int, str, str]],
                season: str = CURRENT) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Append placeholder rows for one upcoming game so features can be built for it.

    players: (player_id, name, team). The outcome fields are placeholders; features use only earlier
    games (FR-02). Both teams' rows are added to the team history too, or pace and opponent-defence
    features come out blank (found in the 16 Dec trial)."""
    rows = [dict(season=season, game_id=game["game_id"], game_date=game["game_date_us"], player_id=int(pid),
                 player_name=name, team=team, home=int(team == game["home"]),
                 opp=game["away"] if team == game["home"] else game["home"],
                 minutes=1.0, points=0, fga=0, fta=0, fg3a=0, tov=0, oreb=0, ast=0, inferred_dnp=0)
            for pid, name, team in players]
    teams = [dict(season=season, game_id=game["game_id"], game_date=game["game_date_us"], team=t, opp=o)
             for t, o in ((game["home"], game["away"]), (game["away"], game["home"]))]
    return (pd.concat([pg, pd.DataFrame(rows)], ignore_index=True),
            pd.concat([tg, pd.DataFrame(teams)], ignore_index=True))


# ---------------------------------------------------------------- lines

def consensus_lines(rows) -> list[dict]:
    """Per player: each book's main line (prices closest to even), the consensus line (most books;
    ties to the middle line, as in portfolios.candidates) and the market's median fair P(Over)."""
    by_player: dict = {}
    for r in rows:
        by_player.setdefault((r["player_id"], r["player_name_raw"]), []).append(r)
    out = []
    for (pid, raw), rs in by_player.items():
        main = {}
        for r in rs:
            cur = main.get(r["bookmaker"])
            if cur is None or abs(r["over_price"] - r["under_price"]) < abs(cur["over_price"] - cur["under_price"]):
                main[r["bookmaker"]] = r
        counts = Counter(r["line"] for r in main.values())
        top = max(counts.values())
        lines = sorted(l for l, c in counts.items() if c == top)
        line = lines[len(lines) // 2]
        books = [r for r in main.values() if r["line"] == line]
        out.append({"player_id": pid, "player_name": raw, "line": line, "books": len(books),
                    "market_p_over": median(devig(b["over_price"], b["under_price"])[0] for b in books),
                    "odds_time_utc": max(b["fetched_utc"] for b in books)})
    return out


def latest_pick_rows(con, game_id: str, as_of: str | None = None, kind: str = "pick") -> list:
    return con.execute("""SELECT s.* FROM odds_snapshots s
                          JOIN (SELECT bookmaker, MAX(fetched_utc) f FROM odds_snapshots
                                WHERE game_id = ? AND snapshot_type = ? AND fetched_utc <= ? GROUP BY bookmaker) l
                            ON l.bookmaker = s.bookmaker AND l.f = s.fetched_utc
                          WHERE s.game_id = ? AND s.snapshot_type = ?""",
                       (game_id, kind, as_of or "9999", game_id, kind)).fetchall()


def boards_for(date_us: str) -> list[dict]:
    """The boards to show for a US date: each game's final board, else its early board; sorted by tip-off."""
    d = BOARDS / date_us
    if not d.exists():
        return []
    final = {p.stem: json.loads(p.read_text(encoding="utf-8")) for p in d.glob("*.json")}
    for b in final.values():
        b.setdefault("stage", "final")
    early = {p.stem: json.loads(p.read_text(encoding="utf-8")) for p in (d / "early").glob("*.json")
             if p.stem not in final} if (d / "early").exists() else {}
    return sorted([*final.values(), *early.values()], key=lambda b: b["tip_utc"])


# ---------------------------------------------------------------- board

def league_averages(tg: pd.DataFrame, before: str, days: int = 30) -> tuple[float | None, float | None]:
    """League defensive rating and pace over the last `days` days before a date (for FR-16 reasons)."""
    t = tg[(tg["game_date"] < before) & (pd.to_datetime(tg["game_date"]) >= pd.Timestamp(before) - pd.Timedelta(days=days))]
    t = t.dropna(subset=["poss", "opp_poss", "pts_allowed"]) if len(t) else t
    if not len(t):
        return None, None
    return float((100 * t["pts_allowed"] / t["opp_poss"]).mean()), float(t["poss"].mean())


def injury_context(con, game, pg: pd.DataFrame, as_of: str | None = None) -> tuple[dict[int, str], dict[str, list[str]]]:
    """Latest injury report for the game's date: each player's status, and the regular rotation players
    (20+ minutes a game this season, played in one of the team's last 5 games) listed Out or Doubtful."""
    t = con.execute("SELECT MAX(report_time_utc) FROM injuries WHERE game_date_us = ? AND fetched_utc <= ?",
                    (game["game_date_us"], as_of or "9999")).fetchone()[0]
    if t is None:
        return {}, {}
    rows = con.execute("SELECT player_id, team, status FROM injuries WHERE report_time_utc = ? AND game_date_us = ?",
                       (t, game["game_date_us"])).fetchall()
    status = {r["player_id"]: r["status"] for r in rows if r["player_id"] is not None}
    cur = pg[(pg["season"] == CURRENT) & (pg["minutes"] > 0)]
    out: dict[str, list[str]] = {}
    for team in (game["home"], game["away"]):
        tp = cur[cur["team"] == team]
        recent = set(tp[tp["game_id"].isin(tp.drop_duplicates("game_id").sort_values("game_date")["game_id"].tail(5))]
                     ["player_id"])
        avg = tp.groupby("player_id").agg(m=("minutes", "mean"), name=("player_name", "last"))
        for r in rows:
            pid = r["player_id"]
            if r["team"] == team and r["status"] in ("Out", "Doubtful") and pid in avg.index \
                    and avg.at[pid, "m"] >= 20 and pid in recent:
                out.setdefault(team, []).append(f"{avg.at[pid, 'name']} ({avg.at[pid, 'm']:.0f} min a game)")
    return status, out


def predict_game(game: dict, lines: list[dict], pg: pd.DataFrame, tg: pd.DataFrame, model: PointsModel,
                 roster: dict[int, str], injuries: tuple[dict, dict] | None = None) -> list[dict]:
    """One board row per player line; rows without a prediction carry a reason."""
    from .picks import milestones

    status, key_out = injuries or ({}, {})
    lg_drtg, lg_pace = league_averages(tg, game["game_date_us"])
    played = pg[(pg["minutes"] > 0) & (pg["game_date"] < game["game_date_us"])].sort_values("game_date")
    last10 = played.groupby("player_id")["points"].apply(lambda s: [int(v) for v in s.tail(10)])
    last_team = pg.sort_values("game_date").groupby("player_id")["team"].last()
    rows, players = [], []
    for ln in lines:
        row = {**ln, "prediction": None, "reason": ""}
        pid = ln["player_id"]
        if pid is None:
            row["reason"] = "name not matched to a player"
        else:
            team = roster.get(int(pid)) or last_team.get(int(pid))
            if team not in (game["home"], game["away"]):
                row["reason"] = f"player's team ({team}) is not in this game"
            else:
                row["team"] = team
                players.append((int(pid), ln["player_name"], team))
        rows.append(row)
    if players:
        pg2, tg2 = add_tonight(pg, tg, game, players)
        X = F.build(pg2, tg2)
        X = X[X["game_id"] == game["game_id"]].set_index("player_id")
        for row in rows:
            if row["reason"] or int(row["player_id"]) not in X.index:
                row["reason"] = row["reason"] or "no feature row"
                continue
            x = X.loc[[int(row["player_id"])]]
            if x["career_games"].iloc[0] < MIN_PRIOR_GAMES or pd.isna(x["pts_l10"].iloc[0]):
                row["reason"] = f"fewer than {MIN_PRIOR_GAMES} earlier games played"
                continue
            blank = [c for c in ("team_pace_l10", "opp_pace_l10", "opp_drtg_l10") if pd.isna(x[c].iloc[0])]
            pmf = model.pmf(x)
            p = float(model.p_over(x, np.array([row["line"]]))[0])
            row.update({"predicted_points": round(float(pmf[0] @ GRID), 1), "p_over": round(p, 4),
                        "p_under": round(1 - p, 4), "lean": "Over" if p > 0.5 else "Under",
                        "recent_avg_l10": round(float(x["pts_l10"].iloc[0]), 1),
                        "gap_vs_market": round(p - row["market_p_over"], 4),
                        "blank_team_features": blank, "prediction": True,
                        # FR-16: chances anchored to the market line, and the facts behind the reasons.
                        "milestones": milestones(pmf[0], row["line"], row["market_p_over"])})
            v = lambda c: None if pd.isna(x[c].iloc[0]) else round(float(x[c].iloc[0]), 2)
            pace = None if v("team_pace_l10") is None or v("opp_pace_l10") is None \
                else round((v("team_pace_l10") + v("opp_pace_l10")) / 2, 1)
            pid = int(row["player_id"])
            row["context"] = {"last10": last10.get(pid, []), "pts_l10": v("pts_l10"), "pts_season": v("pts_season"),
                              "min_l5": v("min_l5"), "min_season": v("min_season"), "opp_drtg": v("opp_drtg_l10"),
                              "league_drtg": None if lg_drtg is None else round(lg_drtg, 1), "game_pace": pace,
                              "league_pace": None if lg_pace is None else round(lg_pace, 1),
                              "team_rest": v("team_rest"), "strength_gap": v("strength_gap"),
                              "own_status": status.get(pid, "not listed"),
                              "teammates_out": key_out.get(row["team"], [])}
    return rows


def write_game_board(con, game, now: datetime, pg, tg, model, roster) -> dict | None:
    """Write the game's board once, before tip-off. Returns it, or None if not due."""
    path = BOARDS / game["game_date_us"] / f"{game['game_id']}.json"
    if path.exists() or game["tip_utc"] <= iso(now):
        return None
    # Same freshness rule as the portfolios (NFR-03): only odds fetched in the last MAX_AGE minutes,
    # so a frozen board never rests on an early or stale snapshot.
    last = con.execute("SELECT MAX(fetched_utc) FROM odds_snapshots WHERE game_id = ? AND snapshot_type = 'pick'",
                       (game["game_id"],)).fetchone()[0]
    if last is None or last < iso(now - timedelta(minutes=MAX_AGE)):
        return None
    lines = consensus_lines(latest_pick_rows(con, game["game_id"], iso(now)))
    if not lines:
        return None
    rows = predict_game(dict(game), lines, pg, tg, model, roster, injury_context(con, game, pg, iso(now)))
    board = {"game_id": game["game_id"], "game_date_us": game["game_date_us"], "tip_utc": game["tip_utc"],
             "matchup": f"{game['away']} @ {game['home']}", "written_utc": iso(now), "stage": "final",
             "model_version": f"{VERSION.split()[0]} ({CURRENT} walk-forward)", "rows": rows,
             "note": "FR-14 board: the model's own view. Not a bet and not a ledger entry."}
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(board, indent=1), encoding="utf-8")
    return board


def write_early_board(con, game, now: datetime, pg, tg, model, roster) -> dict | None:
    """Write (or refresh) the game's early board from its latest 'early' odds. None if not due."""
    d = BOARDS / game["game_date_us"]
    path = d / "early" / f"{game['game_id']}.json"
    if (d / f"{game['game_id']}.json").exists() or game["tip_utc"] <= iso(now):
        return None
    last = con.execute("SELECT MAX(fetched_utc) FROM odds_snapshots WHERE game_id = ? AND snapshot_type = 'early'",
                       (game["game_id"],)).fetchone()[0]
    if last is None or (path.exists() and json.loads(path.read_text(encoding="utf-8")).get("odds_fetched_utc", "") >= last):
        return None
    lines = consensus_lines(latest_pick_rows(con, game["game_id"], iso(now), kind="early"))
    if not lines:
        return None
    full = {r["player_id"]: r["full_name"] for r in con.execute("SELECT player_id, full_name FROM players")}
    for ln in lines:                 # OddsPapi writes "Last, First": show the player's usual name
        raw = ln["player_name"]
        ln["player_name"] = full.get(ln["player_id"]) or (" ".join(reversed(raw.split(", ", 1))) if ", " in raw else raw)
    rows = predict_game(dict(game), lines, pg, tg, model, roster, injury_context(con, game, pg, iso(now)))
    board = {"game_id": game["game_id"], "game_date_us": game["game_date_us"], "tip_utc": game["tip_utc"],
             "matchup": f"{game['away']} @ {game['home']}", "written_utc": iso(now), "stage": "early",
             "odds_fetched_utc": last, "model_version": f"{VERSION.split()[0]} ({CURRENT} walk-forward)", "rows": rows,
             "note": "FR-16 early board: odds and injury news from the evening before. Replaced by the final board "
                     "when pick-time odds arrive. Not a bet and not a ledger entry."}
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(board, indent=1), encoding="utf-8")
    return board


def render(date_us: str) -> str:
    games = [json.loads(p.read_text(encoding="utf-8")) for p in sorted((BOARDS / date_us).glob("*.json"))]
    games.sort(key=lambda g: g["tip_utc"])
    out = [f"# Picks board, US date {date_us}", "",
           "The model's own prediction for every player points line (FR-14). Market = bookmakers' median fair "
           "chance, for context. Not bets. Times in IST. Each game's board is frozen when written, before tip-off.",
           "", "Caution: at the extremes the model overstates the Over chance (Phase 3 calibration), so large "
           "gaps to the market are less reliable than they look.", ""]
    for g in games:
        ok = [r for r in g["rows"] if r.get("prediction")]
        miss = [r for r in g["rows"] if not r.get("prediction")]
        out += [f"## {g['matchup']}, tip {ist(g['tip_utc'])} IST", "",
                f"Written {ist(g['written_utc'])} IST, model {g['model_version']}. "
                f"{len(ok)} players predicted, {len(miss)} without a prediction.", "",
                "| Player | Line | Predicted | Recent 10 | Over | Under | Lean | Market Over | Gap | Books |",
                "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |"]
        for r in sorted(ok, key=lambda r: -abs(r["gap_vs_market"])):
            out.append(f"| {r['player_name']} | {r['line']} | {r['predicted_points']} | {r['recent_avg_l10']} | "
                       f"{r['p_over']:.0%} | {r['p_under']:.0%} | {r['lean']} | {r['market_p_over']:.0%} | "
                       f"{r['gap_vs_market']:+.0%} | {r['books']} |")
        if miss:
            out += ["", "No prediction: " + "; ".join(f"{r['player_name']} ({r['reason']})" for r in miss)]
        out.append("")
    if not games:
        out.append("No game boards yet (pick-time odds arrive 60-90 minutes before each tip-off).")
    return "\n".join(out) + "\n"


def job_board(con, now: datetime | None = None) -> list[dict]:
    from .logger import log

    now = now or utc_now()
    due = [g for g in con.execute("""SELECT * FROM games g WHERE tip_utc > ? AND EXISTS
                                     (SELECT 1 FROM odds_snapshots s WHERE s.game_id = g.game_id
                                      AND s.snapshot_type = 'pick' AND s.fetched_utc >= ?) ORDER BY tip_utc""",
                                  (iso(now), iso(now - timedelta(minutes=MAX_AGE)))).fetchall()
           if not (BOARDS / g["game_date_us"] / f"{g['game_id']}.json").exists()]
    early = [g for g in con.execute("""SELECT * FROM games g WHERE tip_utc > ? AND EXISTS
                                       (SELECT 1 FROM odds_snapshots s WHERE s.game_id = g.game_id
                                        AND s.snapshot_type = 'early') ORDER BY tip_utc""", (iso(now),)).fetchall()
             if g["game_id"] not in {x["game_id"] for x in due}
             and not (BOARDS / g["game_date_us"] / f"{g['game_id']}.json").exists()]
    if not due and not early:
        log("board", "info", "no game due a board")
        return []
    pg, tg = load_history()
    model = load_model()
    roster = {r["player_id"]: r["team"] for r in con.execute("SELECT player_id, team FROM players")}
    written = []
    for g in early:
        b = write_early_board(con, g, now, pg, tg, model, roster)
        if b is not None:
            written.append(b)
            log("board", "info", f"early board written: {sum(1 for r in b['rows'] if r.get('prediction'))} of "
                                 f"{len(b['rows'])} lines predicted", g["game_id"])
    for g in due:
        b = write_game_board(con, g, now, pg, tg, model, roster)
        if b is None:
            continue
        written.append(b)
        n_ok = sum(1 for r in b["rows"] if r.get("prediction"))
        blank = sum(1 for r in b["rows"] if r.get("blank_team_features"))
        log("board", "info" if not blank else "gap",
            f"board written: {n_ok} of {len(b['rows'])} lines predicted; {blank} with blank team features", g["game_id"])
    from .picks import write as write_picks
    for d in {b["game_date_us"] for b in written}:
        (BOARDS / f"{d}.md").write_text(render(d), encoding="utf-8")
        write_picks(d)                                   # FR-16 daily picks, rebuilt as each game arrives
    return written
