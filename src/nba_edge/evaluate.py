"""Phase 3 evaluation, following docs/PHASE3_EVAL.md (written before results).

Usage: .venv/Scripts/python -m nba_edge.evaluate
Writes data/reports/phase3/ (results JSON, calibration plot, PIT histogram).
"""
from __future__ import annotations

import json

import numpy as np
import pandas as pd

from . import features as F
from .config import ROOT, load_config
from .model import GRID, Baseline, PointsModel, nll, p_over

CFG = load_config()
H = ROOT / CFG["paths"]["data_dir"] / "history"
OUT = ROOT / CFG["paths"]["data_dir"] / "reports" / "phase3"
ORDER = ["2018-19", "2019-20", "2020-21", "2021-22", "2022-23", "2023-24", "2024-25", "2025-26", "2026-27"]
TESTS = ["2023-24", "2024-25", "2025-26", "2026-27"]
MIN_PRIOR_GAMES = 5
BOOT = 2000


def load() -> pd.DataFrame:
    pg = pd.read_csv(H / "player_games.csv.gz", dtype={"game_id": str})
    tg = pd.read_csv(H / "team_games.csv.gz", dtype={"game_id": str})
    X = F.build(pg, tg)
    return X[(X["career_games"] >= MIN_PRIOR_GAMES) & X["pts_l10"].notna()].reset_index(drop=True)


def split(X: pd.DataFrame, test: str):
    i = ORDER.index(test)
    fit_df = X[X["season"].isin(ORDER[: i - 1])]
    calib = X[X["season"] == ORDER[i - 1]]
    te = X[X["season"] == test]
    assert fit_df["game_date"].max() < calib["game_date"].min() <= calib["game_date"].max() < te["game_date"].min()
    return fit_df, calib, te


def boot_ci(diff: np.ndarray, dates: np.ndarray, seed: int = 11) -> tuple[float, float]:
    """95% interval of the mean difference, resampling whole game dates."""
    rng = np.random.default_rng(seed)
    d = pd.DataFrame({"d": diff, "t": dates}).groupby("t")["d"].agg(["sum", "count"])
    s, n = d["sum"].to_numpy(), d["count"].to_numpy()
    idx = rng.integers(0, len(d), size=(BOOT, len(d)))
    means = s[idx].sum(1) / n[idx].sum(1)
    return float(np.percentile(means, 2.5)), float(np.percentile(means, 97.5))


def run() -> dict:
    X = load()
    OUT.mkdir(parents=True, exist_ok=True)
    rows, per = [], {}
    for test in TESTS:
        fit_df, calib, te = split(X, test)
        model = PointsModel().fit(fit_df, calib)
        base = Baseline().fit(calib)
        pm, pb = model.pmf(te), base.pmf(te)
        assert np.allclose(pm.sum(1), 1) and np.allclose(pb.sum(1), 1)          # FR-04
        y = te["points"].to_numpy()
        line = np.floor(base.mean(te)) + 0.5
        over = (y > line).astype(int)
        po_m, po_b = model.p_over(te, line), np.clip(p_over(pb, line), 1e-6, 1 - 1e-6)   # model: calibrated
        r = pd.DataFrame({"season": test, "date": te["game_date"].to_numpy(), "y": y,
                          "nll_model": nll(pm, y), "nll_base": nll(pb, y),
                          "ae_model": np.abs(pm @ GRID - y), "ae_base": np.abs(base.mean(te) - y),
                          "over": over, "po_model": po_m, "po_base": po_b,
                          "pit": [pm[i, :yy].sum() + 0.5 * pm[i, yy] for i, yy in enumerate(np.clip(y, 0, 80))]})
        rows.append(r)
        d = (r["nll_base"] - r["nll_model"]).to_numpy()
        per[test] = {"n": len(r), "train_rows": len(fit_df), "calib_rows": len(calib),
                     "nll_model": r["nll_model"].mean(), "nll_base": r["nll_base"].mean(),
                     "diff": d.mean(), "diff_ci": boot_ci(d, r["date"].to_numpy()),
                     "mae_model": r["ae_model"].mean(), "mae_base": r["ae_base"].mean(),
                     "r_model": model.r, "q_early_exit": model.q, "calib_a": model.cal_a, "calib_b": model.cal_b,
                     "r_base": base.r, "model_version": model.name}
        print(f"{test}: n={len(r)} NLL model {per[test]['nll_model']:.4f} vs base {per[test]['nll_base']:.4f}; "
              f"diff {d.mean():+.4f} CI {per[test]['diff_ci'][0]:+.4f}..{per[test]['diff_ci'][1]:+.4f}")
    allr = pd.concat(rows, ignore_index=True)
    d = (allr["nll_base"] - allr["nll_model"]).to_numpy()
    lo, hi = boot_ci(d, allr["date"].to_numpy())
    ll = lambda p, o: float(-(o * np.log(p) + (1 - o) * np.log(1 - p)).mean())
    res = {"per_season": per,
           "pooled": {"n": len(allr), "nll_model": allr["nll_model"].mean(), "nll_base": allr["nll_base"].mean(),
                      "diff": d.mean(), "diff_ci": (lo, hi),
                      "mae_model": allr["ae_model"].mean(), "mae_base": allr["ae_base"].mean(),
                      "ref_line_logloss_model": ll(allr["po_model"], allr["over"]),
                      "ref_line_logloss_base": ll(allr["po_base"], allr["over"]),
                      "ref_line_brier_model": float(((allr["po_model"] - allr["over"]) ** 2).mean()),
                      "ref_line_brier_base": float(((allr["po_base"] - allr["over"]) ** 2).mean())}}
    res["pass"] = bool(lo > 0 and all(v["diff"] >= 0 for v in per.values()))
    plots(allr)
    (OUT / "results.json").write_text(json.dumps(res, indent=1, default=float), encoding="utf-8")
    allr.to_csv(OUT / "test_predictions.csv.gz", index=False)
    return res


def plots(allr: pd.DataFrame) -> None:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fig, ax = plt.subplots(1, 2, figsize=(11, 4.6))
    for name, col, mk in (("Model", "po_model", "o"), ("Recent average", "po_base", "s")):
        b = pd.cut(allr[col], np.linspace(0, 1, 11), include_lowest=True)
        g = allr.groupby(b, observed=True).agg(p=(col, "mean"), o=("over", "mean"), n=("over", "size"))
        ax[0].plot(g["p"], g["o"], marker=mk, label=name)
    ax[0].plot([0, 1], [0, 1], color="grey", lw=1, ls="--", label="Perfect")
    ax[0].set(xlabel="Predicted P(Over) at reference line", ylabel="Actual Over rate",
              title=f"Reliability, test seasons 2023-24 to 2026-27 (n={len(allr):,})")
    ax[0].legend()
    ax[1].hist(allr["pit"], bins=20, range=(0, 1), color="#4a78b5", edgecolor="white")
    ax[1].axhline(len(allr) / 20, color="grey", ls="--", lw=1)
    ax[1].set(xlabel="PIT value (flat = well calibrated)", ylabel="Player-games", title="PIT histogram, model")
    fig.tight_layout()
    fig.savefig(OUT / "calibration.png", dpi=130)


def validate(season: str = "2022-23") -> None:
    """Development check on a season before all test seasons (see PHASE3_EVAL change log)."""
    X = load()
    fit_df, calib, te = split(X, season)
    base = Baseline().fit(calib)
    pb = base.pmf(te)
    y = te["points"].to_numpy()
    line = np.floor(base.mean(te)) + 0.5
    over = (y > line).astype(int)
    for label, m in (("v1 (no early exit)", PointsModel(early_exit=False)), ("v2 (early exit)", PointsModel())):
        m.fit(fit_df, calib)
        pm = m.pmf(te)
        po = m.p_over(te, line)
        pit = np.array([pm[i, :yy].sum() + 0.5 * pm[i, yy] for i, yy in enumerate(np.clip(y, 0, 80))])
        b = pd.cut(po, [0, .3, .4, .5, .6, .7, .8, 1], include_lowest=True)
        cal = pd.DataFrame({"p": po, "o": over}).groupby(b, observed=True).agg(n=("o", "size"), pred=("p", "mean"), act=("o", "mean"))
        ll = -np.mean(over * np.log(po) + (1 - over) * np.log(1 - po))
        print(f"   calibrated Over log loss {ll:.4f}; slope a={m.cal_a:.3f}, b={m.cal_b:+.3f}")
        print(f"{label}: q={getattr(m, 'q', 0):.3f} r={m.r:.1f} NLL {nll(pm, y).mean():.4f} (base {nll(pb, y).mean():.4f}); "
              f"PIT lowest decile {np.mean(pit < 0.1):.3f}")
        print(cal.round(3).to_string())


if __name__ == "__main__":
    out = run()
    p = out["pooled"]
    print(f"POOLED n={p['n']}: NLL model {p['nll_model']:.4f} vs base {p['nll_base']:.4f}; "
          f"diff {p['diff']:+.4f} CI {p['diff_ci'][0]:+.4f}..{p['diff_ci'][1]:+.4f}; PASS={out['pass']}")
