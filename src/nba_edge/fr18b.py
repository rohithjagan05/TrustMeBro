"""FR-18b: search for an edge in bet timing and price reference (protocol: docs/FR18B_SEARCH.md, written before
the search). Loads only training-month games (US dates up to 15 Nov 2026).

Usage: python -m nba_edge.fr18b search    writes docs/evidence/fr18b_search.json
"""
from __future__ import annotations

import gzip
import json
from datetime import timedelta

import numpy as np
import pandas as pd

from .config import ROOT
from .fr18 import BT, CFG_DATA, LADDER, TRAIN_END, ladder_market
from .logger import closing_lines, parse_utc
from .market import devig
from .market_eval import consensus
from .names import name_key

OFFSETS_MIN = (1440, 540, 180, 60)
REFERENCES = ("consensus", "pinnacle")
THRESHOLDS = (0.0, 0.03, 0.05, 0.08)
BOOKS = ("draftkings", "fanduel")
MIN_MARK = 10


def ladder_at(body: dict, lm: dict, names: dict[str, str], cut) -> dict[str, dict[int, dict[str, float]]]:
    """name_key -> {mark: {book: last active price created before cut}}."""
    out: dict[str, dict[int, dict[str, float]]] = {}
    for book, b in body["data"].get("bookmakers", {}).items():
        if book not in BOOKS:
            continue
        for oid, o in b.get("markets", {}).get(lm["market_id"], {}).get("outcomes", {}).items():
            mark = lm["marks"].get(oid)
            if mark is None or mark < MIN_MARK:
                continue
            for pid, prices in o.get("players", {}).items():
                pre = [x for x in prices if parse_utc(x["createdAt"]) < cut]
                if not pre:
                    continue
                last = max(pre, key=lambda x: x["createdAt"])
                key = name_key(names.get(pid, ""))
                if key and last.get("active") and last.get("price"):
                    out.setdefault(key, {}).setdefault(mark, {})[book] = float(last["price"])
    return out


def pinnacle_line(rows: list[dict]) -> dict | None:
    pin = [r for r in rows if r["bookmaker"] == "pinnacle"]
    if not pin:
        return None
    r = min(pin, key=lambda r: abs(r["over"] - r["under"]))
    return {"line": r["line"], "p_mkt": devig(r["over"], r["under"])[0]}


def build() -> pd.DataFrame:
    from . import evaluate as E
    from .board import load_model
    from .picks import milestones

    lm = ladder_market(json.loads((CFG_DATA / "oddspapi_markets.json").read_text(encoding="utf-8")))
    players = json.loads((CFG_DATA / "oddspapi_players.json").read_text(encoding="utf-8"))
    names = {str(p["playerId"]): p["playerName"] for t in players["participants"].values() for p in t["players"]}
    main_mk = {str(m["marketId"]): m for m in json.loads((CFG_DATA / "oddspapi_markets.json").read_text(encoding="utf-8"))
               if m.get("marketType") == "playertotals-points" and m.get("period") == "result"}
    lines = pd.read_csv(BT / "lines.csv.gz", dtype={"game_id": str})
    lines = lines[(lines["when"] == "pick") & (lines["game_date"] <= TRAIN_END)].copy()   # training months only
    lines["game_id"] = lines["game_id"].str.zfill(10)
    X = E.load()
    X["player_id"] = X["player_id"].astype(int)
    rows = []
    for season, L in lines.groupby("season"):
        J = L.merge(X[X["season"] == season], on=["game_id", "player_id"], suffixes=("", "_x"))
        pmf = load_model(season).pmf(J)
        pmf_of = {(J["game_id"].iat[i], name_key(J["player_name"].iat[i])): (pmf[i], J.iloc[i]) for i in range(len(J))}
        for gid in J["game_id"].unique():
            hist = json.load(gzip.open(BT / "hist" / f"{gid}.json.gz", "rt", encoding="utf-8"))
            lad = json.load(gzip.open(LADDER / f"{gid}.json.gz", "rt", encoding="utf-8"))
            fx = hist["fixture"]
            tip = parse_utc(fx.get("trueStartTime") or fx["startTime"])
            close = ladder_at(lad, lm, names, tip)
            pnames = {str(k): v for k, v in names.items()}
            for off in OFFSETS_MIN:
                t = tip - timedelta(minutes=off)
                lad_t = ladder_at(lad, lm, names, t)
                per: dict[str, list] = {}
                for r in closing_lines(hist["data"], main_mk, t):
                    per.setdefault(name_key(pnames.get(r["player_id"], "")), []).append(r)
                for key, mrows in per.items():
                    if (gid, key) not in pmf_of or key not in lad_t:
                        continue
                    p_dist, rec = pmf_of[(gid, key)]
                    refs = {"consensus": consensus(mrows), "pinnacle": pinnacle_line(mrows)}
                    for ref, c in refs.items():
                        if not c:
                            continue
                        m = milestones(p_dist, c["line"], c["p_mkt"])
                        for mark, books in lad_t[key].items():
                            if mark not in m:
                                continue
                            book = max(books, key=books.get)
                            price = books[book]
                            cp = close.get(key, {}).get(mark, {}).get(book)
                            rows.append({"game_date": rec["game_date"], "game_id": gid, "player": rec["player_name"],
                                         "offset": off, "ref": ref, "mark": mark, "p": float(m[mark]),
                                         "price": price, "book": book, "close_price": cp,
                                         "value": float(m[mark]) * price - 1, "won": int(rec["points"] >= mark)})
    return pd.DataFrame(rows)


def boot(per_day: pd.DataFrame, num: str, den: str, seed: int = 18) -> list[float]:
    rng = np.random.default_rng(seed)
    n, d = per_day[num].to_numpy(), per_day[den].to_numpy()
    idx = rng.integers(0, len(per_day), size=(5000, len(per_day)))
    r = n[idx].sum(1) / np.maximum(d[idx].sum(1), 1e-9)
    return [round(float(np.percentile(r, 2.5)), 4), round(float(np.percentile(r, 97.5)), 4)]


def search() -> dict:
    D = build()
    assert D["game_date"].max() <= TRAIN_END
    D["profit"] = np.where(D["won"] == 1, D["price"] - 1, -1.0)
    D["clv"] = D["price"] / D["close_price"] - 1
    out = {"protocol": "docs/FR18B_SEARCH.md (2ce8d40)", "rows": len(D), "last_date": D["game_date"].max(),
           "rules": []}
    for (off, ref), g in D.groupby(["offset", "ref"]):
        for th in THRESHOLDS:
            b = g[g["value"] >= th]
            # one bet per player and game: the mark with the highest value
            b = b.sort_values("value", ascending=False).drop_duplicates(["game_id", "player"])
            if len(b) < 20:
                out["rules"].append({"offset_min": off, "ref": ref, "threshold": th, "bets": int(len(b))})
                continue
            day = b.assign(stake=1.0, has_close=b["close_price"].notna().astype(float),
                           clv0=b["clv"].fillna(0)).groupby("game_date").agg(
                profit=("profit", "sum"), stake=("stake", "sum"), clv=("clv0", "sum"), n_clv=("has_close", "sum"))
            day = day[day["stake"] > 0]
            out["rules"].append({
                "offset_min": off, "ref": ref, "threshold": th, "bets": int(len(b)), "days": int(len(day)),
                "roi": round(float(b["profit"].mean()), 4), "roi_ci95": boot(day, "profit", "stake"),
                "clv": round(float(b["clv"].mean()), 4), "clv_ci95": boot(day[day["n_clv"] > 0], "clv", "n_clv"),
                "hit": round(float(b["won"].mean()), 4), "stated": round(float(b["p"].mean()), 4),
                "mean_price": round(float(b["price"].mean()), 3)})
    for r in out["rules"]:
        r["candidate"] = bool(r.get("roi_ci95") and r["roi_ci95"][0] > 0 and r["clv_ci95"][0] > 0)
    (ROOT / "docs" / "evidence" / "fr18b_search.json").write_text(json.dumps(out, indent=1), encoding="utf-8")
    return out


if __name__ == "__main__":
    res = search()
    print(f"{res['rows']} rows, training months to {res['last_date']}")
    for r in res["rules"]:
        if "roi" in r:
            print(f"{r['offset_min']:>5}m {r['ref']:<9} v>={r['threshold']:<4} bets {r['bets']:>5}  ROI {r['roi']:+.1%} "
                  f"{r['roi_ci95']}  CLV {r['clv']:+.2%} {r['clv_ci95']}  hit {r['hit']:.0%}/{r['stated']:.0%}"
                  f"{'  CANDIDATE' if r['candidate'] else ''}")
        else:
            print(f"{r['offset_min']:>5}m {r['ref']:<9} v>={r['threshold']:<4} bets {r['bets']:>5}  (too few)")
