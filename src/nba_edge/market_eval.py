"""Phase 3 market comparison on past games (FR-05), following docs/PHASE3_EVAL.md
("Market comparison on past games", frozen 17 Dec 2026 before any result).

Steps:
  fetch  - OddsPapi finished fixtures and filtered historical player points odds (free, no quota)
           for every game in data/history since 1 Jan 2026; cached under data/backtest/.
  lines  - pick-time (tip - 60 min) and closing consensus lines per player, matched to box scores.
  run    - walk-forward v3 predictions, market vs model vs blend, paper betting check.

Usage: .venv/Scripts/python -m nba_edge.market_eval fetch [--limit N] | lines | run
Nothing here writes to the ledger tables or to odds_snapshots.
"""
from __future__ import annotations

import argparse
import gzip
import json
from collections import Counter
from datetime import datetime, timedelta, timezone
from statistics import median
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

from .config import ROOT, load_config
from .logger import OddsPapi, closing_lines, log, parse_utc, team_tricode
from .market import devig, expected_value
from .names import name_key

CFG = load_config()
DATA = ROOT / CFG["paths"]["data_dir"]
H = DATA / "history"
OUT = DATA / "backtest"
HIST = OUT / "hist"
ET = ZoneInfo("America/New_York")
START = "2026-01-01"
VAL_END = "2026-06-30"           # w is chosen on games up to here; 2026-27 games are the honest check
PICK_MIN = 60
MIN_BOOKS = 2
MIN_EV = 0.03
W_SPEC = 0.25
GRID_W = np.round(np.arange(0, 1.0001, 0.05), 2)
BOOT = 2000


# ---------------------------------------------------------------- fetch

def games_since(start: str = START) -> pd.DataFrame:
    """One row per game: game_id, US date, home and away tricodes (from the box-score history)."""
    pg = pd.read_csv(H / "player_games.csv.gz", dtype={"game_id": str},
                     usecols=["season", "game_id", "game_date", "team", "home", "opp"])
    pg = pg[pg["game_date"] >= start]
    g = pg.drop_duplicates(["game_id", "team"])
    home = g[g["home"] == 1].set_index("game_id")
    out = home[["season", "game_date"]].assign(home=home["team"], away=home["opp"]).reset_index()
    return out.sort_values(["game_date", "game_id"]).reset_index(drop=True)


def _fixtures(api: OddsPapi, frm: str, to: str) -> list[dict]:
    f = OUT / f"fixtures_132_{frm}_{to}.json"
    if f.exists():
        return json.loads(f.read_text(encoding="utf-8"))
    r = api.call("fixtures", {"tournamentId": CFG["oddspapi"]["nba_tournament_id"], "statusId": 2,
                              "from": frm, "to": to})
    r.raise_for_status()
    f.write_text(r.text, encoding="utf-8")
    return r.json()


def match_fixtures(games: pd.DataFrame, fixtures: list[dict]) -> dict[str, dict]:
    """Same two teams, and the fixture's start (US Eastern date) on the game's US date."""
    idx: dict[tuple, list] = {}
    for f in fixtures:
        t1, t2 = team_tricode(f.get("participant1Name", "")), team_tricode(f.get("participant2Name", ""))
        d = parse_utc(f["startTime"]).astimezone(ET).date().isoformat()
        idx.setdefault((frozenset((t1, t2)), d), []).append(f)
    out = {}
    for g in games.itertuples():
        c = idx.get((frozenset((g.home, g.away)), g.game_date), [])
        if len(c) == 1:
            out[g.game_id] = c[0]
    return out


def job_fetch(limit: int | None = None) -> None:
    HIST.mkdir(parents=True, exist_ok=True)
    api = OddsPapi()
    if not api.key:
        raise SystemExit("ODDSPAPI_KEY missing from .env")
    today = datetime.now(timezone.utc).date()
    fixtures = _fixtures(api, START, "2026-07-01") + _fixtures(api, "2026-09-15", today.isoformat())
    games = games_since()
    fx = match_fixtures(games, fixtures)
    unmatched = games[~games["game_id"].isin(fx)]
    unmatched.to_csv(OUT / "unmatched_games.csv", index=False)
    print(f"{len(games)} games since {START}; {len(fx)} matched to OddsPapi fixtures; {len(unmatched)} unmatched "
          f"(listed in data/backtest/unmatched_games.csv)")
    oc = CFG["oddspapi"]
    markets = {str(m["marketId"]): m for m in api.cached("markets", {"sportId": oc["sport_id"]}, "markets", 30)
               if m.get("marketType") == "playertotals-points" and m.get("period") == "result"}
    outcome_ids = ",".join(str(o["outcomeId"]) for m in markets.values() for o in m["outcomes"])
    done = 0
    for gid, f in fx.items():
        path = HIST / f"{gid}.json.gz"
        if path.exists():
            continue
        if limit is not None and done >= limit:
            break
        r = api.call("historical-odds", {"fixtureId": f["fixtureId"], "bookmakers": ",".join(oc["closing_bookmakers"]),
                                         "outcomeId": outcome_ids})
        done += 1
        if r.status_code != 200:
            log("market_eval", "gap", f"historical-odds HTTP {r.status_code}", gid)
            print(gid, "HTTP", r.status_code)
            continue
        body = {"fetched_utc": datetime.now(timezone.utc).isoformat(), "game_id": gid, "fixture": f,
                "outcome_filter": "playertotals-points, period result", "data": r.json()}
        with gzip.open(path, "wt", encoding="utf-8") as fh:
            json.dump(body, fh)
        if done % 25 == 0:
            print(f"fetched {done} games", flush=True)
    print(f"fetched {done} new games; {len(list(HIST.glob('*.json.gz')))} on disk")


# ---------------------------------------------------------------- lines

def consensus(rows: list[dict]) -> dict | None:
    """Main line per book (prices closest to even); consensus = main line most books share,
    ties to the line whose books' prices are nearer even. Needs MIN_BOOKS books."""
    main: dict[str, dict] = {}
    for r in rows:
        cur = main.get(r["bookmaker"])
        if cur is None or abs(r["over"] - r["under"]) < abs(cur["over"] - cur["under"]):
            main[r["bookmaker"]] = r
    by_line: dict[float, list] = {}
    for r in main.values():
        by_line.setdefault(r["line"], []).append(r)
    top = max(len(v) for v in by_line.values())
    tied = [l for l, v in by_line.items() if len(v) == top]
    line = min(tied, key=lambda l: np.mean([abs(r["over"] - r["under"]) for r in by_line[l]]))
    books = by_line[line]
    if len(books) < MIN_BOOKS:
        return None
    best_o = max(books, key=lambda r: r["over"])
    best_u = max(books, key=lambda r: r["under"])
    return {"line": line, "books": len(books), "p_mkt": median(devig(r["over"], r["under"])[0] for r in books),
            "best_over": best_o["over"], "best_over_book": best_o["bookmaker"],
            "best_under": best_u["under"], "best_under_book": best_u["bookmaker"]}


def job_lines() -> pd.DataFrame:
    oc = CFG["oddspapi"]
    markets = {str(m["marketId"]): m for m in json.loads((DATA / "oddspapi_markets.json").read_text(encoding="utf-8"))
               if m.get("marketType") == "playertotals-points" and m.get("period") == "result"}
    players = json.loads((DATA / "oddspapi_players.json").read_text(encoding="utf-8"))
    names = {str(p["playerId"]): p["playerName"] for t in players["participants"].values() for p in t["players"]}
    pg = pd.read_csv(H / "player_games.csv.gz", dtype={"game_id": str})
    pg = pg[pg["game_date"] >= START]
    box = {gid: d for gid, d in pg.groupby("game_id")}
    out, stats = [], Counter()
    for path in sorted(HIST.glob("*.json.gz")):
        body = json.load(gzip.open(path, "rt", encoding="utf-8"))
        gid, fx = body["game_id"], body["fixture"]
        tip = parse_utc(fx.get("trueStartTime") or fx["startTime"])
        b = box[gid]
        keys: dict[str, list] = {}
        for r in b.itertuples():
            keys.setdefault(name_key(r.player_name), []).append(r)
        stats["games"] += 1
        got_any = False
        for when, t in (("pick", tip - timedelta(minutes=PICK_MIN)), ("close", tip)):
            per_player: dict[str, list] = {}
            for x in closing_lines(body["data"], markets, t):
                per_player.setdefault(x["player_id"], []).append(x)
            for opid, rows in per_player.items():
                stats[f"{when}_players"] += 1
                raw = names.get(opid)
                cands = keys.get(name_key(raw)) if raw else None
                if not cands or len(cands) != 1:
                    stats[f"{when}_unmatched"] += 1
                    continue
                r = cands[0]
                if r.inferred_dnp or not (r.minutes > 0):
                    stats[f"{when}_did_not_play"] += 1
                    continue
                c = consensus(rows)
                if c is None:
                    stats[f"{when}_under_{MIN_BOOKS}_books"] += 1
                    continue
                got_any = True
                out.append({"when": when, "game_id": gid, "game_date": r.game_date, "season": r.season,
                            "player_id": int(r.player_id), "player_name": r.player_name, "points": int(r.points),
                            "tip_utc": tip.isoformat(), **c})
        stats["games_with_lines"] += got_any
    df = pd.DataFrame(out)
    df.to_csv(OUT / "lines.csv.gz", index=False)
    (OUT / "lines_stats.json").write_text(json.dumps(stats, indent=1), encoding="utf-8")
    print(dict(stats))
    if len(df):
        print(df.groupby(["when", "season"]).size())
    return df


# ---------------------------------------------------------------- run

def predictions(lines: pd.DataFrame) -> pd.DataFrame:
    """Calibrated P(Over) from the v3 walk-forward model for each line's season (same split as evaluate.py)."""
    from . import evaluate as E
    from .model import PointsModel

    X = E.load()
    X["player_id"] = X["player_id"].astype(int)
    parts = []
    for season in sorted(lines["season"].unique()):
        fit_df, calib, te = E.split(X, season)
        model = PointsModel().fit(fit_df, calib)
        L = lines[lines["season"] == season].merge(te, on=["game_id", "player_id"], how="left",
                                                   suffixes=("", "_x"), indicator=True)
        has = L["_merge"] == "both"
        L["p_model"] = np.nan
        L.loc[has, "p_model"] = model.p_over(L[has], L.loc[has, "line"].to_numpy())
        parts.append(L[list(lines.columns) + ["p_model"]])
        print(f"{season}: model fitted (q {model.q:.3f}, r {model.r:.2f}); {has.sum()} of {len(L)} lines predicted")
    return pd.concat(parts, ignore_index=True)


def logloss(p, y):
    p = np.clip(p, 1e-6, 1 - 1e-6)
    return -(y * np.log(p) + (1 - y) * np.log(1 - p))


def boot_ci(x: np.ndarray, dates: np.ndarray, seed: int = 11) -> tuple[float, float]:
    from .evaluate import boot_ci as b
    return b(x, dates, seed)


def scores(d: pd.DataFrame, w: float) -> dict:
    y = d["over"].to_numpy()
    pm, pmod = d["p_mkt"].to_numpy(), d["p_model"].to_numpy()
    pb = pm + w * (pmod - pm)
    lm, lmod, lb = logloss(pm, y), logloss(pmod, y), logloss(pb, y)
    diff = lm - lb
    return {"n": int(len(d)), "dates": int(d["game_date"].nunique()), "w": float(w),
            "logloss_market": float(lm.mean()), "logloss_model": float(lmod.mean()), "logloss_blend": float(lb.mean()),
            "brier_market": float(((pm - y) ** 2).mean()), "brier_model": float(((pmod - y) ** 2).mean()),
            "brier_blend": float(((pb - y) ** 2).mean()),
            "market_minus_blend": float(diff.mean()), "market_minus_blend_ci": boot_ci(diff, d["game_date"].to_numpy()),
            "market_minus_model": float((lm - lmod).mean()),
            "market_minus_model_ci": boot_ci(lm - lmod, d["game_date"].to_numpy())}


def bets(pick: pd.DataFrame, close: pd.DataFrame, w: float) -> dict:
    """Flat 1-unit bets wherever the blend gives >= 3% EV at the best price; pushes return the stake."""
    pb = pick["p_mkt"] + w * (pick["p_model"] - pick["p_mkt"])
    rows = []
    for side, p, price in (("Over", pb, pick["best_over"]), ("Under", 1 - pb, pick["best_under"])):
        ev = np.array([expected_value(pp, 0.0, pr) for pp, pr in zip(p, price)])
        b = pick[ev >= MIN_EV].assign(side=side, p=p[ev >= MIN_EV], price=price[ev >= MIN_EV], ev=ev[ev >= MIN_EV])
        rows.append(b)
    b = pd.concat(rows, ignore_index=True)
    if b.empty:
        return {"w": w, "bets": 0}
    push = b["points"] == b["line"]
    won = np.where(b["side"] == "Over", b["points"] > b["line"], b["points"] < b["line"])
    b["profit"] = np.where(push, 0.0, np.where(won, b["price"] - 1, -1.0))
    c = close.set_index(["game_id", "player_id"])[["line", "p_mkt"]]
    j = b.join(c, on=["game_id", "player_id"], rsuffix="_close")
    same = j["line_close"] == j["line"]
    p_close = np.where(j["side"] == "Over", j["p_mkt_close"], 1 - j["p_mkt_close"])
    clv = (j["price"] * p_close - 1)[same]
    return {"w": float(w), "bets": int(len(b)), "over_bets": int((b["side"] == "Over").sum()),
            "won": int(won[~push].sum()), "pushes": int(push.sum()),
            "roi": float(b["profit"].mean()), "roi_ci": boot_ci(b["profit"].to_numpy(), b["game_date"].to_numpy()),
            "mean_ev_claimed": float(b["ev"].mean()),
            "clv_n": int(same.sum()), "clv_mean": float(clv.mean()) if same.any() else None,
            "clv_ci": boot_ci(clv.to_numpy(), j.loc[same, "game_date"].to_numpy()) if same.sum() > 1 else None}


def job_run() -> dict:
    lines = pd.read_csv(OUT / "lines.csv.gz", dtype={"game_id": str})
    df = predictions(lines)
    n0 = len(df)
    df = df[df["p_model"].notna()].copy()
    push = df["points"] == df["line"]
    df["over"] = (df["points"] > df["line"]).astype(int)
    res = {"rules": "docs/PHASE3_EVAL.md, past-games market comparison (frozen 17 Dec 2026)",
           "model": "v3 (commit 48d5ba8)", "lines_total": n0, "lines_no_model_prediction": int(n0 - len(df)),
           "pushes_left_out_of_scores": int(push.sum())}
    sc = df[~push]
    pick, close = sc[sc["when"] == "pick"], sc[sc["when"] == "close"]
    val = pick[pick["game_date"] <= VAL_END]
    test = pick[pick["game_date"] > VAL_END]
    grid = {float(w): float(logloss(val["p_mkt"] + w * (val["p_model"] - val["p_mkt"]), val["over"]).mean())
            for w in GRID_W}
    w_best = min(grid, key=grid.get)
    res["w_grid_validation_logloss"] = grid
    res["w_chosen"] = w_best
    res["pick_time"] = {"all_w_spec": scores(pick, W_SPEC), "validation_w_spec": scores(val, W_SPEC),
                        "test_w_spec": scores(test, W_SPEC), "test_w_chosen": scores(test, w_best)}
    res["closing"] = {"all_w_spec": scores(close, W_SPEC)}
    res["model_adds_information_on_2026_27"] = bool(w_best > 0 and len(test)
                                                    and res["pick_time"]["test_w_chosen"]["market_minus_blend_ci"][0] > 0)
    pk_all = df[df["when"] == "pick"]
    cl_all = df[df["when"] == "close"]
    res["betting"] = {
        "validation_w_spec": bets(pk_all[pk_all["game_date"] <= VAL_END], cl_all, W_SPEC),
        "test_w_spec": bets(pk_all[pk_all["game_date"] > VAL_END], cl_all, W_SPEC),
        "test_w_chosen": bets(pk_all[pk_all["game_date"] > VAL_END], cl_all, w_best),
    }
    (OUT / "results.json").write_text(json.dumps(res, indent=1, default=float), encoding="utf-8")
    df.to_csv(OUT / "predictions.csv.gz", index=False)
    print(json.dumps(res, indent=1, default=float))
    return res


def main(argv=None) -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("job", choices=["fetch", "lines", "run"])
    ap.add_argument("--limit", type=int)
    a = ap.parse_args(argv)
    OUT.mkdir(parents=True, exist_ok=True)
    {"fetch": lambda: job_fetch(a.limit), "lines": job_lines, "run": job_run}[a.job]()


if __name__ == "__main__":
    main()
