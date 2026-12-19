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


# ---------------------------------------------------------------- 18 Dec 2026: late timers and pasted keys

from datetime import datetime, timezone

from nba_edge import config


def _utc(s):
    return datetime.fromisoformat(s).replace(tzinfo=timezone.utc)


def test_nfr02_settle_runs_whenever_a_settle_time_passed_since_the_last(tmp_path, monkeypatch):
    monkeypatch.setattr(cloud, "RUNS", tmp_path / "cloud_runs.json")
    assert cloud.due_groups(_utc("2026-12-18T18:56:00")) == ["settle", "pick"]      # never settled: settle
    cloud.mark_settled(_utc("2026-12-18T18:57:00"))
    assert cloud.due_groups(_utc("2026-12-18T23:05:00")) == ["pick"]                # 14:20 already covered
    assert cloud.due_groups(_utc("2026-12-19T07:19:00")) == ["pick"]
    assert cloud.due_groups(_utc("2026-12-19T11:40:00")) == ["settle", "pick"]      # 07:20 timer ran 4 h late
    assert cloud.due_groups(_utc("2026-12-19T11:40:00"), "pick") == ["pick"]        # manual choice wins


@pytest.mark.parametrize("pasted", ["FAKEKEY123", " FAKEKEY123\n", '"FAKEKEY123"', "'FAKEKEY123'",
                                    "ODDSPAPI_KEY=FAKEKEY123", 'ODDSPAPI_KEY="FAKEKEY123"\n'])
def test_nfr02_secret_survives_spaces_quotes_and_the_whole_env_line(pasted, monkeypatch):
    monkeypatch.setenv("ODDSPAPI_KEY", pasted)
    assert config.get_secret("ODDSPAPI_KEY") == "FAKEKEY123"


def test_nfr02_key_check_names_a_rejected_key_without_printing_it(monkeypatch, capsys):
    monkeypatch.setenv("ODDS_API_KEY", "FAKE-odds-key")
    monkeypatch.setenv("ODDSPAPI_KEY", "FAKE-papi-key")

    class R:
        def __init__(self, code):
            self.status_code = code

    monkeypatch.setattr(cloud.requests, "get",
                        lambda url, params, timeout: R(200 if "the-odds-api" in url else 401))
    problems = cloud.check_keys()
    out = capsys.readouterr().out
    assert len(problems) == 1 and "ODDSPAPI_KEY was rejected (HTTP 401)" in problems[0]
    assert "::error" in out and "FAKE-papi-key" not in out and "FAKE-odds-key" not in out


def _fake_games_db(tmp_path, games, picks=()):
    from nba_edge.db import connect
    con = connect(tmp_path / "FAKE.sqlite")
    for gid, date, tip in games:
        con.execute("INSERT INTO games (game_id, game_date_us, tip_utc, home, away, status, updated_utc) "
                    "VALUES (?, ?, ?, 'AAA', 'BBB', 1, ?)", (gid, date, tip, tip))
    con.commit()
    return con


def test_nfr02_next_run_wakes_for_early_picks_then_inside_the_pick_window(tmp_path, monkeypatch):
    monkeypatch.setattr(cloud, "DATA", tmp_path)
    con = _fake_games_db(tmp_path, [("FAKE1", "2099-01-01", "2099-01-02T00:00:00Z"),
                                    ("FAKE2", "2099-01-01", "2099-01-02T02:30:00Z")])
    # 13:30 UTC: the 14:20 settle comes first, then early picks at first tip - 9 h = 15:00
    assert cloud.next_due(con, _utc("2099-01-01T13:30:00")) == _utc("2099-01-01T14:20:00")
    assert cloud.next_due(con, _utc("2099-01-01T14:30:00")) == _utc("2099-01-01T15:00:00")
    (tmp_path / "early_state.json").write_text(json.dumps({"2099-01-01": ["2099-01-01T15:00:00Z",
                                                                          "2099-01-01T18:00:00Z"]}))
    # tries used up: next is FAKE1's pick window, aimed 85 minutes before tip-off
    assert cloud.next_due(con, _utc("2099-01-01T18:05:00")) == _utc("2099-01-01T22:35:00")
    # window open and this run just tried: retry in 15 minutes, not every few minutes
    assert cloud.next_due(con, _utc("2099-01-01T22:40:00")) == _utc("2099-01-01T22:55:00")
    # too close to tip-off to retry: the next game's window
    assert cloud.next_due(con, _utc("2099-01-01T23:40:00")) == _utc("2099-01-02T01:05:00")


def test_nfr03_health_finds_a_failed_job_that_left_the_run_green(tmp_path, monkeypatch):
    log = tmp_path / "run_log.jsonl"
    monkeypatch.setattr(cloud, "DATA", tmp_path)
    monkeypatch.setattr(cloud, "RUNS", tmp_path / "cloud_runs.json")
    monkeypatch.setattr(cloud, "HEALTH", tmp_path / "health.json")
    monkeypatch.setitem(cloud.CFG["paths"], "run_log", str(log))       # absolute path: ROOT / it = it
    log.write_text("\n".join(json.dumps(r) for r in [
        {"utc": "2099-01-01T09:00:00Z", "job": "decide", "level": "error", "msg": "FAKE old failure"},
        {"utc": "2099-01-01T10:01:00Z", "job": "decide", "level": "error", "msg": "FAKE no such table"},
        {"utc": "2099-01-01T10:02:00Z", "job": "board", "level": "gap", "msg": "FAKE gap is not a fault"}]))
    con = _fake_games_db(tmp_path, [])
    found = cloud.health(con, _utc("2099-01-01T10:05:00"), since="2099-01-01T10:00:00Z")
    assert found == ["job decide failed: FAKE no such table"]          # only this run's errors, gaps ignored
    saved = json.loads((tmp_path / "health.json").read_text())
    assert saved["ok"] is False and saved["problems"] == found


def test_nfr03_health_finds_missing_pick_odds_results_and_settle_runs(tmp_path, monkeypatch):
    monkeypatch.setattr(cloud, "DATA", tmp_path)
    monkeypatch.setattr(cloud, "RUNS", tmp_path / "cloud_runs.json")
    monkeypatch.setattr(cloud, "HEALTH", tmp_path / "health.json")
    con = _fake_games_db(tmp_path, [("FAKE1", "2099-01-01", "2099-01-02T00:00:00Z"),    # tipped, no pick odds
                                    ("FAKE2", "2098-12-29", "2098-12-30T00:00:00Z"),    # 2.5 days, no result
                                    ("FAKE3", "2099-01-02", "2099-01-03T00:00:00Z")])   # still to come
    (tmp_path / "cloud_runs.json").write_text(json.dumps({"last_settle_utc": "2098-12-31T14:20:00+00:00"}))
    found = cloud.health(con, _utc("2099-01-02T12:00:00"))
    assert found == ["BBB at AAA tipped off without final pick odds", "1 finished game(s) still without results",
                     "no settle run since 2098-12-31 14:20 UTC"]
    con.execute("UPDATE games SET status = 3 WHERE game_id = 'FAKE2'")
    (tmp_path / "cloud_runs.json").write_text(json.dumps({"last_settle_utc": "2099-01-02T07:20:00+00:00"}))
    assert cloud.health(con, _utc("2099-01-02T12:00:00")) == ["BBB at AAA tipped off without final pick odds"]
    assert cloud.health(con, _utc("2099-01-02T19:00:00")) == []      # 19 h later: outside the 18 h look-back
