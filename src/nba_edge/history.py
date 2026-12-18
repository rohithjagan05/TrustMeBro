"""Historical player game logs for the model (Phase 3: FR-02, FR-05).

Source: nba_api LeagueGameLog (one request per season). The log lists only players who appeared,
so games a rostered player missed are inferred: a team game between the player's first and last
appearance for that team in the season, with no row for him, is recorded as minutes = 0
(`inferred_dnp` = 1). This is an approximation (it cannot tell injury from coach's decision).
"""
from __future__ import annotations

import time

import pandas as pd

from .config import ROOT, load_config
from .http import save_raw

CFG = load_config()
HIST = ROOT / CFG["paths"]["data_dir"] / "history"
SEASONS = ["2018-19", "2019-20", "2020-21", "2021-22", "2022-23", "2023-24", "2024-25", "2025-26", "2026-27"]
CURRENT = "2026-27"


def fetch_season(season: str, refresh: bool = False) -> pd.DataFrame:
    """Raw regular-season player rows for one season, cached as CSV (current season re-fetched on refresh)."""
    from nba_api.stats.endpoints import leaguegamelog

    HIST.mkdir(parents=True, exist_ok=True)
    path = HIST / f"raw_{season}.csv.gz"
    from . import espn
    if season == CURRENT and espn.enabled():      # cloud: last nba_api download + ESPN rows for later games
        return espn.current_season_raw(pd.read_csv(path, dtype={"GAME_ID": str}) if path.exists() else None)
    if path.exists() and not (refresh and season == CURRENT):
        return pd.read_csv(path, dtype={"GAME_ID": str})
    g = leaguegamelog.LeagueGameLog(season=season, season_type_all_star="Regular Season",
                                    player_or_team_abbreviation="P", timeout=120)
    save_raw("nba_api", f"leaguegamelog_P_{season}", g.get_dict(), {"season": season}, compress=True)
    df = g.get_data_frames()[0]
    df.to_csv(path, index=False)
    time.sleep(1.5)
    return df


def clean(df: pd.DataFrame, season: str) -> pd.DataFrame:
    out = pd.DataFrame({
        "season": season,
        "game_id": df["GAME_ID"].astype(str).str.zfill(10),
        "game_date": pd.to_datetime(df["GAME_DATE"]).dt.strftime("%Y-%m-%d"),
        "player_id": df["PLAYER_ID"].astype(int),
        "player_name": df["PLAYER_NAME"],
        "team": df["TEAM_ABBREVIATION"],
        "home": df["MATCHUP"].str.contains(" vs. ").astype(int),
        "opp": df["MATCHUP"].str[-3:],
        "minutes": df["MIN"].fillna(0).astype(float),
        "points": df["PTS"].fillna(0).astype(int),
        "fga": df["FGA"].fillna(0), "fta": df["FTA"].fillna(0), "fg3a": df["FG3A"].fillna(0),
        "tov": df["TOV"].fillna(0), "oreb": df["OREB"].fillna(0), "ast": df["AST"].fillna(0),
        "inferred_dnp": 0,
    })
    return out


def add_missed_games(pg: pd.DataFrame) -> pd.DataFrame:
    """Add minutes = 0 rows for team games a rostered player missed (see module docstring)."""
    team_games = pg[["season", "team", "game_id", "game_date", "home", "opp"]].drop_duplicates(["team", "game_id"])
    stints = pg.groupby(["season", "player_id", "player_name", "team"]).agg(
        first=("game_date", "min"), last=("game_date", "max")).reset_index()
    cand = stints.merge(team_games, on=["season", "team"])
    cand = cand[(cand["game_date"] >= cand["first"]) & (cand["game_date"] <= cand["last"])]
    have = pg[["player_id", "game_id"]].assign(_h=1)
    cand = cand.merge(have, on=["player_id", "game_id"], how="left")
    missed = cand[cand["_h"].isna()].drop(columns=["first", "last", "_h"])
    missed = missed.assign(minutes=0.0, points=0, fga=0, fta=0, fg3a=0, tov=0, oreb=0, ast=0, inferred_dnp=1)
    return pd.concat([pg, missed[pg.columns]], ignore_index=True)


def team_games(pg: pd.DataFrame) -> pd.DataFrame:
    """Per team-game totals from the player rows: points scored, possessions estimate, points allowed."""
    played = pg[pg["inferred_dnp"] == 0]
    t = played.groupby(["season", "game_id", "game_date", "team", "opp"]).agg(
        pts=("points", "sum"), fga=("fga", "sum"), fta=("fta", "sum"), tov=("tov", "sum"),
        oreb=("oreb", "sum")).reset_index()
    t["poss"] = t["fga"] + 0.44 * t["fta"] + t["tov"] - t["oreb"]
    opp = t[["game_id", "team", "pts", "poss"]].rename(columns={"team": "opp", "pts": "pts_allowed",
                                                               "poss": "opp_poss"})
    return t.merge(opp, on=["game_id", "opp"])


def build(refresh_current: bool = False) -> tuple[pd.DataFrame, pd.DataFrame]:
    frames = [clean(fetch_season(s, refresh=refresh_current), s) for s in SEASONS]
    pg = pd.concat(frames, ignore_index=True)
    pg = add_missed_games(pg).sort_values(["player_id", "game_date", "game_id"]).reset_index(drop=True)
    tg = team_games(pg)
    pg.to_csv(HIST / "player_games.csv.gz", index=False)
    tg.to_csv(HIST / "team_games.csv.gz", index=False)
    return pg, tg
