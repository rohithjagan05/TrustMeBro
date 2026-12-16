"""Phase 3 model tests (FR-02, FR-04, FR-05). All data here is FAKE and generated in the test."""
import numpy as np
import pandas as pd
import pytest

from nba_edge import features as F
from nba_edge.evaluate import ORDER, split
from nba_edge.history import add_missed_games, team_games
from nba_edge.model import GRID, Baseline, PointsModel, nb_pmf, p_over


def fake_history(seed=3, seasons=("2018-19", "2019-20", "2020-21"), games=40):
    """FAKE league: 4 teams, 6 players each, round-robin games."""
    rng = np.random.default_rng(seed)
    teams = ["AAA", "BBB", "CCC", "DDD"]
    rows, gid = [], 0
    for si, season in enumerate(seasons):
        start = pd.Timestamp(f"{2018 + si}-10-20")
        for g in range(games):
            date = (start + pd.Timedelta(days=2 * g)).strftime("%Y-%m-%d")
            pairs = [(teams[0], teams[1 + g % 3]), tuple(t for t in teams[1:] if t != teams[1 + g % 3])]
            for home, away in pairs:
                gid += 1
                for team, opp, is_home in ((home, away, 1), (away, home, 0)):
                    for k in range(6):
                        pid = teams.index(team) * 10 + k
                        if rng.random() < 0.08:
                            continue                              # missed game
                        mins = float(np.clip(rng.normal(34 - 4 * k, 4), 1, 48))
                        rows.append(dict(season=season, game_id=f"FAKE{gid:06d}", game_date=date, player_id=pid,
                                         player_name=f"Fake {pid}", team=team, home=is_home, opp=opp,
                                         minutes=round(mins), points=int(rng.poisson(mins * (0.6 - 0.05 * k))),
                                         fga=int(mins * 0.4), fta=int(mins * 0.1), fg3a=int(mins * 0.15),
                                         tov=2, oreb=1, ast=3, inferred_dnp=0))
    pg = add_missed_games(pd.DataFrame(rows))
    return pg, team_games(pg)


def test_fr02_features_use_only_past_games():
    pg, tg = fake_history()
    base = F.build(pg, tg)
    target = base.iloc[len(base) // 2]
    changed = pg.copy()
    m = (changed["player_id"] == target["player_id"]) & (changed["game_id"] == target["game_id"])
    changed.loc[m, ["points", "minutes", "fga"]] = [99, 47.0, 40]      # rewrite this game's outcome
    after = F.build(changed, team_games(changed))
    row = lambda df: df[(df["player_id"] == target["player_id"]) & (df["game_id"] == target["game_id"])][F.FEATURES + F.EXTRA]
    pd.testing.assert_frame_equal(row(base).reset_index(drop=True), row(after).reset_index(drop=True))
    later = after[(after["player_id"] == target["player_id"]) & (after["game_date"] > target["game_date"])]
    assert later["pts_l5"].iloc[0] != base.set_index(["player_id", "game_id"]).loc[
        (target["player_id"], later["game_id"].iloc[0]), "pts_l5"]   # ...but the next game's features do change


def test_fr04_distributions_sum_to_one_and_over_probability():
    pmf = nb_pmf(np.array([0.1, 5.0, 25.0, 70.0]), r=8.0)
    assert np.allclose(pmf.sum(axis=1), 1.0) and (pmf >= 0).all()
    one = np.zeros((1, GRID.size)); one[0, 20] = 1.0
    assert p_over(one, np.array([19.5]))[0] == pytest.approx(1.0)
    assert p_over(one, np.array([20.5]))[0] == pytest.approx(0.0)


def test_fr04_fr05_model_trains_on_past_and_predicts_valid_distributions(monkeypatch):
    pg, tg = fake_history()
    X = F.build(pg, tg)
    X = X[X["career_games"] >= 5].reset_index(drop=True)
    monkeypatch.setattr("nba_edge.evaluate.ORDER", ["2018-19", "2019-20", "2020-21"])
    fit_df, calib, te = split(X, "2020-21")
    assert fit_df["game_date"].max() < calib["game_date"].min() and calib["game_date"].max() < te["game_date"].min()
    m = PointsModel().fit(fit_df, calib)
    pm = m.pmf(te)
    assert np.allclose(pm.sum(axis=1), 1.0)
    assert np.allclose(Baseline().fit(calib).pmf(te).sum(axis=1), 1.0)
