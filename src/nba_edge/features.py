"""Past-only features for the player model (Phase 3: FR-02, FR-05).

Every feature of a player-game uses only games played strictly before it: rolling values are
shifted by one game, and season totals subtract the current game. `test_fr02_features_use_only_past_games`
checks this by changing a game's outcome and confirming its own features do not move.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

FEATURES = ["min_l1", "min_l3", "min_l5", "min_l10", "min_season", "pts_l5", "pts_l10", "pts_season",
            "ppm_l10", "ppm_season", "fga_pm_l10", "fta_pm_l10", "fg3a_pm_l10", "days_since_played",
            "missed_streak", "missed_prev", "home", "team_rest", "games_played_season", "career_games",
            "team_pace_l10", "opp_pace_l10", "opp_drtg_l10", "teammates_out_prev_min"]
# Candidate inputs built but not used by v3 (trend tests, docs/PHASE3_EVAL.md).
EXTRA = ["strength_gap", "strength_gap_abs"]


def _player_rolling(played: pd.DataFrame) -> pd.DataFrame:
    """Rolling stats over each player's earlier games played (shifted: current game excluded)."""
    g = played.groupby("player_id", sort=False)
    out = pd.DataFrame(index=played.index)
    prev = lambda col: g[col].shift(1)
    for col in ("minutes", "points", "fga", "fta", "fg3a"):
        played[f"_{col}_prev"] = prev(col)
    gp = played.groupby("player_id", sort=False)
    roll = lambda col, n: gp[f"_{col}_prev"].rolling(n, min_periods=1).sum().reset_index(level=0, drop=True)
    rmean = lambda col, n: gp[f"_{col}_prev"].rolling(n, min_periods=1).mean().reset_index(level=0, drop=True)
    out["min_l1"] = played["_minutes_prev"]
    out["min_l3"], out["min_l5"], out["min_l10"] = rmean("minutes", 3), rmean("minutes", 5), rmean("minutes", 10)
    out["pts_l5"], out["pts_l10"] = rmean("points", 5), rmean("points", 10)
    m10 = roll("minutes", 10).replace(0, np.nan)
    out["ppm_l10"] = roll("points", 10) / m10
    for col in ("fga", "fta", "fg3a"):
        out[f"{col}_pm_l10"] = roll(col, 10) / m10
    out["career_games"] = g.cumcount()
    out["last_played_date"] = g["game_date"].shift(1)
    return out


def build(pg: pd.DataFrame, tg: pd.DataFrame) -> pd.DataFrame:
    """Return one row per player-game played, with FEATURES and the target `points` / `minutes`."""
    df = pg.sort_values(["player_id", "game_date", "game_id"]).reset_index(drop=True).copy()
    df["played"] = (df["minutes"] > 0).astype(int)
    df["date"] = pd.to_datetime(df["game_date"])

    # Season-to-date averages (current game subtracted), defined for every row incl. missed games.
    gs = df.groupby(["player_id", "season"], sort=False)
    prev_min = gs["minutes"].cumsum() - df["minutes"]
    prev_pts = gs["points"].cumsum() - df["points"]
    prev_n = gs["played"].cumsum() - df["played"]
    df["min_season"] = prev_min / prev_n.replace(0, np.nan)
    df["pts_season"] = prev_pts / prev_n.replace(0, np.nan)
    df["ppm_season"] = prev_pts / prev_min.replace(0, np.nan)
    df["games_played_season"] = prev_n

    # Missed-game context, in the player's own sequence of team games.
    gp = df.groupby("player_id", sort=False)
    df["missed_prev"] = (gp["played"].shift(1) == 0).astype(int)
    df["_seq"] = gp.cumcount()                                         # position in the player's team games

    # Teammates' usual minutes missing in the team's previous game (known before this game).
    out_min = df[df["played"] == 0].groupby(["team", "game_id"])["min_season"].sum().rename("out_min")
    tgames = df[["team", "game_id", "game_date"]].drop_duplicates(["team", "game_id"]).sort_values(["team", "game_date"])
    tgames = tgames.join(out_min, on=["team", "game_id"]).fillna({"out_min": 0.0})
    tgames["teammates_out_prev_min"] = tgames.groupby("team")["out_min"].shift(1)
    tgames["team_rest"] = (pd.to_datetime(tgames["game_date"]) -
                           pd.to_datetime(tgames.groupby("team")["game_date"].shift(1))).dt.days.clip(upper=5)
    df = df.merge(tgames[["team", "game_id", "teammates_out_prev_min", "team_rest"]], on=["team", "game_id"], how="left")

    # Team and opponent form over their previous 10 games.
    t = tg.sort_values(["team", "game_date"]).copy()
    t["drtg"] = 100 * t["pts_allowed"] / t["opp_poss"].replace(0, np.nan)
    gt = t.groupby("team")
    t["pace_l10"] = gt["poss"].shift(1).groupby(t["team"]).rolling(10, min_periods=3).mean().reset_index(level=0, drop=True)
    t["drtg_l10"] = gt["drtg"].shift(1).groupby(t["team"]).rolling(10, min_periods=3).mean().reset_index(level=0, drop=True)
    t["net"] = 100 * t["pts"] / t["poss"].replace(0, np.nan) - t["drtg"]
    t["net_l10"] = gt["net"].shift(1).groupby(t["team"]).rolling(10, min_periods=3).mean().reset_index(level=0, drop=True)
    df = df.merge(t[["team", "game_id", "pace_l10", "net_l10"]].rename(
        columns={"pace_l10": "team_pace_l10", "net_l10": "_team_net_l10"}), on=["team", "game_id"], how="left")
    df = df.merge(t[["team", "game_id", "pace_l10", "drtg_l10", "net_l10"]].rename(
        columns={"team": "opp", "pace_l10": "opp_pace_l10", "drtg_l10": "opp_drtg_l10", "net_l10": "_opp_net_l10"}),
        on=["opp", "game_id"], how="left")
    # Blowout risk: how much stronger the player's team has been than the opponent (net rating, last 10 games).
    df["strength_gap"] = df["_team_net_l10"] - df["_opp_net_l10"]
    df["strength_gap_abs"] = df["strength_gap"].abs()
    df = df.drop(columns=["_team_net_l10", "_opp_net_l10"])

    # Rolling stats over games played only.
    played = df[df["played"] == 1].copy()
    roll = _player_rolling(played)
    played = played.join(roll)
    played["days_since_played"] = (played["date"] - pd.to_datetime(played["last_played_date"])).dt.days.clip(upper=30)
    # Team games missed just before this one: gap since the previous game played (0 = played the last one).
    played["missed_streak"] = (played["_seq"] - played.groupby("player_id")["_seq"].shift(1) - 1).fillna(0).clip(upper=20)
    played = played.drop(columns=["last_played_date", "_seq"])
    return played.reset_index(drop=True)
