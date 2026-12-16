"""Daily report and scoreboard (Phase 2: FR-12, FR-13). Times shown in IST; grouped by US game date.

Until Phase 4, the chance of a losing day assumes independent bets (correlation comes with FR-09).
"""
from __future__ import annotations

import json
import math
import random
from collections import Counter
from datetime import datetime
from statistics import mean, median
from zoneinfo import ZoneInfo

from .config import ROOT, load_config
from .ledger import PORTFOLIOS, STARTING_BANKROLL, balance, verify
from .market import devig
from .portfolios import candidates, latest_pick_rows

CFG = load_config()
IST = ZoneInfo(CFG["time"]["display_tz"])
SIMS = 10_000


def ist(utc: str | None) -> str:
    if not utc:
        return "-"
    return datetime.fromisoformat(utc.replace("Z", "+00:00")).astimezone(IST).strftime("%d %b %H:%M")


def reason_group(reason: str) -> str:
    """Group reasons for the report: drop the per-bet numbers."""
    if " below " in reason:
        return "EV below " + reason.split(" below ")[1]
    if "book(s) at the consensus line" in reason:
        return "too few books at the consensus line"
    return reason


def settled(con, pick_id):
    return con.execute("SELECT kind, amount FROM ledger WHERE pick_id = ? AND kind != 'stake'", (pick_id,)).fetchone()


def clv(con, p) -> tuple[float | None, float | None, str]:
    """(same-book CLV, median-of-books CLV, note). CLV = taken price x fair closing probability - 1, same line."""
    rows = con.execute("""SELECT bookmaker, line, over_price, under_price FROM odds_snapshots
                          WHERE game_id = ? AND player_id = ? AND snapshot_type = 'closing'""",
                       (p["game_id"], p["player_id"])).fetchall()
    same_line = [r for r in rows if r["line"] == p["line"]]
    if not same_line:
        lines = sorted({r["line"] for r in rows})
        return None, None, f"line moved (closing lines {lines})" if rows else "no closing line"
    idx = 0 if p["side"] == "Over" else 1
    fair = {r["bookmaker"]: devig(r["over_price"], r["under_price"])[idx] for r in same_line}
    same = p["price"] * fair[p["bookmaker"]] - 1 if p["bookmaker"] in fair else None
    return same, p["price"] * median(fair.values()) - 1, f"{len(fair)} closing book(s)"


def day_risk(bets: list[dict], seed: int) -> tuple[float, float, float]:
    """Expected return, chance of a losing day, worst case, for one day's bets (independent outcomes)."""
    if not bets:
        return 0.0, 0.0, 0.0
    exp = sum(b["stake"] * b["ev"] for b in bets)
    rng = random.Random(seed)
    losing = 0
    for _ in range(SIMS):
        pnl = sum(b["stake"] * (b["price"] - 1) if rng.random() < b["prob"] else -b["stake"] for b in bets)
        losing += pnl < 0
    return exp, losing / SIMS, -sum(b["stake"] for b in bets)


def calibration(con) -> dict:
    """Market consensus fair probability at pick time vs what happened, over all settled candidates."""
    pairs = []
    games = con.execute("""SELECT DISTINCT s.game_id FROM odds_snapshots s
                           WHERE s.snapshot_type = 'pick'
                           AND EXISTS (SELECT 1 FROM player_games p WHERE p.game_id = s.game_id)""").fetchall()
    for (gid,) in games:
        cands, _ = candidates(latest_pick_rows(con, gid))
        for c in cands:
            if c["side"] != "Over":
                continue
            r = con.execute("SELECT points, played FROM player_games WHERE game_id = ? AND player_id = ?",
                            (gid, c["player_id"])).fetchone()
            if not r or not r["played"] or r["points"] == c["line"]:
                continue                                    # void or push
            pairs.append((c["prob"], 1 if r["points"] > c["line"] else 0))
    if not pairs:
        return {"n": 0}
    brier = mean((p - y) ** 2 for p, y in pairs)
    logloss = -mean(math.log(p) if y else math.log(1 - p) for p, y in pairs)
    bins = {}
    for p, y in pairs:
        k = min(int(p * 10), 9)
        bins.setdefault(k, []).append((p, y))
    table = [(f"{k / 10:.1f}-{(k + 1) / 10:.1f}", len(v), mean(p for p, _ in v), mean(y for _, y in v))
             for k, v in sorted(bins.items())]
    return {"n": len(pairs), "brier": brier, "logloss": logloss, "bins": table}


def build(con, game_date: str) -> str:
    out = [f"# NBA Edge daily report: US game date {game_date}",
           "",
           f"Generated {ist(datetime.utcnow().strftime('%Y-%m-%dT%H:%M:%SZ'))} IST. Virtual money only. "
           "Main ledger: comparison portfolios (model portfolio arrives in Phase 4). Model-only ledger (FR-15) "
           f"is separate, below. Model's board for every line: data/boards/{game_date}.md.",
           ""]
    problems = verify(con)
    out += [f"Ledger hash chain: {'intact' if not problems else 'BROKEN: ' + '; '.join(problems[:3])}", ""]
    dec_dir = ROOT / CFG["paths"]["data_dir"] / "decisions" / game_date
    decisions = [json.loads(f.read_text(encoding="utf-8")) for f in sorted(dec_dir.glob("*.json"))] \
        if dec_dir.exists() else []
    games = con.execute("SELECT * FROM games WHERE game_date_us = ? ORDER BY tip_utc", (game_date,)).fetchall()
    out += [f"Games: {len(games)}; decided at pick time: {len(decisions)}.", ""]

    for pf in PORTFOLIOS:
        picks = con.execute("SELECT * FROM picks WHERE portfolio = ? AND game_date_us = ? ORDER BY locked_utc",
                            (pf, game_date)).fetchall()
        out += [f"## Portfolio: {pf}", "", "### Selected bets", ""]
        if picks:
            out += ["| Locked (IST) | Player | Bet | Book | Odds | Prob | EV | Stake | Result | P/L | CLV same book | CLV median | Note |",
                    "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |"]
            for p in picks:
                s = settled(con, p["pick_id"])
                res, pl = (s["kind"], s["amount"] - p["stake"]) if s else ("open", None)
                c_same, c_med, note = clv(con, p)
                f = lambda v: "-" if v is None else f"{v:+.1%}"
                out.append(f"| {ist(p['locked_utc'])} | {p['player_name']} | {p['side']} {p['line']} | {p['bookmaker']} "
                           f"| {p['price']} | {p['prob']:.3f} | {p['ev']:+.1%} | ₹{p['stake']:.2f} | {res} "
                           f"| {'-' if pl is None else f'₹{pl:+.2f}'} | {f(c_same)} | {f(c_med)} | {note} |")
        else:
            out.append("No bets.")
        out += ["", "### Rejected candidates", ""]
        reasons = Counter()
        near = []
        for d in decisions:
            for r in d.get(pf, []):
                if not r.get("selected"):
                    reasons[reason_group(r.get("reason", "?"))] += 1
                    if "ev" in r:
                        near.append(r)
            if pf == "market_only":
                for r in d.get("rejected_players", []):
                    reasons[reason_group(r["reason"])] += 1
        out += [f"- {n} x {why}" for why, n in reasons.most_common()] or ["None."]
        if near:
            out += ["", "Closest misses:", ""]
            for r in sorted(near, key=lambda r: -r["ev"])[:5]:
                out.append(f"- {r['player_name']} {r['side']} {r['line']} @ {r['price']} ({r['bookmaker']}): "
                           f"EV {r['ev']:+.1%}, {r['books']} books")
        bets = [dict(p) for p in picks]
        exp, p_lose, worst = day_risk(bets, seed=int(game_date.replace("-", "")))
        out += ["", "### Day summary", "",
                f"- Staked: ₹{sum(b['stake'] for b in bets):.2f}; unspent bankroll: "
                f"{'not started' if not con.execute('SELECT 1 FROM ledger WHERE portfolio = ?', (pf,)).fetchone() else f'₹{balance(con, pf):.2f}'}",
                f"- Expected return: ₹{exp:+.2f}",
                f"- Chance of a losing day: {p_lose:.0%} ({SIMS:,} simulations, independent bets until Phase 4)",
                f"- Worst case: ₹{worst:.2f}", ""]
        allp = con.execute("SELECT * FROM picks WHERE portfolio = ?", (pf,)).fetchall()
        done = [(p, settled(con, p["pick_id"])) for p in allp]
        done = [(p, s) for p, s in done if s]
        clvs = [c for c in (clv(con, p)[1] for p, s in done if s["kind"] in ("win", "loss")) if c is not None]
        bal = balance(con, pf)
        deposits = con.execute("SELECT COALESCE(SUM(amount), 0) FROM ledger WHERE portfolio = ? AND kind = 'deposit'",
                               (pf,)).fetchone()[0]
        open_stakes = sum(p["stake"] for p in allp if not settled(con, p["pick_id"]))
        out += ["### Running scoreboard", ""]
        if not deposits:
            out += [f"- Not started yet (opens with ₹{STARTING_BANKROLL:.0f} at its first decision)", ""]
            continue
        out += [f"- Balance ₹{bal:.2f} (deposited ₹{deposits:.0f}, ₹{open_stakes:.2f} in open bets); "
                f"P/L ₹{bal + open_stakes - deposits:+.2f} on settled bets",
                f"- Bets: {len(allp)} placed, {len(done)} settled "
                f"({', '.join(f'{k} {v}' for k, v in Counter(s['kind'] for _, s in done).items()) or 'none'})",
                f"- Mean CLV (median of closing books, same line): "
                f"{'-' if not clvs else f'{mean(clvs):+.1%} over {len(clvs)} bets'}", ""]

    out += model_only_section(con, game_date)

    cal = calibration(con)
    out += ["## Calibration: market fair probability at pick time (all games logged so far)", ""]
    if cal["n"]:
        out += [f"{cal['n']} settled Over candidates. Brier {cal['brier']:.4f}, log loss {cal['logloss']:.4f}.", "",
                "| Fair prob | n | Mean prob | Over rate |", "| --- | --- | --- | --- |"]
        out += [f"| {b} | {n} | {mp:.3f} | {yr:.3f} |" for b, n, mp, yr in cal["bins"]]
    else:
        out.append("No settled candidates yet.")
    gaps = []
    gids = {g["game_id"] for g in games}
    log = ROOT / CFG["paths"]["run_log"]
    if log.exists():
        for line in log.read_text(encoding="utf-8").splitlines():
            r = json.loads(line)
            if r.get("level") in ("gap", "error") and r.get("game_id") in gids:
                gaps.append(f"- {ist(r['utc'])} {r['job']}: {r['msg']} ({r['game_id']})")
    out += ["", "## Data gaps for these games", ""] + (gaps or ["None."])
    return "\n".join(out) + "\n"


def model_only_section(con, game_date: str) -> list[str]:
    """FR-15: separate ledger, never mixed with the main one."""
    out = ["## Model-only ledger (FR-15, separate ₹500)", "",
           "The day's 5 biggest model-to-market gaps, flat ₹10, at most 2 per game (from US 17 Dec). Picks are taken "
           "game by game as pick-time odds arrive, so earlier games have priority. Model probabilities at the "
           "extremes are overconfident (Phase 3 calibration); EV shown is the model's own claim.", ""]
    picks = con.execute("SELECT * FROM model_only_picks WHERE game_date_us = ? ORDER BY locked_utc, pick_id",
                        (game_date,)).fetchall()
    sett = lambda pid: con.execute("SELECT kind, amount FROM model_only_ledger WHERE pick_id = ? AND kind != 'stake'",
                                   (pid,)).fetchone()
    if picks:
        out += ["| Locked (IST) | Player | Bet | Book | Odds | Model prob | Gap and reason | Stake | Result | P/L | CLV median |",
                "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |"]
        for p in picks:
            s = sett(p["pick_id"])
            res, pl = (s["kind"], s["amount"] - p["stake"]) if s else ("open", None)
            c_med = clv(con, p)[1]
            out.append(f"| {ist(p['locked_utc'])} | {p['player_name']} | {p['side']} {p['line']} | {p['bookmaker']} "
                       f"| {p['price']} | {p['prob']:.3f} | {p['reason'].removeprefix('FR-15: ')} | ₹{p['stake']:.2f} "
                       f"| {res} | {'-' if pl is None else f'₹{pl:+.2f}'} | {'-' if c_med is None else f'{c_med:+.1%}'} |")
    else:
        out.append("No model-only bets on this date.")
    dep = con.execute("SELECT COALESCE(SUM(amount), 0) FROM model_only_ledger WHERE kind = 'deposit'").fetchone()[0]
    if not dep:
        return out + ["", "- Not started yet.", ""]
    allp = con.execute("SELECT * FROM model_only_picks").fetchall()
    done = [(p, sett(p["pick_id"])) for p in allp]
    done = [(p, s) for p, s in done if s]
    bal = balance(con, "model_only", "model_only")
    open_stakes = sum(p["stake"] for p in allp if not sett(p["pick_id"]))
    clvs = [c for c in (clv(con, p)[1] for p, s in done if s["kind"] in ("win", "loss")) if c is not None]
    return out + ["", f"- Balance ₹{bal:.2f} (deposited ₹{dep:.0f}, ₹{open_stakes:.2f} in open bets); "
                      f"P/L ₹{bal + open_stakes - dep:+.2f} on settled bets",
                  f"- Bets: {len(allp)} placed, {len(done)} settled "
                  f"({', '.join(f'{k} {v}' for k, v in Counter(s['kind'] for _, s in done).items()) or 'none'})",
                  f"- Mean CLV (median of closing books, same line): "
                  f"{'-' if not clvs else f'{mean(clvs):+.1%} over {len(clvs)} bets'}", ""]


def write(con, game_date: str):
    path = ROOT / CFG["paths"]["data_dir"] / "reports" / f"{game_date}.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(build(con, game_date), encoding="utf-8")
    return path
