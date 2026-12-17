"""FR-16 early picks the evening before (owner, 17 Dec 2026). All data here is FAKE; no request leaves the test."""
import json
import sqlite3
from datetime import datetime, timezone

import pytest

from nba_edge import board as B
from nba_edge import db as dbmod
from nba_edge import ledger
from nba_edge import logger as L
from tests.test_fr14_board import GAME, StubModel
from tests.test_phase3_model import fake_history

MARKETS = {"900": {"marketId": 900, "handicap": 12.5, "outcomes": [{"outcomeId": 1, "outcomeName": "Over"},
                                                                   {"outcomeId": 2, "outcomeName": "Under"}]}}


def price(p, active=True, name="0, Fake"):
    return {"active": active, "price": p, "playerName": name, "changedAt": "2021-01-10T15:00:00.000Z"}


def fixture(over_active=True):
    return {"fixtureId": "FAKE_FX", "participant1Id": 1, "participant2Id": 2, "startTime": "2021-01-11T00:30:00.000Z",
            "bookmakerOdds": {"fakebook": {"markets": {"900": {"outcomes": {
                "1": {"players": {"77": price(1.9, over_active)}}, "2": {"players": {"77": price(1.9)}}}}}}}}


def con_with_game():
    con = dbmod.connect(":memory:")
    con.execute("INSERT INTO games VALUES (?, ?, ?, ?, ?, 1, NULL, NULL, NULL, ?)",
                (GAME["game_id"], GAME["game_date_us"], GAME["tip_utc"], "AAA", "BBB", "2021-01-10T00:00:00Z"))
    return con


def test_fr16_early_parse_keeps_only_lines_with_both_sides_active():
    rows = L.parse_bulk_points(fixture(), "fakebook", MARKETS)
    assert rows == [{"bookmaker": "fakebook", "market_id": "900", "player": "0, Fake", "line": 12.5, "over": 1.9,
                     "under": 1.9, "price_time": "2021-01-10T15:00:00.000Z"}]
    assert L.parse_bulk_points(fixture(over_active=False), "fakebook", MARKETS) == []
    assert L.parse_bulk_points(fixture(), "otherbook", MARKETS) == []


def test_fr16_early_timing_first_try_retry_and_limit():
    con = con_with_game()                                       # tip 00:30 UTC; first try from 15:30 UTC
    at = lambda h, m=0: datetime(2021, 1, 10, h, m, tzinfo=timezone.utc)
    assert L.early_due(con, at(15, 0), {}) == {}
    assert list(L.early_due(con, at(15, 30), {})) == ["2021-01-10"]
    one = {"2021-01-10": ["2021-01-10T15:30:00Z"]}
    assert L.early_due(con, at(18, 0), one) == {}               # retry only 3 h after the last try
    assert list(L.early_due(con, at(18, 30), one)) == ["2021-01-10"]
    two = {"2021-01-10": ["2021-01-10T15:30:00Z", "2021-01-10T18:30:00Z"]}
    assert L.early_due(con, at(22, 0), two) == {}               # at most 2 tries per date
    assert L.early_due(con, at(23, 30), {}) == {}               # inside the pick window: pick-time odds take over


def test_fr16_early_job_stores_early_rows_that_can_never_be_bet(tmp_path, monkeypatch):
    con = con_with_game()
    monkeypatch.setattr(L, "EARLY_STATE", tmp_path / "early_state.json")
    monkeypatch.setattr(L, "TEAMS_CACHE", tmp_path / "teams.json")
    (tmp_path / "teams.json").write_text(json.dumps({"1": "AAA", "2": "BBB"}), encoding="utf-8")
    monkeypatch.setattr(L, "save_raw", lambda *a, **k: tmp_path / "FAKE_raw.json")
    monkeypatch.setattr(L, "sha256", lambda p: "FAKE")
    monkeypatch.setattr(L, "rel", lambda p: "FAKE")
    monkeypatch.setitem(L.CFG["oddspapi"], "closing_bookmakers", ["fakebook"])
    calls = []

    class R:
        def __init__(self, body): self.status_code, self._b = 200, body
        def json(self): return self._b

    class FakeApi:
        key = "FAKE"
        def call(self, path, params):
            calls.append(path)
            return R({"subscriptions": [{"request_count": 10}]} if path == "account" else [fixture()])
        def cached(self, *a):
            return [dict(m, marketType="playertotals-points", period="result") for m in MARKETS.values()]
    monkeypatch.setattr(L, "OddsPapi", FakeApi)
    L.job_early_odds(con, datetime(2021, 1, 10, 16, 0, tzinfo=timezone.utc))
    rows = con.execute("SELECT * FROM odds_snapshots").fetchall()
    assert len(rows) == 1 and rows[0]["snapshot_type"] == "early" and rows[0]["source"] == "oddspapi"
    assert calls == ["account", "odds-by-tournaments"]           # 1 request per bookmaker, no /fixtures needed
    assert json.loads((tmp_path / "early_state.json").read_text())["2021-01-10"] == ["2021-01-10T16:00:00Z"]
    with pytest.raises(ValueError):                              # FR-10: an early price can never become a bet
        ledger.lock_pick(con, {"snapshot_id": rows[0]["id"], "tip_utc": GAME["tip_utc"], "stake": 1,
                               "portfolio": "market_only"}, "2021-01-10T16:00:00Z")


def test_fr16_early_board_shown_until_final_board_replaces_it(tmp_path, monkeypatch):
    monkeypatch.setattr(B, "BOARDS", tmp_path)
    con = con_with_game()
    con.execute("""INSERT INTO odds_snapshots (source, snapshot_type, game_id, bookmaker, market, player_name_raw,
                   player_id, line, over_price, under_price, price_time_utc, fetched_utc, raw_path, raw_sha256)
                   VALUES ('oddspapi', 'early', ?, 'fakebook', 'm', 'Fake 0', 0, 12.5, 1.9, 1.9, ?, ?, 'FAKE', 'FAKE')""",
                (GAME["game_id"], "2021-01-10T15:00:00Z", "2021-01-10T15:30:00Z"))
    pg, tg = fake_history()
    now = datetime(2021, 1, 10, 16, 0, tzinfo=timezone.utc)
    b = B.write_early_board(con, GAME, now, pg, tg, StubModel(), {0: "AAA"})
    assert b["stage"] == "early" and b["odds_fetched_utc"] == "2021-01-10T15:30:00Z"
    assert B.write_early_board(con, GAME, now, pg, tg, StubModel(), {0: "AAA"}) is None   # same odds: unchanged
    assert [x["stage"] for x in B.boards_for(GAME["game_date_us"])] == ["early"]
    final = dict(b, stage="final", written_utc="2021-01-11T00:00:00Z")
    (tmp_path / GAME["game_date_us"] / f"{GAME['game_id']}.json").write_text(json.dumps(final), encoding="utf-8")
    shown = B.boards_for(GAME["game_date_us"])
    assert len(shown) == 1 and shown[0]["stage"] == "final"
    assert B.write_early_board(con, GAME, now, pg, tg, StubModel(), {0: "AAA"}) is None   # final exists: no early


def test_fr16_early_migration_keeps_rows_of_an_older_database(tmp_path):
    path = tmp_path / "old.sqlite"
    old = sqlite3.connect(path)
    old.executescript(dbmod.SCHEMA.replace(", 'early'", ""))
    old.execute("INSERT INTO games VALUES ('G', '2021-01-10', '2021-01-11T00:00:00Z', 'A', 'B', 1, NULL, NULL, NULL, 'x')")
    old.execute("""INSERT INTO odds_snapshots (source, snapshot_type, game_id, bookmaker, market, player_name_raw,
                   player_id, line, over_price, under_price, price_time_utc, fetched_utc, raw_path, raw_sha256)
                   VALUES ('odds_api', 'pick', 'G', 'b', 'm', 'FAKE', 1, 10.5, 1.9, 1.9, 't', 't', 'FAKE', 'FAKE')""")
    old.commit()
    old.close()
    con = dbmod.connect(path)
    assert con.execute("SELECT COUNT(*) FROM odds_snapshots").fetchone()[0] == 1
    con.execute("""INSERT INTO odds_snapshots (source, snapshot_type, game_id, bookmaker, market, player_name_raw,
                   player_id, line, over_price, under_price, price_time_utc, fetched_utc, raw_path, raw_sha256)
                   VALUES ('oddspapi', 'early', 'G', 'b', 'm', 'FAKE', 1, 10.5, 1.9, 1.9, 't', 't2', 'FAKE', 'FAKE')""")
