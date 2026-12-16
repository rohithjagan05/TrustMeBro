"""Player points model (Phase 3: FR-04, FR-05).

Minutes first, then points per minute, giving a count distribution:
  minutes ~ Normal(mu_min, sigma) truncated to [1, 55], as a 12-point mixture, plus with
            probability q an early exit (injury, fouls, blowout) at 15-55% of mu_min;
  points | minutes ~ NegativeBinomial(mean = minutes x ppm, dispersion r).
The minutes and ppm models are trained on the fitting seasons; sigma and r are fitted on the
calibration season (the last training season), so they are learned out of sample.
"""
from __future__ import annotations

import numpy as np
import pandas as pd
from lightgbm import LGBMRegressor
from scipy import optimize, stats
from sklearn.linear_model import LogisticRegression

from .features import FEATURES

MAX_PTS = 80
GRID = np.arange(MAX_PTS + 1)
Q = (np.arange(12) + 0.5) / 12                     # mixture points for the minutes distribution
LGBM = dict(n_estimators=400, learning_rate=0.05, num_leaves=31, min_child_samples=100,
            subsample=0.8, subsample_freq=1, colsample_bytree=0.8, random_state=7, verbose=-1)
VERSION = "points-v3 (minutes x ppm, NB mixture, early-exit component, calibrated Over probability)"
EXIT_FRACS = np.array([0.15, 0.35, 0.55])   # minutes as a share of expected, when a player exits early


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

    def __init__(self, early_exit: bool = True, features: list[str] | None = None):
        self.early_exit = early_exit
        self.q = 0.0
        self.features = list(features) if features is not None else list(FEATURES)

    @property
    def F(self) -> list[str]:
        return getattr(self, "features", FEATURES)      # models pickled before inputs were configurable

    def fit(self, fit_df: pd.DataFrame, calib: pd.DataFrame):
        self.min_model = LGBMRegressor(**LGBM).fit(fit_df[self.F], fit_df["minutes"])
        ppm = fit_df["points"] / fit_df["minutes"]
        self.ppm_model = LGBMRegressor(**LGBM).fit(fit_df[self.F], ppm, sample_weight=fit_df["minutes"])
        # Out-of-sample minutes error, learned on the calibration season.
        mu = self.min_model.predict(calib[self.F])
        self.sigma_model = LGBMRegressor(**{**LGBM, "n_estimators": 200}).fit(
            calib[self.F].assign(mu_min=mu), np.abs(calib["minutes"] - mu) * np.sqrt(np.pi / 2))
        parts = self._parts(calib)
        y = calib["points"].to_numpy()
        if not self.early_exit:
            self.r = fit_r(lambda r: self._mix(parts, r, 0.0), y)
            self._fit_over_calibration(calib)
            return self
        obj = lambda v: nll(self._mix(parts, np.exp(v[1]), 1 / (1 + np.exp(-v[0]))), y).mean()
        res = optimize.minimize(obj, x0=[-3.0, np.log(10.0)], method="Nelder-Mead",
                                options={"xatol": 1e-3, "fatol": 1e-5, "maxiter": 200})
        self.q, self.r = float(1 / (1 + np.exp(-res.x[0]))), float(np.exp(res.x[1]))
        self._fit_over_calibration(calib)
        return self

    def _fit_over_calibration(self, calib: pd.DataFrame) -> None:
        """Platt scaling of P(Over) on the calibration season, at lines near each player's recent
        average (the recent-average mean rounded down, plus 0.5), where bookmakers set their lines."""
        line = np.floor(calib["pts_l10"].to_numpy()) + 0.5
        raw = np.clip(p_over(self.pmf(calib), line), 1e-4, 1 - 1e-4)
        z = np.log(raw / (1 - raw))[:, None]
        over = (calib["points"].to_numpy() > line).astype(int)
        lr = LogisticRegression(C=1e6).fit(z, over)
        self.cal_a, self.cal_b = float(lr.coef_[0][0]), float(lr.intercept_[0])

    def p_over(self, X, line) -> np.ndarray:
        """Calibrated P(points > line) for half-point lines (use this for betting and the board)."""
        raw = np.clip(p_over(self.pmf(X), np.asarray(line, float)), 1e-4, 1 - 1e-4)
        z = np.log(raw / (1 - raw))
        return 1 / (1 + np.exp(-(self.cal_a * z + self.cal_b)))

    def _parts(self, X):
        mu = self.min_model.predict(X[self.F])
        sigma = np.clip(self.sigma_model.predict(X[self.F].assign(mu_min=mu)), 1.0, None)
        ppm = np.clip(self.ppm_model.predict(X[self.F]), 0.0, None)
        a, b = (1 - mu) / sigma, (55 - mu) / sigma
        mins = stats.truncnorm.ppf(Q[None, :], a[:, None], b[:, None], loc=mu[:, None], scale=sigma[:, None])
        exits = np.clip(mu[:, None] * EXIT_FRACS[None, :], 1, None)
        return mins, exits, ppm

    @staticmethod
    def _mix(parts, r, q):
        mins, exits, ppm = parts
        normal = sum(nb_pmf(mins[:, j] * ppm, r) for j in range(mins.shape[1])) / mins.shape[1]
        if q <= 0:
            return normal
        early = sum(nb_pmf(exits[:, j] * ppm, r) for j in range(exits.shape[1])) / exits.shape[1]
        return (1 - q) * normal + q * early

    def pmf(self, X):
        return self._mix(self._parts(X), self.r, self.q)

    def mean(self, X):
        return self.pmf(X) @ GRID


def p_over(pmf: np.ndarray, line: np.ndarray) -> np.ndarray:
    """P(points > line) for half-point lines."""
    cdf = np.cumsum(pmf, axis=1)
    k = np.clip(np.floor(line).astype(int), 0, MAX_PTS)
    return 1 - cdf[np.arange(len(k)), k]
