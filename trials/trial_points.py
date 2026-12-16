"""One-off trial (owner request, 17 Dec 2026): model predictions for one US game date's player points lines.

NOT part of any ledger or exit check. Writes trials/<date>_points_trial.csv and reads the
official database only to match player names. Raw odds responses go to data/raw/trial_odds_api/.

Usage: .venv/Scripts/python trials/trial_points.py 2026-12-16 [suffix]
Run 1 (02:17 IST, model v1, raw P(Over)) wrote <date>_points_trial.csv. Later runs take a suffix
and use the model's calibrated P(Over) plus injury-report context.
"""
import sqlite3
import sys
import time
from collections import Counter
from datetime import datetime, timezone
from statistics import median

import numpy as np
import pandas as pd

from nba_edge import features as F
from nba_edge.config import ROOT, get_secret, load_config
from nba_edge.http import get, save_raw
from nba_edge.ledger import code_version
from nba_edge.logger import team_tricode
from nba_edge.market import devig
from nba_edge.model import VERSION, PointsModel, p_over
from nba_edge.names import Matcher

DATE = sys.argv[1]
SUFFIX = sys.argv[2] if len(sys.argv) > 2 else ""
CFG = load_config()
OC = CFG["odds_api"]
OUT = ROOT / "trials" / f"{DATE}_points_trial{'_' + SUFFIX if SUFFIX else ''}.csv"
now = lambda: datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

con = sqlite3.connect(f"file:{ROOT / CFG['paths']['database']}?mode=ro", uri=True)
con.row_factory = sqlite3.Row
games = con.execute("SELECT * FROM games WHERE game_date_us = ? ORDER BY tip_utc", (DATE,)).fetchall()
matcher = Matcher(con.execute("SELECT player_id, full_name, team FROM players").fetchall())
print(f"{len(games)} games on US date {DATE}")

# 1. Real lines from The Odds API (US books), one event call per game.
key = get_secret("ODDS_API_KEY")
base = f"{OC['base_url']}/sports/{OC['sport']}"
r = get("odds_api", f"{base}/events", {}, "apiKey", key)
r.raise_for_status()
events = r.json()
rows, problems = [], []
for g in games:
    ev = next((e for e in events if team_tricode(e["home_team"]) == g["home"] and team_tricode(e["away_team"]) == g["away"]), None)
    if ev is None:
        problems.append(f"{g['away']}@{g['home']}: no Odds API event")
        continue
    time.sleep(1)
    r = get("odds_api", f"{base}/events/{ev['id']}/odds",
            {"regions": "us", "markets": "player_points", "oddsFormat": "decimal"}, "apiKey", key)
    fetched = now()
    if r.status_code != 200:
        problems.append(f"{g['away']}@{g['home']}: HTTP {r.status_code}")
        continue
    body = r.json()
    save_raw("trial_odds_api", f"{DATE}_{g['game_id']}", body, {"credits_used": r.headers.get("x-requests-used")})
    n = 0
    for b in body.get("bookmakers", []):
        for mk in b.get("markets", []):
            pairs = {}
            for o in mk.get("outcomes", []):
                pairs.setdefault((o.get("description"), o.get("point")), {})[o["name"]] = o["price"]
            for (player, line), s in pairs.items():
                if "Over" in s and "Under" in s and line is not None:
                    rows.append(dict(game_id=g["game_id"], tip_utc=g["tip_utc"], home=g["home"], away=g["away"],
                                     player=player, book=b["key"], line=float(line), over=s["Over"], under=s["Under"],
                                     book_update_utc=mk.get("last_update"), fetched_utc=fetched))
                    n += 1
    if n == 0:
        problems.append(f"{g['away']}@{g['home']}: no player points lines offered yet")
print(f"lines fetched: {len(rows)}; credits used this month: {r.headers.get('x-requests-used')}")
for p in problems:
    print("  problem:", p)

# Per player: each book's main line (prices closest to even), consensus line, median fair probability.
odds = pd.DataFrame(rows)
board = []
for (gid, player), grp in odds.groupby(["game_id", "player"]):
    main = grp.assign(gap=(grp["over"] - grp["under"]).abs()).sort_values("gap").groupby("book").head(1)
    counts = Counter(main["line"])
    top = max(counts.values())
    line = sorted(l for l, c in counts.items() if c == top)[len([1 for c in counts.values() if c == top]) // 2]
    at = main[main["line"] == line]
    g0 = grp.iloc[0]
    pid, how = matcher.match(player, (g0["home"], g0["away"]))
    board.append(dict(game_id=gid, tip_utc=g0["tip_utc"], matchup=f"{g0['away']}@{g0['home']}", player=player,
                      player_id=pid, match=how, line=line, books=len(at),
                      best_over=at["over"].max(), best_over_book=at.loc[at["over"].idxmax(), "book"],
                      best_under=at["under"].max(), best_under_book=at.loc[at["under"].idxmax(), "book"],
                      fair_over=median(devig(o, u)[0] for o, u in zip(at["over"], at["under"])),
                      latest_book_update_utc=at["book_update_utc"].max(), odds_fetched_utc=at["fetched_utc"].max()))
board = pd.DataFrame(board)

# 2. Current model, trained on everything before tonight (fit 2018-19 to 2025-26, calibrate on 2026-27 so far).
H = ROOT / CFG["paths"]["data_dir"] / "history"
pg = pd.read_csv(H / "player_games.csv.gz", dtype={"game_id": str})
tg = pd.read_csv(H / "team_games.csv.gz", dtype={"game_id": str})
last_team = pg.sort_values("game_date").groupby("player_id")["team"].last()
tonight = []
for b in board.itertuples():
    if b.player_id is None or pd.isna(b.player_id) or int(b.player_id) not in last_team.index:
        continue
    team = last_team[int(b.player_id)]
    home, away = b.matchup.split("@")[1], b.matchup.split("@")[0]
    if team not in (home, away):
        continue
    # Placeholder outcome for tonight's row; features use only earlier games (FR-02 test), so it has no effect.
    tonight.append(dict(season="2026-27", game_id=b.game_id, game_date=DATE, player_id=int(b.player_id),
                        player_name=b.player, team=team, home=int(team == home), opp=away if team == home else home,
                        minutes=1.0, points=0, fga=0, fta=0, fg3a=0, tov=0, oreb=0, ast=0, inferred_dnp=0))
# Tonight's team games must exist in the team history too, or pace and opponent-defence features are blank
# (found 17 Dec 2026 in run v3). Their stats are left empty; team features use only earlier games.
tonight_teams = [dict(season="2026-27", game_id=g["game_id"], game_date=DATE, team=t, opp=o)
                 for g in games for t, o in ((g["home"], g["away"]), (g["away"], g["home"]))]
tg = pd.concat([tg, pd.DataFrame(tonight_teams)], ignore_index=True)
X = F.build(pd.concat([pg, pd.DataFrame(tonight)], ignore_index=True), tg)
blank = X[X["game_date"] == DATE][["team_pace_l10", "opp_pace_l10", "opp_drtg_l10"]].isna().any(axis=1).sum()
print(f"tonight rows with blank team features: {blank}")
hist = X[(X["game_date"] < DATE) & (X["career_games"] >= 5) & X["pts_l10"].notna()]
fit_df, calib = hist[hist["season"] != "2026-27"], hist[hist["season"] == "2026-27"]
model = PointsModel().fit(fit_df, calib)
T = X[(X["game_date"] == DATE)].merge(board[["game_id", "player_id", "line"]].dropna(), on=["game_id", "player_id"])
ok = T[(T["career_games"] >= 5) & T["pts_l10"].notna()].copy()
pmf = model.pmf(ok)
ok["model_mean"] = pmf @ np.arange(pmf.shape[1])
ok["model_p_over_raw"] = p_over(pmf, ok["line"].to_numpy())
ok["model_p_over"] = model.p_over(ok, ok["line"].to_numpy()) if SUFFIX else ok["model_p_over_raw"]
ok["recent_avg_l10"] = ok["pts_l10"]
board = board.merge(ok[["game_id", "player_id", "model_mean", "model_p_over_raw", "model_p_over", "recent_avg_l10"]],
                    on=["game_id", "player_id"], how="left")

# 3. Lean and gap, then save.
board["lean"] = np.where(board["model_p_over"].isna(), "no prediction",
                         np.where(board["model_p_over"] > 0.5, "Over", "Under"))
board["gap_vs_market"] = board["model_p_over"] - board["fair_over"]
board["no_prediction_reason"] = np.where(board["player_id"].isna(), "name not matched",
                                np.where(board["model_p_over"].isna(), "fewer than 5 earlier games or team mismatch", ""))
# Expected value at the best price for each side (FR-06 formula; half-point lines, no push).
board["ev_over"] = board["model_p_over"] * board["best_over"] - 1
board["ev_under"] = (1 - board["model_p_over"]) * board["best_under"] - 1
# Injury context from the latest official report already logged (the model itself does not use it).
rep_time = con.execute("SELECT MAX(report_time_utc) FROM injuries WHERE game_date_us = ?", (DATE,)).fetchone()[0]
inj = pd.read_sql_query("SELECT player_id, team, status FROM injuries WHERE report_time_utc = ? AND game_date_us = ?",
                        con, params=(rep_time, DATE))
own = inj.dropna(subset=["player_id"]).set_index("player_id")["status"]
board["injury_report_utc"] = rep_time
board["own_status"] = board["player_id"].map(lambda x: own.get(int(x), "not listed") if pd.notna(x) else "")
board["team_tricode"] = board["player_id"].map(lambda x: last_team.get(int(x)) if pd.notna(x) else None)
out_by_team = inj[inj["status"] == "Out"].groupby("team").size()
board["teammates_out"] = board["team_tricode"].map(lambda t: int(out_by_team.get(t, 0)) if t else None)
board["saved_utc"] = now()
board["model_version"] = VERSION
board["code_version"] = code_version()
board["trial_note"] = "ONE-OFF TRIAL: not a ledger entry, not counted for any exit check; model not yet evaluated"
board.sort_values(["tip_utc", "matchup", "player"]).to_csv(OUT, index=False, float_format="%.4f")
late = (board["saved_utc"] >= board["tip_utc"]).sum()
print(f"saved {len(board)} player lines ({board['model_p_over'].notna().sum()} with predictions) to {OUT}; "
      f"rows saved after tip-off: {late}")
