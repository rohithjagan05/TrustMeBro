"""FR-16 daily recommended picks: safe, balanced and bold modes. All data here is FAKE."""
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
        assert m[17] == pytest.approx(p_mkt, abs=2e-3)             # "17+" is the same as "over 16.5"
        vals = [m[t] for t in P.THRESHOLDS]
        assert all(a >= b for a, b in zip(vals, vals[1:]))       # higher marks are never more likely
    lo, hi = P.milestones(pmf, 16.5, 0.40), P.milestones(pmf, 16.5, 0.62)
    assert all(hi[t] >= lo[t] for t in P.THRESHOLDS)


def ladder(**kw):
    """FAKE chances by mark, falling linearly between the given points."""
    pts = sorted((int(k[1:]), v) for k, v in kw.items())
    xs, ys = zip(*pts)
    return {t: float(np.interp(t, xs, ys, left=ys[0], right=0.0)) for t in P.THRESHOLDS}


def test_fr16_each_mode_takes_the_highest_mark_in_its_range():
    m = ladder(t10=0.97, t20=0.87, t21=0.84, t24=0.62, t25=0.58, t28=0.41, t29=0.38)
    assert P.select(m, "safe") == 20
    assert P.select(m, "balanced") == 24
    assert P.select(m, "bold") == 28
    assert P.fair_odds(0.8) == 1.25


def row(pid, name, m, books=4, p_mkt=.5, **ctx):
    return {"player_id": pid, "player_name": name, "line": 18.5, "books": books, "market_p_over": p_mkt,
            "p_over": .5, "prediction": True, "predicted_points": 18.0, "milestones": m,
            "context": {"own_status": "not listed", **ctx}}


def test_fr16_picks_most_likely_first_two_per_game_and_skip_out_or_thin_lines():
    b1 = {"game_id": "G1", "matchup": "AAA @ BBB", "tip_utc": "2021-01-11T00:00:00Z", "rows": [
        row(1, "P1", ladder(t10=.95, t15=.91, t16=.80)), row(3, "P3", ladder(t10=.93, t11=.70)),
        row(4, "P4", ladder(t10=.99, t20=.86, t21=.70)), row(5, "P5", ladder(t10=.99, t20=.95), own_status="Out")]}
    b2 = {"game_id": "G2", "matchup": "CCC @ DDD", "tip_utc": "2021-01-11T01:00:00Z", "rows": [
        row(6, "P6", ladder(t10=.40), p_mkt=.56), row(7, "P7", ladder(t10=.99, t12=.9), books=1)]}
    safe, leans = P.candidates([b1, b2], mode="safe")
    assert [x["pick"] for x in safe] == ["P3 10+ points", "P1 15+ points"]   # 93%, 91%; P4 (86%) cut: 2 per game
    assert leans[0]["pick"] == "P6 Over 18.5" and leans[0]["p"] == pytest.approx(0.56)
    allp = [x["pick"] for m in P.MODES for x in P.candidates([b1, b2], per_game=None, mode=m)[0]]
    assert not any(n.startswith(("P5", "P7")) for n in allp)            # Out; 1 book


def test_fr16_every_pick_shows_reasons_confidence_and_fair_odds():
    b = {"game_id": "G1", "matchup": "AAA @ BBB", "tip_utc": "2021-01-11T00:00:00Z", "rows": [
        row(1, "P1", ladder(t10=.97, t20=.86, t21=.84, t24=.62, t25=.58, t28=.41, t29=.38),
            last10=[22, 25, 30, 19, 28, 24, 21, 26, 27, 23], pts_l10=24.5, pts_season=23.0, min_l5=36, min_season=32,
            opp_drtg=119, league_drtg=114, team_rest=1, teammates_out=["Fake Star (34 min a game)"],
            own_status="Questionable")]}
    md = P.render("2021-01-10", [b])
    assert "## Pick of the day" in md and "P1 20+ points**: 86% (high), fair odds 1.16" in md
    assert "## Balanced picks" in md and "P1 24+ points" in md and "## Bold picks" in md and "P1 28+ points" in md
    assert "Went over 19.5 in 9 of his last 10" in md
    assert "Why: Teammates out tonight: Fake Star" in md
    assert "Watch out: Second night of a back-to-back" in md and "listed Questionable" in md
