"""FR-18: splitting and combining the daily picks at real milestone prices (rules: docs/FR18_EVAL.md, frozen
19 Dec 2026 before any result).

Usage:
  python -m nba_edge.fr18 fetch [--limit N]   OddsPapi free historical points ladders (DraftKings, FanDuel)
  python -m nba_edge.fr18 run                 the evaluation, once; writes docs/evidence/fr18_results.json
"""
from __future__ import annotations

import argparse
import gzip
import json
from datetime import datetime, timezone

import numpy as np
import pandas as pd

from .config import ROOT, load_config
from .logger import OddsPapi, log, parse_utc
from .names import name_key

CFG = load_config()
BT = ROOT / CFG["paths"]["data_dir"] / "backtest"
LADDER = BT / "ladder"
CFG_DATA = ROOT / CFG["paths"]["data_dir"]
BOOKS = ("draftkings", "fanduel")


def ladder_market(markets: list[dict]) -> dict:
    """The 'players-points' (period result) market: outcomes '0', '1+', '2+' ... -> mark as int."""
    m = [x for x in markets if x.get("marketType") == "players-points" and x.get("period") == "result"]
    if len(m) != 1:
        raise RuntimeError(f"expected one players-points market, found {len(m)}")
    marks = {}
    for o in m[0]["outcomes"]:
        name = str(o["outcomeName"])
        if name.endswith("+"):
            marks[str(o["outcomeId"])] = int(name[:-1])
    return {"market_id": str(m[0]["marketId"]), "marks": marks}


def pick_games() -> list[str]:
    lines = pd.read_csv(BT / "lines.csv.gz", dtype={"game_id": str})
    return sorted({g.zfill(10) for g in lines.loc[lines["when"] == "pick", "game_id"]})


def fetch(limit: int | None = None) -> None:
    api = OddsPapi()
    if not api.key:
        raise SystemExit("ODDSPAPI_KEY missing")
    LADDER.mkdir(parents=True, exist_ok=True)
    lm = ladder_market(api.cached("markets", {"sportId": CFG["oddspapi"]["sport_id"]}, "markets", 30))
    outcome_ids = ",".join(lm["marks"])
    games, done, failed = pick_games(), 0, 0
    for gid in games:
        path = LADDER / f"{gid}.json.gz"
        if path.exists():
            continue
        if limit is not None and done >= limit:
            break
        fx = json.load(gzip.open(BT / "hist" / f"{gid}.json.gz", "rt", encoding="utf-8"))["fixture"]
        r = api.call("historical-odds", {"fixtureId": fx["fixtureId"], "bookmakers": ",".join(BOOKS),
                                         "outcomeId": outcome_ids})
        done += 1
        if r.status_code != 200:
            failed += 1
            log("fr18", "gap", f"historical-odds HTTP {r.status_code}", gid)
            continue
        body = {"fetched_utc": datetime.now(timezone.utc).isoformat(), "game_id": gid, "fixture": fx,
                "outcome_filter": "players-points ladder, period result", "data": r.json()}
        with gzip.open(path, "wt", encoding="utf-8") as fh:
            json.dump(body, fh)
        if done % 25 == 0:
            print(f"fetched {done}", flush=True)
    print(f"fetched {done} games ({failed} failed); {len(list(LADDER.glob('*.json.gz')))} of {len(games)} on disk")


# ---------------------------------------------------------------- prices and picks (docs/FR18_EVAL.md)

PICK_MIN = 60
TRAIN_END, TEST_START, TEST_END = "2026-11-15", "2026-11-16", "2026-12-14"
BUDGET, BANKROLL = 50.0, 500.0
MODE_NAMES = ("safe", "balanced", "bold")


def ladder_prices(body: dict, lm: dict, names: dict[str, str]) -> dict[str, dict[int, tuple[float, str]]]:
    """name_key -> {mark: (best price, book)}: per book the last active price created before tip - 60 min."""
    fx = body["fixture"]
    cut = parse_utc(fx.get("trueStartTime") or fx["startTime"]) - pd.Timedelta(minutes=PICK_MIN)
    out: dict[str, dict[int, tuple[float, str]]] = {}
    for book, b in body["data"].get("bookmakers", {}).items():
        if book not in BOOKS:
            continue
        mk = b.get("markets", {}).get(lm["market_id"], {})
        for oid, o in mk.get("outcomes", {}).items():
            mark = lm["marks"].get(oid)
            if mark is None:
                continue
            for pid, prices in o.get("players", {}).items():
                pre = [x for x in prices if parse_utc(x["createdAt"]) < cut]
                if not pre:
                    continue
                last = max(pre, key=lambda x: x["createdAt"])
                if not last.get("active") or not last.get("price"):
                    continue
                key = name_key(names.get(pid, ""))
                if not key:
                    continue
                cur = out.setdefault(key, {}).get(mark)
                price = float(last["price"])
                if cur is None or price > cur[0]:
                    out[key][mark] = (price, book)
    return out


def universe() -> pd.DataFrame:
    """One row per player line, mode and pick: the pick each mode offers on bettable marks, its chance, best
    price and outcome."""
    from . import evaluate as E
    from .board import load_model
    from .picks import milestones, select

    lm = ladder_market(json.loads((CFG_DATA / "oddspapi_markets.json").read_text(encoding="utf-8")))
    players = json.loads((CFG_DATA / "oddspapi_players.json").read_text(encoding="utf-8"))
    names = {str(p["playerId"]): p["playerName"] for t in players["participants"].values() for p in t["players"]}
    lines = pd.read_csv(BT / "lines.csv.gz", dtype={"game_id": str})
    lines = lines[lines["when"] == "pick"].copy()
    lines["game_id"] = lines["game_id"].str.zfill(10)
    X = E.load()
    X["player_id"] = X["player_id"].astype(int)
    prices, missing = {}, []
    for gid in lines["game_id"].unique():
        f = LADDER / f"{gid}.json.gz"
        if not f.exists():
            missing.append(gid)
            continue
        prices[gid] = ladder_prices(json.load(gzip.open(f, "rt", encoding="utf-8")), lm, names)
    rows, stats = [], {"lines": 0, "lines_with_model": 0, "lines_with_ladder": 0, "games_missing_ladder": missing}
    for season, L in lines.groupby("season"):
        J = L.merge(X[X["season"] == season], on=["game_id", "player_id"], suffixes=("", "_x"))
        stats["lines"] += len(L)
        stats["lines_with_model"] += len(J)
        if not len(J):
            continue
        pmf = load_model(season).pmf(J)
        for i in range(len(J)):
            r = J.iloc[i]
            pr = prices.get(r["game_id"], {}).get(name_key(r["player_name"]), {})
            if not pr:
                continue
            stats["lines_with_ladder"] += 1
            m = milestones(pmf[i], r["line"], r["p_mkt"])
            bettable = {t: p for t, p in m.items() if t in pr}
            for mode in MODE_NAMES:
                t = select(bettable, mode)
                if t is None:
                    continue
                price, book = pr[t]
                rows.append({"game_date": r["game_date"], "game_id": r["game_id"], "player": r["player_name"],
                             "mode": mode, "mark": t, "p": float(m[t]), "price": price, "book": book,
                             "value": float(m[t]) * price - 1, "won": int(r["points"] >= t)})
    return pd.DataFrame(rows), stats


def ranked(day: pd.DataFrame, mode: str) -> pd.DataFrame:
    """A mode's list as the app ranks it: chance high to low (ties: higher mark), at most 2 per game."""
    d = day[day["mode"] == mode].sort_values(["p", "mark"], ascending=[False, False])
    return d[d.groupby("game_id").cumcount() < 2]


def distinct_games(d: pd.DataFrame, k: int) -> pd.DataFrame:
    return d.drop_duplicates("game_id").head(k)


def bets_for_day(day: pd.DataFrame, s: str) -> list[dict]:
    """[{legs: [row, ...], stake}] for strategy s on one game day."""
    single = lambda d, stake: [{"legs": [r], "stake": stake} for r in d.to_dict("records")]
    safe, bal, bold = (ranked(day, m) for m in MODE_NAMES)
    if s == "S1":
        return single(safe.head(5), 10)
    if s == "S2":
        return single(bal.head(5), 10)
    if s == "S3":
        return single(bold.head(5), 10)
    if s == "S4":
        return single(safe.head(1), 50)
    if s == "S5":
        out = []
        for d, share in ((safe, 25), (bal, 15), (bold, 10)):
            top = d.head(3)
            if len(top):
                out += single(top, max(1, round(share / len(top))))
        return out
    if s in ("S6", "S7"):
        # every pick in any mode with 3%+ value, no per-game cap; at most 10, highest value first
        v = day[day["value"] >= 0.03].sort_values("value", ascending=False).head(10)
        if not len(v):
            return []
        if s == "S6":
            return single(v, max(1, round(BUDGET / len(v))))
        stakes = [min(15.0, r["value"] / (r["price"] - 1) / 4 * BANKROLL) for r in v.to_dict("records")]
        k = min(1.0, BUDGET / sum(stakes))
        return [{"legs": [r], "stake": max(1, round(st * k))} for r, st in zip(v.to_dict("records"), stakes)]
    if s == "S8":
        top = distinct_games(safe, 4).to_dict("records")
        return [{"legs": top[i:i + 2], "stake": 25} for i in (0, 2) if len(top[i:i + 2]) == 2]
    if s == "S9":
        top = distinct_games(safe, 3).to_dict("records")
        return [{"legs": top, "stake": 50}] if len(top) == 3 else []
    raise ValueError(s)


STRATEGIES = {"S1": "Safe flat", "S2": "Balanced flat", "S3": "Bold flat", "S4": "Pick of the day",
              "S5": "Fixed split 25/15/10", "S6": "Value flat (3%+)", "S7": "Value sized (quarter Kelly)",
              "S8": "Safe doubles", "S9": "Safe trebles"}


def settle(bets: list[dict]) -> pd.DataFrame:
    out = []
    for b in bets:
        price = float(np.prod([l["price"] for l in b["legs"]]))
        won = all(l["won"] for l in b["legs"])
        out.append({"game_date": b["legs"][0]["game_date"], "stake": b["stake"], "price": price,
                    "p": float(np.prod([l["p"] for l in b["legs"]])), "won": int(won),
                    "profit": b["stake"] * (price - 1) if won else -b["stake"]})
    return pd.DataFrame(out, columns=["game_date", "stake", "price", "p", "won", "profit"])


def summary(bets: pd.DataFrame, days: list[str], seed: int = 18) -> dict:
    if not len(bets):
        return {"bets": 0}
    per_day = bets.groupby("game_date").agg(staked=("stake", "sum"), profit=("profit", "sum"))
    per_day = per_day.reindex(days, fill_value=0.0)
    rng = np.random.default_rng(seed)
    st, pf = per_day["staked"].to_numpy(), per_day["profit"].to_numpy()
    idx = rng.integers(0, len(days), size=(10_000, len(days)))
    roi_bs = pf[idx].sum(1) / np.maximum(st[idx].sum(1), 1e-9)
    bank = BANKROLL + per_day["profit"].cumsum()
    peak = np.maximum.accumulate(np.concatenate([[BANKROLL], bank.to_numpy()]))[1:]
    win30 = [pf[i:i + 30].sum() > 0 for i in range(0, max(0, len(days) - 29))]
    return {"bets": int(len(bets)), "game_days": len(days), "days_with_bets": int((st > 0).sum()),
            "staked": round(float(st.sum()), 2), "profit": round(float(pf.sum()), 2),
            "roi": round(float(pf.sum() / st.sum()), 4),
            "roi_ci95": [round(float(np.percentile(roi_bs, 2.5)), 4), round(float(np.percentile(roi_bs, 97.5)), 4)],
            "hit_rate": round(float(bets["won"].mean()), 4), "stated_chance": round(float(bets["p"].mean()), 4),
            "mean_price": round(float(bets["price"].mean()), 3), "worst_day": round(float(pf.min()), 2),
            "max_drawdown": round(float((peak - bank.to_numpy()).max()), 2),
            "windows_30_game_days_up": (f"{sum(win30)} of {len(win30)}" if win30 else "fewer than 30 game days")}


def run() -> dict:
    U, stats = universe()
    all_days = sorted(pd.read_csv(BT / "lines.csv.gz").query("when == 'pick'")["game_date"].unique())
    periods = {"train": [d for d in all_days if d <= TRAIN_END],
               "test": [d for d in all_days if TEST_START <= d <= TEST_END]}
    res = {"rules": "docs/FR18_EVAL.md (frozen 19 Dec 2026, commit 1ae319d)", "data": stats,
           "picks_by_mode": {m: {"n": int(len(g)), "stated": round(float(g["p"].mean()), 4),
                                 "actual": round(float(g["won"].mean()), 4),
                                 "mean_price": round(float(g["price"].mean()), 3),
                                 "fair_odds": round(float((1 / g["p"]).mean()), 3),
                                 "mean_value": round(float(g["value"].mean()), 4)}
                             for m, g in U.groupby("mode")},
           "strategies": {}}
    for name, days in periods.items():
        D = U[U["game_date"].isin(days)]
        for s, label in STRATEGIES.items():
            bets = [b for d, day in D.groupby("game_date") for b in bets_for_day(day, s)]
            res["strategies"].setdefault(s, {"name": label})[name] = summary(settle(bets), days)
    train = {s: v["train"].get("roi", -9) for s, v in res["strategies"].items()}
    chosen = max(train, key=train.get)
    t = res["strategies"][chosen]["test"]
    res["chosen"] = {"strategy": chosen, "name": STRATEGIES[chosen], "train_roi": train[chosen], "test": t,
                     "makes_a_profit": bool(t.get("bets") and t["roi_ci95"][0] > 0)}
    out = ROOT / "docs" / "evidence" / "fr18_results.json"
    out.write_text(json.dumps(res, indent=1), encoding="utf-8")
    print(json.dumps(res["chosen"], indent=1))
    return res


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["fetch", "run"])
    ap.add_argument("--limit", type=int)
    a = ap.parse_args()
    fetch(a.limit) if a.cmd == "fetch" else run()
