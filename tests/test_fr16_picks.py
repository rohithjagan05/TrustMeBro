"""FR-16 daily recommended picks. All data here is FAKE."""
import numpy as np
import pytest

from nba_edge import picks as P
from nba_edge.model import nb_pmf


def test_fr16_anchoring_matches_market_at_the_line():
    pmf = nb_pmf(np.array([14.0]), 10.0)[0]                       # FAKE player averaging 14
    for p_mkt in (0.40, 0.50, 0.62):
        m = P.milestones(pmf, 16.5, p_mkt)
        cdf = np.cumsum(pmf)
        s = P.anchor_shift(cdf, 16.5, p_mkt)
        assert 1 - P._cdf_at(cdf, 16.5 - s) == pytest.approx(p_mkt, abs=1e-3)
        vals = [m[t] for t in P.THRESHOLDS]
        assert all(a >= b for a, b in zip(vals, vals[1:]))       # higher marks are never more likely
    # a higher market chance at the line raises every milestone
    lo, hi = P.milestones(pmf, 16.5, 0.40), P.milestones(pmf, 16.5, 0.62)
    assert all(hi[t] >= lo[t] for t in P.THRESHOLDS)


def row(pid, name, line, p_mkt, p_model, ms, books=4, **ctx):
    return {"player_id": pid, "player_name": name, "line": line, "books": books, "market_p_over": p_mkt,
            "p_over": p_model, "prediction": True, "predicted_points": line, "milestones": ms,
            "context": {"own_status": "not listed", **ctx}}


def ms(**kw):
    base = {t: 0.0 for t in P.THRESHOLDS}
    base.update({int(k[1:]): v for k, v in kw.items()})
    return base


def test_fr16_picks_highest_likely_mark_most_likely_first_two_per_game():
    b1 = {"game_id": "G1", "matchup": "AAA @ BBB", "tip_utc": "2021-01-11T00:00:00Z", "rows": [
        row(1, "P1", 24.5, .5, .55, ms(t10=.97, t15=.91, t20=.78, t25=.45)),
        row(2, "P2", 12.5, .5, .45, ms(t10=.70)),                 # below 75%: not offered
        row(3, "P3", 18.5, .5, .5, ms(t10=.93, t15=.80)),
        row(4, "P4", 20.5, .5, .5, ms(t10=.99, t15=.95, t20=.86)),
        row(5, "P5", 30.5, .5, .5, ms(t10=.99, t20=.95), own_status="Out")]}
    b2 = {"game_id": "G2", "matchup": "CCC @ DDD", "tip_utc": "2021-01-11T01:00:00Z", "rows": [
        row(6, "P6", 8.5, .56, .6, ms(t10=.40)), row(7, "P7", 9.5, .5, .5, ms(t10=.76), books=1)]}
    mil, leans = P.candidates([b1, b2])
    assert [x["pick"] for x in mil] == ["P4 20+ points", "P3 15+ points"]   # 2 per game; P1 (78%) cut by cap
    assert all(x["p"] >= P.MIN_PICK_CONF for x in mil)
    assert leans[0]["pick"] == "P6 Over 8.5" and leans[0]["p"] == pytest.approx(0.56)
    assert all("P5" not in x["pick"] and "P7" not in x["pick"] for x in mil + leans)   # Out; 1 book


def test_fr16_every_pick_shows_reasons_and_confidence():
    b = {"game_id": "G1", "matchup": "AAA @ BBB", "tip_utc": "2021-01-11T00:00:00Z", "rows": [
        row(1, "P1", 24.5, .5, .55, ms(t10=.97, t15=.91, t20=.84), last10=[22, 25, 30, 19, 28, 24, 21, 26, 27, 23],
            pts_l10=24.5, pts_season=23.0, min_l5=36, min_season=32, opp_drtg=119, league_drtg=114, team_rest=1,
            teammates_out=["Fake Star (34 min a game)"], own_status="Questionable")]}
    md = P.render("2021-01-10", [b])
    assert "## Pick of the day" in md and "P1 20+ points**: 84% (high)" in md
    assert "Went over 19.5 in 9 of his last 10" in md
    assert "Why: Teammates out tonight: Fake Star" in md
    assert "Watch out: Second night of a back-to-back" in md and "listed Questionable" in md
    assert "Leans on the bookmakers' lines" in md and "coin flip" in md
