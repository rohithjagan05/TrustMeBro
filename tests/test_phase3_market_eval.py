"""Phase 3 past-games market comparison helpers (FR-03, FR-05). All data here is FAKE."""
import pandas as pd

from nba_edge.market_eval import consensus, match_fixtures


def q(book, line, over, under):
    return {"bookmaker": book, "line": line, "over": over, "under": under}


def test_fr03_consensus_uses_each_books_main_line_and_median_fair_price():
    # FAKE prices. Book A's main line is 20.5 (closest to even), not its alternate 22.5.
    rows = [q("A", 20.5, 1.91, 1.91), q("A", 22.5, 2.60, 1.50), q("B", 20.5, 1.87, 1.95), q("C", 21.5, 1.90, 1.92)]
    c = consensus(rows)
    assert c["line"] == 20.5 and c["books"] == 2
    assert c["best_over"] == 1.91 and c["best_under"] == 1.95
    assert 0.48 < c["p_mkt"] < 0.51


def test_fr03_consensus_needs_two_books():
    assert consensus([q("A", 20.5, 1.91, 1.91)]) is None                 # FAKE


def test_fr03_consensus_tie_goes_to_line_nearer_even():
    # FAKE: one book each on two lines; 18.5 is nearer even.
    rows = [q("A", 18.5, 1.90, 1.92), q("B", 19.5, 2.10, 1.75), q("C", 18.5, 1.95, 1.87), q("D", 19.5, 2.05, 1.78)]
    assert consensus(rows)["line"] == 18.5


def test_fr05_fixture_matching_uses_us_eastern_date_and_both_teams():
    # FAKE: a 7:30 pm ET tip on 5 Jan is 00:30 UTC on 6 Jan.
    games = pd.DataFrame([{"game_id": "FAKE1", "game_date": "2026-01-05", "home": "BOS", "away": "NYK"},
                          {"game_id": "FAKE2", "game_date": "2026-01-06", "home": "BOS", "away": "NYK"}])
    fx = [{"fixtureId": "f1", "participant1Name": "Boston Celtics", "participant2Name": "New York Knicks",
           "startTime": "2026-01-06T00:30:00.000Z"}]
    m = match_fixtures(games, fx)
    assert set(m) == {"FAKE1"} and m["FAKE1"]["fixtureId"] == "f1"
