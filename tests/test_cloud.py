"""D2 cloud runs (owner decision 18 Dec 2026): encrypted state, ESPN source, website export. All data FAKE."""
import json

import pandas as pd
import pytest
from cryptography.fernet import Fernet, InvalidToken

from nba_edge import cloud, espn


@pytest.fixture
def fake_data(tmp_path, monkeypatch):
    d = tmp_path / "data"
    (d / "history").mkdir(parents=True)
    (d / "raw" / "odds_api").mkdir(parents=True)
    (d / "backtest").mkdir()
    (d / "nba_edge.sqlite").write_bytes(b"FAKE database bytes")
    (d / "history" / "player_games.csv.gz").write_bytes(b"FAKE history")
    (d / "raw" / "odds_api" / "x.json").write_text("FAKE raw", encoding="utf-8")
    (d / "backtest" / "big.csv.gz").write_bytes(b"FAKE backtest")
    monkeypatch.setattr(cloud, "DATA", d)
    monkeypatch.setenv("STATE_KEY", Fernet.generate_key().decode())
    return d


def test_d2_state_round_trip_is_encrypted_and_skips_backtest(fake_data, tmp_path):
    blob = cloud.pack()
    assert b"FAKE database bytes" not in blob and b"FAKE history" not in blob      # nothing readable in public
    restored = tmp_path / "restored"
    cloud.DATA = restored
    cloud.unpack(blob)
    assert (restored / "nba_edge.sqlite").read_bytes() == b"FAKE database bytes"
    assert (restored / "raw" / "odds_api" / "x.json").exists()
    assert not (restored / "backtest").exists()


def test_d2_state_refuses_a_wrong_key(fake_data, monkeypatch):
    blob = cloud.pack()
    monkeypatch.setenv("STATE_KEY", Fernet.generate_key().decode())
    with pytest.raises(InvalidToken):
        cloud.unpack(blob)


def test_d2_seed_leaves_raw_responses_on_the_computer(fake_data, tmp_path):
    out = tmp_path / "seed.enc"
    cloud.seed(out)
    cloud.DATA = tmp_path / "from_seed"
    cloud.unpack(out.read_bytes())
    assert (tmp_path / "from_seed" / "nba_edge.sqlite").exists() and not (tmp_path / "from_seed" / "raw").exists()


SUMMARY = {"boxscore": {"players": [{"team": {"abbreviation": "GS"}, "statistics": [{
    "keys": ["minutes", "points", "fieldGoalsMade-fieldGoalsAttempted",
             "threePointFieldGoalsMade-threePointFieldGoalsAttempted", "freeThrowsMade-freeThrowsAttempted",
             "rebounds", "assists", "turnovers", "steals", "blocks", "offensiveRebounds", "defensiveRebounds",
             "fouls", "plusMinus"],
    "athletes": [
        {"athlete": {"id": "1", "displayName": "Fake Starter"},
         "stats": ["34", "27", "10-19", "3-8", "4-5", "6", "5", "2", "1", "0", "1", "5", "3", "+9"]},
        {"athlete": {"id": "2", "displayName": "Fake Bench"}, "stats": [], "didNotPlay": True,
         "reason": "COACH'S DECISION"}]}]}]}}


def test_d2_espn_box_rows_map_teams_and_stats(monkeypatch):
    monkeypatch.setattr(espn, "_get", lambda path, params: SUMMARY)
    rows, _ = espn.box("FAKE")
    a, b = rows
    assert a["team"] == "GSW" and a["played"] == 1 and a["minutes"] == 34 and a["points"] == 27
    assert (a["fga"], a["fg3a"], a["fg3m"], a["fta"], a["oreb"], a["reb"], a["ast"], a["tov"]) == (19, 8, 3, 5, 1, 6, 5, 2)
    assert b["played"] == 0 and b["reason"] == "COACH'S DECISION" and b["points"] == 0


def test_d2_current_season_keeps_nba_rows_and_adds_only_later_espn_games(tmp_path, monkeypatch):
    monkeypatch.setattr(espn, "ESPN_ROWS", tmp_path / "espn.csv.gz")
    base = {c: 0 for c in espn.COLS}
    pd.DataFrame([{**base, "GAME_ID": "0022600001", "PLAYER_ID": 1, "PTS": 99},
                  {**base, "GAME_ID": "0022600002", "PLAYER_ID": 1, "PTS": 12}]).to_csv(tmp_path / "espn.csv.gz", index=False)
    nba = pd.DataFrame([{**{c: 0 for c in espn.COLS}, "GAME_ID": "22600001", "PLAYER_ID": 1, "PTS": 20}])
    out = espn.current_season_raw(nba)
    assert sorted(zip(out["GAME_ID"].astype(str).str.zfill(10), out["PTS"])) == [("0022600001", 20), ("0022600002", 12)]
