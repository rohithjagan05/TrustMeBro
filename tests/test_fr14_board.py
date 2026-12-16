"""FR-14 daily picks board tests. All data here is FAKE and generated in the test."""
import json
from datetime import datetime, timezone

import numpy as np
import pytest

from nba_edge import board as B
from nba_edge import db as dbmod
from nba_edge.model import nb_pmf, p_over
from tests.test_phase3_model import fake_history

GAME = {"game_id": "FAKE_TONIGHT", "game_date_us": "2021-01-10", "tip_utc": "2021-01-11T00:30:00Z",
        "home": "AAA", "away": "BBB"}


class StubModel:
    """FAKE model: NB around the player's recent average, uncalibrated."""
    def pmf(self, X):
        return nb_pmf(X["pts_l10"].to_numpy(), 10.0)

    def p_over(self, X, line):
        return p_over(self.pmf(X), np.asarray(line, float))


def line(pid, name, ln=12.5, p=0.5):
    return {"player_id": pid, "player_name": name, "line": ln, "books": 3, "market_p_over": p,
            "odds_time_utc": "2021-01-10T23:00:00Z"}


def test_fr14_tonight_rows_have_team_features():
    # Regression for the 16 Dec trial: tonight's game missing from team history left pace/defence blank.
    pg, tg = fake_history()
    from nba_edge import features as F
    pg2, tg2 = B.add_tonight(pg, tg, GAME, [(0, "Fake 0", "AAA"), (10, "Fake 10", "BBB")], season="2020-21")
    X = F.build(pg2, tg2)
    t = X[X["game_id"] == "FAKE_TONIGHT"]
    assert len(t) == 2
    assert t[["team_pace_l10", "opp_pace_l10", "opp_drtg_l10"]].notna().all().all()


def test_fr14_every_line_appears_with_prediction_or_reason():
    pg, tg = fake_history()
    lines = [line(0, "Fake 0"), line(10, "Fake 10"), line(None, "Nobody Known"), line(20, "Fake 20"),
             line(999, "Brand New")]
    rows = B.predict_game(GAME, lines, pg, tg, StubModel(), roster={999: "AAA"})
    assert [r["player_name"] for r in rows] == [l["player_name"] for l in lines]       # nothing dropped
    by = {r["player_name"]: r for r in rows}
    for n in ("Fake 0", "Fake 10"):
        r = by[n]
        assert r["prediction"] and r["reason"] == "" and 0 < r["p_over"] < 1
        assert r["p_over"] + r["p_under"] == pytest.approx(1.0)
        assert r["lean"] == ("Over" if r["p_over"] > 0.5 else "Under")
        assert r["blank_team_features"] == []
    assert by["Nobody Known"]["reason"] == "name not matched to a player"
    assert "not in this game" in by["Fake 20"]["reason"]                              # CCC player
    assert not by["Brand New"]["prediction"] and by["Brand New"]["reason"]


def test_fr14_board_written_once_only_before_tip_from_fresh_odds(tmp_path, monkeypatch):
    monkeypatch.setattr(B, "BOARDS", tmp_path)
    con = dbmod.connect(":memory:")
    con.execute("INSERT INTO games VALUES (?, ?, ?, ?, ?, 1, NULL, NULL, NULL, ?)",
                (GAME["game_id"], GAME["game_date_us"], GAME["tip_utc"], "AAA", "BBB", "2021-01-10T00:00:00Z"))
    # In-memory FAKE database; FAKE rows are marked by raw_path and hash.
    for book, o, u in (("fakeA", 1.9, 1.9), ("fakeB", 1.95, 1.85)):
        con.execute("""INSERT INTO odds_snapshots (source, snapshot_type, game_id, bookmaker, market, player_name_raw,
                       player_id, line, over_price, under_price, price_time_utc, fetched_utc, raw_path, raw_sha256)
                       VALUES ('odds_api', 'pick', ?, ?, 'player_points', 'Fake 0', 0, 12.5, ?, ?, ?, ?, 'FAKE', 'FAKE')""",
                    (GAME["game_id"], book, o, u, "2021-01-10T23:00:00Z", "2021-01-10T23:00:00Z"))
    pg, tg = fake_history()
    g = con.execute("SELECT * FROM games").fetchone()
    after = datetime(2021, 1, 11, 1, 0, tzinfo=timezone.utc)
    assert B.write_game_board(con, g, after, pg, tg, StubModel(), {}) is None           # after tip: never
    stale = datetime(2021, 1, 10, 23, 45, tzinfo=timezone.utc)                         # odds 45 min old
    assert B.write_game_board(con, g, stale, pg, tg, StubModel(), {}) is None
    before = datetime(2021, 1, 10, 23, 10, tzinfo=timezone.utc)
    b = B.write_game_board(con, g, before, pg, tg, StubModel(), {})
    assert b is not None and b["rows"][0]["books"] == 2
    path = tmp_path / GAME["game_date_us"] / f"{GAME['game_id']}.json"
    first = path.read_text(encoding="utf-8")
    assert B.write_game_board(con, g, before, pg, tg, StubModel(), {}) is None          # frozen
    assert path.read_text(encoding="utf-8") == first
    md = B.render(GAME["game_date_us"])
    assert "Fake 0" in md and "Not bets" in md
    assert json.loads(first)["rows"][0]["prediction"]
