"""Trend inputs: keep or drop (spec 17 Dec 2026), following docs/PHASE3_EVAL.md (rules frozen before results).

Data: fit 2018-19 to 2020-21, calibrate 2021-22, judge on 2022-23 (calibration-development split only).
Usage: .venv/Scripts/python -m nba_edge.trends
Writes data/reports/phase3/trends.json.
"""
from __future__ import annotations

import json

import numpy as np

from . import evaluate as E
from .features import FEATURES
from .model import PointsModel, nll

GROUPS = {
    "recent minutes and form": ["min_l1", "min_l3", "min_l5", "min_l10", "pts_l5", "pts_l10", "ppm_l10",
                                "fga_pm_l10", "fta_pm_l10", "fg3a_pm_l10"],
    "opponent defence": ["opp_drtg_l10"],
    "pace": ["team_pace_l10", "opp_pace_l10"],
    "home or away": ["home"],
    "rest and back-to-backs": ["team_rest", "days_since_played"],
    "absent teammates": ["teammates_out_prev_min"],
}
NEW = {"blowout risk": ["strength_gap", "strength_gap_abs"]}
VALID = "2022-23"


def score(fit_df, calib, va, feats) -> np.ndarray:
    m = PointsModel(features=feats).fit(fit_df, calib)
    return nll(m.pmf(va), va["points"].to_numpy())


def run() -> dict:
    X = E.load()
    fit_df, calib, va = E.split(X, VALID)
    dates = va["game_date"].to_numpy()
    base = score(fit_df, calib, va, FEATURES)
    print(f"v3 on {VALID}: NLL {base.mean():.4f} (n={len(va)})", flush=True)
    res = {"validation_season": VALID, "n": len(va), "nll_v3": float(base.mean()), "trends": {}}
    keep_set = list(FEATURES)
    for name, cols in GROUPS.items():
        s = score(fit_df, calib, va, [f for f in FEATURES if f not in cols])
        d = s - base                                   # without - with: > 0 means the trend helps
        lo, hi = E.boot_ci(d, dates)
        keep = bool(lo > 0)
        res["trends"][name] = {"inputs": cols, "test": "remove from v3", "nll_without": float(s.mean()),
                               "without_minus_with": float(d.mean()), "ci": (lo, hi), "decision": "keep" if keep else "drop"}
        if not keep:
            keep_set = [f for f in keep_set if f not in cols]
        print(f"{name}: without {s.mean():.4f}, diff {d.mean():+.5f} CI {lo:+.5f}..{hi:+.5f} -> {'keep' if keep else 'drop'}",
              flush=True)
    for name, cols in NEW.items():
        s = score(fit_df, calib, va, FEATURES + cols)
        d = base - s                                   # v3 - with: > 0 means the new trend helps
        lo, hi = E.boot_ci(d, dates)
        add = bool(lo > 0)
        res["trends"][name] = {"inputs": cols, "test": "add to v3", "nll_with": float(s.mean()),
                               "v3_minus_with": float(d.mean()), "ci": (lo, hi), "decision": "add" if add else "do not add"}
        if add:
            keep_set += cols
        print(f"{name}: with {s.mean():.4f}, diff {d.mean():+.5f} CI {lo:+.5f}..{hi:+.5f} -> {'add' if add else 'do not add'}",
              flush=True)
    res["resulting_inputs"] = keep_set
    res["changed"] = sorted(keep_set) != sorted(FEATURES)
    if res["changed"]:
        s = score(fit_df, calib, va, keep_set)
        d = base - s
        res["resulting_set"] = {"nll": float(s.mean()), "v3_minus_new": float(d.mean()), "ci": E.boot_ci(d, dates)}
        print(f"resulting set: NLL {s.mean():.4f}, v3 - new {d.mean():+.5f}", flush=True)
    E.OUT.mkdir(parents=True, exist_ok=True)
    (E.OUT / "trends.json").write_text(json.dumps(res, indent=1, default=float), encoding="utf-8")
    return res


if __name__ == "__main__":
    run()
