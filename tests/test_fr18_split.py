"""FR-18 strategy mechanics on FAKE picks (never real data, never a ledger)."""
import pandas as pd
import pytest

from nba_edge import fr18


def fake_day(rows):
    cols = ["game_date", "game_id", "player", "mode", "mark", "p", "price", "book", "value", "won"]
    out = []
    for g, pl, mode, mark, p, price, won in rows:
        out.append(["2099-01-01", g, f"FAKE {pl}", mode, mark, p, price, "draftkings", p * price - 1, won])
    return pd.DataFrame(out, columns=cols)


DAY = fake_day([("G1", "A", "safe", 10, .95, 1.05, 1), ("G1", "B", "safe", 12, .93, 1.06, 1),
                ("G1", "C", "safe", 10, .91, 1.08, 0), ("G2", "D", "safe", 15, .90, 1.10, 1),
                ("G3", "E", "safe", 10, .88, 1.12, 1), ("G4", "F", "balanced", 20, .70, 1.50, 0),
                ("G4", "G", "bold", 25, .50, 2.20, 1)])


def test_fr18_mode_list_keeps_at_most_2_per_game_ranked_by_chance():
    r = fr18.ranked(DAY, "safe")
    assert list(r["player"]) == ["FAKE A", "FAKE B", "FAKE D", "FAKE E"]


def test_fr18_doubles_and_trebles_use_different_games():
    s8 = fr18.bets_for_day(DAY, "S8")
    assert [[l["player"] for l in b["legs"]] for b in s8] == [["FAKE A", "FAKE D"]]   # only 3 games: one double
    s9 = fr18.bets_for_day(DAY, "S9")
    assert [l["game_id"] for l in s9[0]["legs"]] == ["G1", "G2", "G3"] and s9[0]["stake"] == 50
    st = fr18.settle(s9)
    assert st["price"].iat[0] == pytest.approx(1.05 * 1.10 * 1.12) and st["won"].iat[0] == 1


def test_fr18_value_bets_need_3_percent_and_kelly_stays_within_budget():
    s6 = fr18.bets_for_day(DAY, "S6")
    assert [b["legs"][0]["player"] for b in s6] == ["FAKE G", "FAKE F"]              # +10% and +5% value
    s7 = fr18.bets_for_day(DAY, "S7")
    assert sum(b["stake"] for b in s7) <= 50 and all(b["stake"] <= 15 for b in s7)


def test_fr18_settle_counts_a_loss_as_minus_stake_and_a_win_at_the_price():
    st = fr18.settle(fr18.bets_for_day(DAY, "S1"))
    assert st["profit"].tolist() == pytest.approx([0.5, 0.6, 1.0, 1.2])
    s = fr18.summary(st, ["2099-01-01"])
    assert s["staked"] == 40 and s["roi"] == pytest.approx(3.3 / 40, abs=1e-4)
