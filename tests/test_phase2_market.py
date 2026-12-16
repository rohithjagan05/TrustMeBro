"""Phase 2 market baseline tests (FR-03, FR-06). Prices below are FAKE, chosen for hand-worked answers."""
import pytest

from nba_edge.market import compare_books, devig, expected_value, margin


@pytest.mark.parametrize("over, under", [(1.91, 1.91), (1.8, 2.05), (1.25, 4.0), (3.6, 1.28), (1.01, 30.0)])
def test_fr03_fair_probabilities_sum_to_one(over, under):
    po, pu = devig(over, under)
    assert po + pu == pytest.approx(1.0, abs=1e-12)
    assert 0 < po < 1 and 0 < pu < 1


def test_fr03_hand_worked_devig():
    # 1.8 -> 0.555556, 2.0 -> 0.5; total 1.055556; fair over = 0.555556 / 1.055556 = 0.526316
    po, pu = devig(1.8, 2.0)
    assert po == pytest.approx(0.526316, abs=1e-6) and pu == pytest.approx(0.473684, abs=1e-6)
    assert margin(1.8, 2.0) == pytest.approx(0.055556, abs=1e-6)
    assert devig(2.0, 2.0) == (0.5, 0.5)


@pytest.mark.parametrize("p_win, p_push, price, ev", [
    (0.55, 0.0, 1.91, 0.0505),     # 0.55 * 0.91 - 0.45
    (0.50, 0.0, 1.91, -0.045),     # 0.50 * 0.91 - 0.50
    (0.50, 0.0, 2.00, 0.0),
    (0.45, 0.10, 2.00, 0.0),       # whole-number line: push returns the stake; 0.45 * 1 - 0.45
    (0.45, 0.10, 2.10, 0.045),     # 0.45 * 1.1 - 0.45
    (0.40, 0.20, 2.50, 0.20),      # 0.40 * 1.5 - 0.40
])
def test_fr06_expected_value_matches_hand_worked_cases(p_win, p_push, price, ev):
    assert expected_value(p_win, p_push, price) == pytest.approx(ev, abs=1e-12)


def test_fr06_rejects_impossible_probabilities():
    with pytest.raises(ValueError):
        expected_value(0.7, 0.4, 2.0)


def test_fr03_compare_books_uses_median_fair_and_best_prices():
    quotes = [{"bookmaker": "fakeA", "over": 1.9, "under": 1.9},
              {"bookmaker": "fakeB", "over": 2.0, "under": 1.8},
              {"bookmaker": "fakeC", "over": 1.8, "under": 2.0}]
    c = compare_books(quotes)
    assert c["fair_over"] == pytest.approx(0.5)              # median of 0.4737, 0.5, 0.5263
    assert c["best_over"] == ("fakeB", 2.0) and c["best_under"] == ("fakeC", 2.0)
    assert c["ev_best_over"] == pytest.approx(0.0)           # 0.5 * 1.0 - 0.5
