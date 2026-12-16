"""Player points model (Phase 3: FR-04, FR-05).

Minutes first, then points per minute, giving a count distribution:
  minutes ~ Normal(mu_min, sigma) truncated to [1, 55], as a 12-point mixture;
  points | minutes ~ NegativeBinomial(mean = minutes x ppm, dispersion r).
The minutes and ppm models are trained on the fitting seasons; sigma and r are fitted on the
calibration season (the last training season), so they are learned out of sample.
"""
from __future__ import annotations

import numpy as np
import pandas as pd
from lightgbm import LGBMRegressor
from scipy import optimize, stats

from .features import FEATURES

MAX_PTS = 80
GRID = np.arange(MAX_PTS + 1)
Q = (np.arange(12) + 0.5) / 12                     # mixture points for the minutes distribution
LGBM = dict(n_estimators=400, learning_rate=0.05, num_leaves=31, min_child_samples=100,
            subsample=0.8, subsample_freq=1, colsample_bytree=0.8, random_state=7, verbose=-1)
VERSION = "points-v1 (minutes x ppm, NB mixture)"


def nb_pmf(mean: np.ndarray, r: float) -> np.ndarray:
    """Negative binomial pmf over 0..MAX_PTS per row; the tail beyond MAX_PTS is added to MAX_PTS."""
    mean = np.clip(np.asarray(mean, float), 0.05, None)[:, None]
    p = r / (r + mean)
    pmf = stats.nbinom.pmf(GRID[None, :], r, p)
    pmf[:, -1] += np.clip(1 - pmf.sum(axis=1), 0, None)
    return pmf / pmf.sum(axis=1, keepdims=True)


def nll(pmf: np.ndarray, y: np.ndarray) -> np.ndarray:
    y = np.clip(np.asarray(y, int), 0, MAX_PTS)
    return -np.log(np.clip(pmf[np.arange(len(y)), y], 1e-12, None))


def fit_r(mean_fn, y) -> float:
    """Dispersion r that minimises the mean NLL; mean_fn(r) returns a pmf."""
    res = optimize.minimize_scalar(lambda lr: nll(mean_fn(np.exp(lr)), y).mean(), bounds=(np.log(0.5), np.log(500)),
                                   method="bounded", options={"xatol": 1e-3})
    return float(np.exp(res.x))


class Baseline:
    """Recent average: NB with mean = points over the last 10 games played."""

    name = "recent average (last 10)"

    def fit(self, calib: pd.DataFrame):
        y = calib["points"].to_numpy()
        m = calib["pts_l10"].to_numpy()
        self.r = fit_r(lambda r: nb_pmf(m, r), y)
        return self

    def mean(self, X):
        return X["pts_l10"].to_numpy()

    def pmf(self, X):
        return nb_pmf(self.mean(X), self.r)


class PointsModel:
    name = VERSION

    def fit(self, fit_df: pd.DataFrame, calib: pd.DataFrame):
        self.min_model = LGBMRegressor(**LGBM).fit(fit_df[FEATURES], fit_df["minutes"])
        ppm = fit_df["points"] / fit_df["minutes"]
        self.ppm_model = LGBMRegressor(**LGBM).fit(fit_df[FEATURES], ppm, sample_weight=fit_df["minutes"])
        # Out-of-sample minutes error, learned on the calibration season.
        mu = self.min_model.predict(calib[FEATURES])
        self.sigma_model = LGBMRegressor(**{**LGBM, "n_estimators": 200}).fit(
            calib[FEATURES].assign(mu_min=mu), np.abs(calib["minutes"] - mu) * np.sqrt(np.pi / 2))
        parts = self._parts(calib)
        self.r = fit_r(lambda r: self._mix(parts, r), calib["points"].to_numpy())
        return self

    def _parts(self, X):
        mu = self.min_model.predict(X[FEATURES])
        sigma = np.clip(self.sigma_model.predict(X[FEATURES].assign(mu_min=mu)), 1.0, None)
        ppm = np.clip(self.ppm_model.predict(X[FEATURES]), 0.0, None)
        a, b = (1 - mu) / sigma, (55 - mu) / sigma
        mins = stats.truncnorm.ppf(Q[None, :], a[:, None], b[:, None], loc=mu[:, None], scale=sigma[:, None])
        return mins, ppm

    @staticmethod
    def _mix(parts, r):
        mins, ppm = parts
        pmf = np.zeros((len(ppm), MAX_PTS + 1))
        for j in range(mins.shape[1]):
            pmf += nb_pmf(mins[:, j] * ppm, r)
        return pmf / mins.shape[1]

    def pmf(self, X):
        return self._mix(self._parts(X), self.r)

    def mean(self, X):
        return self.pmf(X) @ GRID


def p_over(pmf: np.ndarray, line: np.ndarray) -> np.ndarray:
    """P(points > line) for half-point lines."""
    cdf = np.cumsum(pmf, axis=1)
    k = np.clip(np.floor(line).astype(int), 0, MAX_PTS)
    return 1 - cdf[np.arange(len(k)), k]
