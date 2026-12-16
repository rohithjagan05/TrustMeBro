"""FR-15 model-only ledger: each day, the 5 biggest model-to-market gaps, flat 10 rupees, own 500 bankroll.

Game by game (spec, 17 Dec 2026): when a game's board has been written from fresh pick-time odds, its
biggest gaps are taken, at most PER_GAME per game (spec change 17 Dec 2026), until the day's 5 bets
are used, so earlier games have priority.
- Gap = model's calibrated chance of a side minus the market's median fair chance, at the consensus
  line; the side bet is the one the model favours. One bet per player.
- Prices and eligibility follow the comparison portfolios: consensus line shared by at least
  `min_books_for_consensus` books, best price among them, live pick-time snapshot only.
- Own tables (model_only_picks, model_only_ledger), never mixed with the main ledger.
A decision file per game (data/decisions_model_only/<US date>/<game_id>.json) records what was
considered, so a game is decided once.
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

from .board import BOARDS, MAX_AGE, iso, latest_pick_rows
from .config import ROOT, load_config
from .ledger import balance, lock_pick, open_bankroll
from .market import expected_value
from .portfolios import candidates

CFG = load_config()
BOOK = "model_only"
PORTFOLIO = "model_only"
PER_DAY = 5
PER_GAME = 2
STAKE = 10.0
DEC = ROOT / CFG["paths"]["data_dir"] / "decisions_model_only"


def ranked_gaps(board: dict, cands: list[dict]) -> list[dict]:
    """Model-favoured side per player, ranked by the size of the gap to the market (largest first)."""
    pred = {(r["player_id"], r["line"]): r for r in board["rows"] if r.get("prediction")}
    out = []
    for c in cands:
        r = pred.get((c["player_id"], c["line"]))
        if r is None:
            continue
        p_model = r["p_over"] if c["side"] == "Over" else r["p_under"]
        gap = p_model - c["prob"]
        if gap > 0:
            out.append({**c, "p_model": p_model, "p_market": c["prob"], "gap": gap})
    out.sort(key=lambda x: -x["gap"])
    seen, best = set(), []
    for x in out:
        if x["player_id"] not in seen:
            seen.add(x["player_id"])
            best.append(x)
    return best


def used_today(con, date_us: str) -> int:
    return con.execute("SELECT COUNT(*) FROM model_only_picks WHERE game_date_us = ?", (date_us,)).fetchone()[0]


def decide_game(con, game, board: dict, now: datetime) -> dict:
    now_utc = iso(now)
    open_bankroll(con, PORTFOLIO, now_utc, book=BOOK)
    cands, rejected = candidates(latest_pick_rows(con, game["game_id"]))
    ranked = ranked_gaps(board, cands)
    slots = min(PER_GAME, max(0, PER_DAY - used_today(con, game["game_date_us"])))
    taken = []
    for x in ranked[:slots]:
        if balance(con, PORTFOLIO, BOOK) < STAKE:
            break
        pick = {"portfolio": PORTFOLIO, "game_id": game["game_id"], "game_date_us": game["game_date_us"],
                "player_id": x["player_id"], "player_name": x["player_name"], "side": x["side"], "line": x["line"],
                "bookmaker": x["bookmaker"], "price": x["price"], "stake": STAKE, "prob": x["p_model"],
                "ev": expected_value(x["p_model"], 0.0, x["price"]), "snapshot_id": x["snapshot_id"],
                "tip_utc": game["tip_utc"], "reason": f"FR-15: model {x['p_model']:.1%} vs market "
                                                       f"{x['p_market']:.1%} (gap {x['gap']:+.1%}), flat stake",
                "model_version": board["model_version"]}
        pid = lock_pick(con, pick, now_utc, book=BOOK)
        taken.append({**pick, "pick_id": pid, "gap": x["gap"]})
    con.commit()
    rec = {"game_id": game["game_id"], "game_date_us": game["game_date_us"], "tip_utc": game["tip_utc"],
           "decided_utc": now_utc, "slots_before": slots, "candidates_ranked": ranked, "rejected": rejected,
           "taken": taken, "note": "FR-15 model-only ledger; earlier games have priority for the day's 5 bets."}
    path = DEC / game["game_date_us"] / f"{game['game_id']}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(rec, indent=1, default=str), encoding="utf-8")
    return rec


def job_model_only(con, now: datetime | None = None) -> list[dict]:
    from .logger import log

    now = now or datetime.now(timezone.utc)
    games = con.execute("""SELECT * FROM games g WHERE tip_utc > ? AND EXISTS
                           (SELECT 1 FROM odds_snapshots s WHERE s.game_id = g.game_id AND s.snapshot_type = 'pick'
                            AND s.fetched_utc >= ?) ORDER BY tip_utc, game_id""",
                        (iso(now), iso(now - timedelta(minutes=MAX_AGE)))).fetchall()
    out = []
    for g in games:
        bpath = BOARDS / g["game_date_us"] / f"{g['game_id']}.json"
        if not bpath.exists() or (DEC / g["game_date_us"] / f"{g['game_id']}.json").exists():
            continue
        rec = decide_game(con, g, json.loads(bpath.read_text(encoding="utf-8")), now)
        out.append(rec)
        log("model-only", "info", f"{len(rec['candidates_ranked'])} model-favoured sides; took {len(rec['taken'])} "
                                  f"of {rec['slots_before']} slots left today", g["game_id"])
    return out
