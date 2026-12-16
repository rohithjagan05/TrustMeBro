"""FR-15 model-only ledger tests. All data here is FAKE, in an in-memory database."""
from datetime import datetime, timezone

import pytest

from nba_edge import db as dbmod
from nba_edge import model_only as MO
from nba_edge.ledger import balance, verify

DATE = "2021-01-10"


def setup(con, game_id, tip, players):
    """players: list of (pid, name, line, over, under) quoted identically by 3 FAKE books."""
    con.execute("INSERT INTO games VALUES (?, ?, ?, 'AAA', 'BBB', 1, NULL, NULL, NULL, '2021-01-10T00:00:00Z')",
                (game_id, DATE, tip))
    for pid, name, ln, o, u in players:
        for book in ("fakeA", "fakeB", "fakeC"):
            con.execute("""INSERT INTO odds_snapshots (source, snapshot_type, game_id, bookmaker, market,
                           player_name_raw, player_id, line, over_price, under_price, price_time_utc, fetched_utc,
                           raw_path, raw_sha256) VALUES ('odds_api', 'pick', ?, ?, 'player_points', ?, ?, ?, ?, ?,
                           '2021-01-10T22:55:00Z', '2021-01-10T22:55:00Z', 'FAKE', 'FAKE')""",
                        (game_id, book, name, pid, ln, o, u))
    return con.execute("SELECT * FROM games WHERE game_id = ?", (game_id,)).fetchone()


def board(game_id, preds):
    """preds: (pid, name, line, model p_over)."""
    return {"game_id": game_id, "model_version": "FAKE", "rows": [
        {"player_id": pid, "player_name": n, "line": ln, "prediction": True, "p_over": p, "p_under": 1 - p}
        for pid, n, ln, p in preds]}


@pytest.fixture
def con(tmp_path, monkeypatch):
    monkeypatch.setattr(MO, "DEC", tmp_path)
    return dbmod.connect(":memory:")


NOW = datetime(2021, 1, 10, 23, 0, tzinfo=timezone.utc)


def test_fr15_takes_biggest_gaps_flat_stake_own_ledger(con):
    # FAKE: market fair 50% for everyone (1.91/1.91); model gaps +20, Under +15, +5, +1 points.
    ps = [(1, "P1", 10.5, 1.91, 1.91), (2, "P2", 12.5, 1.91, 1.91), (3, "P3", 8.5, 1.91, 1.91), (4, "P4", 6.5, 1.91, 1.91)]
    g = setup(con, "G1", "2021-01-11T00:00:00Z", ps)
    rec = MO.decide_game(con, g, board("G1", [(1, "P1", 10.5, .70), (2, "P2", 12.5, .35), (3, "P3", 8.5, .55),
                                              (4, "P4", 6.5, .51)]), NOW)
    sides = [(t["player_name"], t["side"]) for t in rec["taken"]]
    assert sides == [("P1", "Over"), ("P2", "Under")]                 # the 2 biggest gaps; at most 2 per game
    assert all(t["stake"] == 10.0 for t in rec["taken"])
    assert balance(con, "model_only", "model_only") == pytest.approx(500 - 20)
    # never mixed with the main ledger
    assert con.execute("SELECT COUNT(*) FROM picks").fetchone()[0] == 0
    assert con.execute("SELECT COUNT(*) FROM ledger").fetchone()[0] == 0
    assert verify(con) == []


def test_fr15_two_per_game_five_a_day_earlier_games_first(con):
    big = lambda gid, ids: board(gid, [(i, f"P{i}", 10.5, .8) for i in ids])
    for k, gid in enumerate(["G1", "G2", "G3", "G4"]):
        ids = range(10 * k + 1, 10 * k + 4)                           # 3 candidates per game
        g = setup(con, gid, f"2021-01-11T0{k}:00:00Z", [(i, f"P{i}", 10.5, 1.91, 1.91) for i in ids])
        rec = MO.decide_game(con, g, big(gid, ids), NOW)
        assert len(rec["taken"]) == [2, 2, 1, 0][k]                   # 2 + 2 + 1 = the day's 5
    assert MO.used_today(con, DATE) == 5


def test_fr15_needs_consensus_books_and_model_favoured_side(con):
    g = setup(con, "G1", "2021-01-11T00:00:00Z", [(1, "P1", 10.5, 1.91, 1.91)])
    con.execute("DELETE FROM odds_snapshots WHERE bookmaker = 'fakeC'")              # only 2 books left
    rec = MO.decide_game(con, g, board("G1", [(1, "P1", 10.5, .80)]), NOW)
    assert rec["taken"] == [] and rec["rejected"]


def test_fr15_rejects_after_tip(con):
    g = setup(con, "G1", "2021-01-10T22:59:00Z", [(1, "P1", 10.5, 1.91, 1.91)])
    with pytest.raises(Exception):
        MO.decide_game(con, g, board("G1", [(1, "P1", 10.5, .80)]), NOW)
    assert con.execute("SELECT COUNT(*) FROM model_only_picks").fetchone()[0] == 0


def test_fr15_report_shows_model_only_ledger_separately(con):
    from nba_edge.report import build
    g = setup(con, "G1", "2021-01-11T00:00:00Z", [(1, "P1", 10.5, 1.91, 1.91)])
    MO.decide_game(con, g, board("G1", [(1, "P1", 10.5, .80)]), NOW)
    md = build(con, DATE)
    sec = md[md.index("## Model-only ledger"):md.index("## Calibration")]
    assert "P1" in sec and "Over 10.5" in sec and "Balance ₹490.00" in sec
    assert "earlier games have priority" in sec
