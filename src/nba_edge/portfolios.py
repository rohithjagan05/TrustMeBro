"""Comparison portfolios (Phase 2: FR-13, using FR-03/FR-06 and the 17 Dec 2026 spec rules).

Candidates come only from live pick-time snapshots. For each player:
  - each book's main line is the line whose two prices are closest to each other;
  - the consensus line is the main line most books share;
  - the fair probability is the median of those books' de-margined prices (needs MIN_BOOKS books);
  - each side's price is the best price among those books.
"""
from __future__ import annotations

import hashlib
import json
import random
from collections import Counter
from statistics import median

from .config import ROOT, load_config
from .ledger import balance, lock_pick, open_bankroll
from .market import devig, expected_value

CFG = load_config()
RULES = CFG["portfolio"]


def latest_pick_rows(con, game_id: str) -> list:
    """Each book's most recent live pick-time snapshot for the game."""
    return con.execute("""SELECT s.* FROM odds_snapshots s
                          JOIN (SELECT bookmaker, MAX(fetched_utc) f FROM odds_snapshots
                                WHERE game_id = ? AND snapshot_type = 'pick' GROUP BY bookmaker) l
                            ON l.bookmaker = s.bookmaker AND l.f = s.fetched_utc
                          WHERE s.game_id = ? AND s.snapshot_type = 'pick'""", (game_id, game_id)).fetchall()


def candidates(rows) -> tuple[list[dict], list[dict]]:
    """Return (eligible candidates, rejected players with reasons)."""
    by_player: dict[int, list] = {}
    rejected = []
    for r in rows:
        if r["player_id"] is None:
            rejected.append({"player": r["player_name_raw"], "reason": "name not matched to a player"})
            continue
        by_player.setdefault(r["player_id"], []).append(r)
    out = []
    for pid, rs in by_player.items():
        main = {}
        for r in rs:                                    # main line per book: closest to even
            cur = main.get(r["bookmaker"])
            if cur is None or abs(r["over_price"] - r["under_price"]) < abs(cur["over_price"] - cur["under_price"]):
                main[r["bookmaker"]] = r
        counts = Counter(r["line"] for r in main.values())
        top = max(counts.values())
        lines = sorted(l for l, c in counts.items() if c == top)
        line = lines[len(lines) // 2]
        books = [r for r in main.values() if r["line"] == line]
        name = rs[0]["player_name_raw"]
        if len(books) < RULES["min_books_for_consensus"]:
            rejected.append({"player": name, "line": line,
                             "reason": f"only {len(books)} book(s) at the consensus line "
                                       f"(need {RULES['min_books_for_consensus']})"})
            continue
        fair_over = median(devig(b["over_price"], b["under_price"])[0] for b in books)
        for side, p in (("Over", fair_over), ("Under", 1 - fair_over)):
            col = "over_price" if side == "Over" else "under_price"
            best = max(books, key=lambda b: b[col])
            out.append({"player_id": pid, "player_name": name, "side": side, "line": line,
                        "bookmaker": best["bookmaker"], "price": best[col], "prob": p,
                        "ev": expected_value(p, 0.0, best[col]), "snapshot_id": best["id"],
                        "books": len(books)})
    return out, rejected


def kelly_stake(p: float, price: float, bankroll: float) -> float:
    b = price - 1
    f = (p * b - (1 - p)) / b
    return max(0.0, f * RULES["kelly_fraction"] * bankroll)


def _spent(con, portfolio: str, game_date: str, game_id: str | None = None) -> float:
    q = "SELECT COALESCE(SUM(stake), 0) FROM picks WHERE portfolio = ? AND game_date_us = ?"
    args = [portfolio, game_date]
    if game_id:
        q += " AND game_id = ?"
        args.append(game_id)
    return con.execute(q, args).fetchone()[0]


def _players_today(con, portfolio: str, game_date: str) -> set:
    return {r[0] for r in con.execute("SELECT player_id FROM picks WHERE portfolio = ? AND game_date_us = ?",
                                      (portfolio, game_date))}


def decide_market_only(con, game, cands, now_utc) -> list[dict]:
    """Same rules as the model: minimum EV, quarter-Kelly, per-bet/game/day caps, one bet per player."""
    pf = "market_only"
    # Bankroll at the start of the game day: current balance plus stakes already placed today.
    bank = balance(con, pf) + _spent(con, pf, game["game_date_us"])
    decisions = []
    for c in sorted(cands, key=lambda c: -c["ev"]):
        reason = None
        if c["ev"] < RULES["min_ev"]:
            reason = f"EV {c['ev']:+.1%} below {RULES['min_ev']:.0%}"
        elif c["player_id"] in _players_today(con, pf, game["game_date_us"]):
            reason = "already a bet on this player today"
        else:
            stake = min(kelly_stake(c["prob"], c["price"], bank), RULES["max_bet"] * bank,
                        RULES["max_game"] * bank - _spent(con, pf, game["game_date_us"], game["game_id"]),
                        RULES["max_day"] * bank - _spent(con, pf, game["game_date_us"]),
                        balance(con, pf))
            stake = round(stake, 2)
            if stake < 0.01:
                reason = "no stake left under the game or day limit"
            else:
                pick = {**c, "portfolio": pf, "game_id": game["game_id"], "game_date_us": game["game_date_us"],
                        "tip_utc": game["tip_utc"], "stake": stake, "model_version": "none (market only)",
                        "reason": f"EV {c['ev']:+.1%} >= {RULES['min_ev']:.0%}; quarter-Kelly within limits; "
                                  "cautious-probability check pending (SPEC_ISSUES I5)"}
                lock_pick(con, pick, now_utc)
                decisions.append({**c, "selected": True, "stake": stake})
                continue
        decisions.append({**c, "selected": False, "reason": reason})
    return decisions


def random_slots(game_date: str, game_ids: list[str]) -> Counter:
    """Which games get the day's random bets. Seeded by the date, so it is reproducible."""
    rng = random.Random(int(hashlib.sha256(f"random-slots-{game_date}".encode()).hexdigest(), 16))
    return Counter(rng.choices(sorted(game_ids), k=RULES["random_bets_per_day"])) if game_ids else Counter()


def decide_random(con, game, cands, day_game_ids, now_utc) -> list[dict]:
    pf = "random"
    n = random_slots(game["game_date_us"], day_game_ids)[game["game_id"]]
    if n == 0:
        return []
    rng = random.Random(int(hashlib.sha256(f"random-picks-{game['game_id']}".encode()).hexdigest(), 16))
    taken = _players_today(con, pf, game["game_date_us"])
    players = sorted({c["player_id"] for c in cands} - taken)
    chosen = rng.sample(players, min(n, len(players)))
    out = []
    for pid in chosen:
        side = rng.choice(["Over", "Under"])
        c = next(c for c in cands if c["player_id"] == pid and c["side"] == side)
        stake = min(RULES["random_stake"], balance(con, pf))
        if stake < 0.01:
            break
        pick = {**c, "portfolio": pf, "game_id": game["game_id"], "game_date_us": game["game_date_us"],
                "tip_utc": game["tip_utc"], "stake": stake, "model_version": "none (random)",
                "reason": "random comparison pick (seeded by game)"}
        lock_pick(con, pick, now_utc)
        out.append({**c, "selected": True, "stake": stake})
    if len(chosen) < n:
        out.append({"selected": False, "reason": f"only {len(chosen)} of {n} random slots filled (too few players)"})
    return out


def decide_game(con, game, now_utc: str) -> dict:
    """Run both comparison portfolios for one game and save the decisions for the daily report."""
    for pf in ("market_only", "random"):
        open_bankroll(con, pf, now_utc)
    cands, rejected = candidates(latest_pick_rows(con, game["game_id"]))
    day_ids = [r[0] for r in con.execute("SELECT game_id FROM games WHERE game_date_us = ?",
                                         (game["game_date_us"],))]
    result = {"game_id": game["game_id"], "decided_utc": now_utc, "candidates": len(cands),
              "rejected_players": rejected,
              "market_only": decide_market_only(con, game, cands, now_utc),
              "random": decide_random(con, game, cands, day_ids, now_utc)}
    con.commit()
    path = ROOT / CFG["paths"]["data_dir"] / "decisions" / game["game_date_us"] / f"{game['game_id']}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(result, indent=1, default=str), encoding="utf-8")
    return result
