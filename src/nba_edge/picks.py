"""FR-16 daily recommended picks: confidence levels and reasons (spec change of 17 Dec 2026).

Probabilities start from the bookmakers' line, the most accurate number found in Phase 3: the model's
points distribution is shifted until its chance of going over the line equals the market's fair chance,
then milestone chances (10+, 15+, ... points) are read from the shifted distribution.

Writes data/picks/<US date>.md (and data/picks/latest.md) from the frozen FR-14 boards, or a game's early
board (the evening before) until its final board exists. Predictions to
follow, not bets: nothing here enters a ledger.

Usage: .venv/Scripts/python -m nba_edge.picks [DATE] | check
"""
from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

from .config import ROOT, load_config

CFG = load_config()
DATA = ROOT / CFG["paths"]["data_dir"]
OUT = DATA / "picks"
THRESHOLDS = list(range(5, 51))  # every whole points mark (boards before 17 Dec 07:00 IST have 5-point steps)
MIN_MILESTONE = 10            # "5+ points" is too trivial to recommend
# Three ways to pick (owner, 17 Dec 2026): each player's pick in a mode is the highest mark he reaches with at
# least the mode's lower chance. Higher chance pays less: fair odds = 1 / chance.
MODES = {"safe": (0.85, 1.0), "balanced": (0.60, 0.85), "bold": (0.40, 0.60)}
MODE_TEXT = {"safe": "Very likely, small payout", "balanced": "Likely, medium payout",
             "bold": "About a coin flip, bigger payout"}
MIN_PICK_CONF = MODES["balanced"][0]   # lowest chance shown as a recommended pick outside bold
PER_GAME = 2
TOP_N = 10
MIN_BOOKS = 2


# ---------------------------------------------------------------- probabilities

def _cdf_at(cdf: np.ndarray, x):
    """Continuous CDF of points at x (linear between whole points)."""
    x = np.clip(np.asarray(x, float), 0, len(cdf) - 1)
    lo = np.floor(x).astype(int)
    hi = np.minimum(lo + 1, len(cdf) - 1)
    w = x - lo
    return cdf[lo] * (1 - w) + cdf[hi] * w


def anchor_shift(cdf: np.ndarray, line: float, p_market_over: float) -> float:
    """Shift s (points) so that P(points > line) under the shifted distribution equals the market's chance."""
    ss = np.linspace(-20, 20, 801)
    over = 1 - _cdf_at(cdf, line - ss)                    # increasing in s
    return float(np.interp(p_market_over, over, ss))


def milestones(pmf: np.ndarray, line: float, p_market_over: float) -> dict[int, float]:
    """P(points >= T) for each threshold, anchored to the market at the line."""
    cdf = np.cumsum(pmf)
    s = anchor_shift(cdf, line, p_market_over)
    return {t: round(float(1 - _cdf_at(cdf, t - 0.5 - s)), 4) for t in THRESHOLDS}


def level(p: float) -> str:
    if p >= 0.90:
        return "very high"
    if p >= 0.80:
        return "high"
    if p >= 0.65:
        return "medium"
    if p >= 0.50:
        return "moderate"
    if p >= 0.40:
        return "toss-up"
    return "long shot"


def fair_odds(p: float) -> float:
    """Decimal odds with no bookmaker margin. A bookmaker would pay less."""
    return round(1 / p, 2)


def select(m: dict[int, float], mode: str) -> int | None:
    """The highest mark (at least MIN_MILESTONE) whose chance is at least the mode's floor and below its ceiling."""
    lo, hi = MODES[mode]
    ok = [t for t, p in m.items() if t >= MIN_MILESTONE and p >= lo]
    if not ok:
        return None
    t = max(ok)
    return t if m[t] < hi else None


def lean_level(p: float) -> str:
    return "slight lean" if p >= 0.53 else "coin flip"


# ---------------------------------------------------------------- reasons

def reasons(r: dict, threshold: float, over: bool = True) -> tuple[list[str], list[str]]:
    """(supporting, caution) facts for 'scores more than threshold' (or under it if over=False)."""
    c = r.get("context") or {}
    sup, cau = [], []
    add = lambda good, text: (sup if good else cau).append(text)
    last = c.get("last10") or []
    if last:
        hits = sum(1 for x in last if x > threshold)
        n = len(last)
        add((hits / n >= 0.5) == over, f"Went over {threshold:g} in {hits} of his last {n} games "
                                       f"(last {n}: {', '.join(str(x) for x in last[::-1][:5])} ...)")
    if c.get("pts_l10") is not None:
        add((c["pts_l10"] > threshold) == over, f"Averaging {c['pts_l10']:.1f} points over his last 10, "
                                                 f"{c['pts_season']:.1f} this season" if c.get("pts_season") else
            f"Averaging {c['pts_l10']:.1f} points over his last 10")
    if c.get("min_l5") is not None and c.get("min_season"):
        d = c["min_l5"] - c["min_season"]
        if abs(d) >= 3:
            add((d > 0) == over, f"Minutes {'up' if d > 0 else 'down'}: {c['min_l5']:.0f} a game over his last 5 "
                                 f"vs {c['min_season']:.0f} this season")
    if c.get("opp_drtg") and c.get("league_drtg"):
        d = c["opp_drtg"] - c["league_drtg"]
        if abs(d) >= 2.5:
            add((d > 0) == over, f"Opponent defence {'weak' if d > 0 else 'strong'} lately: allowing "
                                 f"{c['opp_drtg']:.0f} per 100 possessions (league {c['league_drtg']:.0f})")
    if c.get("game_pace") and c.get("league_pace"):
        d = c["game_pace"] - c["league_pace"]
        if abs(d) >= 2:
            add((d > 0) == over, f"{'Fast' if d > 0 else 'Slow'}-paced matchup ({c['game_pace']:.0f} possessions "
                                 f"vs league {c['league_pace']:.0f})")
    if c.get("team_rest") == 1:
        add(not over, "Second night of a back-to-back")
    if c.get("strength_gap") is not None and abs(c["strength_gap"]) >= 10:
        add(not over, "Lopsided matchup on recent form: starters may sit late if it becomes a blowout")
    out = c.get("teammates_out") or []
    if out:
        add(over, "Teammates out tonight: " + ", ".join(out) + " (more shots to go around)")
    if c.get("own_status") in ("Questionable", "Doubtful", "Probable"):
        cau.append(f"He is listed {c['own_status']} on the latest injury report")
    return sup, cau


# ---------------------------------------------------------------- digest

def candidates(boards: list[dict], per_game: int | None = PER_GAME, mode: str = "safe") -> tuple[list[dict], list[dict]]:
    """(milestone picks for one mode, line leans), each sorted most likely first; milestones capped per game
    unless per_game is None."""
    ms, leans = [], []
    for b in boards:
        for r in b["rows"]:
            if not r.get("prediction") or r.get("books", 0) < MIN_BOOKS or not r.get("milestones"):
                continue
            c = r.get("context") or {}
            if c.get("own_status") in ("Out", "Doubtful"):
                continue
            base = {"game": b["matchup"], "tip_utc": b["tip_utc"], "game_id": b["game_id"], "row": r,
                    "stage": b.get("stage", "final"), "odds_utc": b.get("odds_fetched_utc") or b.get("written_utc")}
            m = {int(k): v for k, v in r["milestones"].items()}
            t = select(m, mode)
            if t is not None:
                ms.append({**base, "pick": f"{r['player_name']} {t}+ points", "threshold": t, "p": m[t], "mode": mode})
            p = r["market_p_over"]
            side = "Over" if p >= 0.5 else "Under"
            leans.append({**base, "pick": f"{r['player_name']} {side} {r['line']}", "side": side,
                          "p": max(p, 1 - p), "model_agrees": (r["p_over"] >= 0.5) == (side == "Over")})
    srt = sorted(ms, key=lambda x: (-x["p"], -x.get("threshold", 0)))
    cap = lambda xs: _per_game(xs, per_game) if per_game else xs
    return cap(srt), sorted(leans, key=lambda x: -x["p"])


def _per_game(xs: list[dict], k: int = PER_GAME) -> list[dict]:
    n, out = {}, []
    for x in xs:
        if n.get(x["game_id"], 0) < k:
            n[x["game_id"]] = n.get(x["game_id"], 0) + 1
            out.append(x)
    return out


def _ist(utc: str) -> str:
    from .board import ist
    return ist(utc)


def _block(x: dict, title: str) -> list[str]:
    r = x["row"]
    sup, cau = reasons(r, x["threshold"] - 0.5, True)
    tag = " *(early)*" if x.get("stage") == "early" else ""
    lines = [f"**{title}{x['pick']}**{tag}: {x['p']:.0%} ({level(x['p'])}), fair odds {fair_odds(x['p']):.2f}  ",
             f"{x['game']}, tip {_ist(x['tip_utc'])} IST. Bookmakers' line {r['line']} "
             f"({r['market_p_over']:.0%} Over); model's predicted points {r['predicted_points']}.", ""]
    lines += [f"- Why: {s}" for s in sup[:5]] or ["- Why: mostly the bookmakers' line sits well above this mark"]
    lines += [f"- Watch out: {s}" for s in cau[:3]]
    return lines + [""]


def render(date_us: str, boards: list[dict], per_mode: int = 5) -> str:
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    n_early = sum(1 for b in boards if b.get("stage") == "early")
    out = [f"# Today's picks, US date {date_us}", "",
           f"Updated {_ist(now)} IST from {len(boards)} game(s): {len(boards) - n_early} final, {n_early} early. "
           "Early picks use odds and injury news from the evening before; each game's picks are updated with "
           "pick-time odds 60 to 90 minutes before its tip-off. Predictions to follow, not bets.", "",
           "**How to read the confidence:** every percentage starts from the bookmakers' line (the most accurate "
           "number we found) and uses the model only for the shape around it. Fair odds = 1 / chance, with no "
           "bookmaker margin; a bookmaker would pay less. Safer picks win more often and pay less: no mode beats "
           "the bookmakers.", ""]
    by = {m: candidates(boards, mode=m)[0] for m in MODES}
    leans = candidates(boards)[1]
    if not any(by.values()) and not leans:
        return "\n".join(out + ["No games with odds yet today."]) + "\n"
    if by["safe"]:
        out += ["## Pick of the day", ""] + _block(by["safe"][0], "")
    for m, (lo, hi) in MODES.items():
        out += [f"## {m.capitalize()} picks ({lo:.0%}{'+' if hi >= 1 else f'-{hi:.0%}'}, fair odds "
                f"{1 / min(hi, 0.99):.2f}-{1 / lo:.2f})" if hi < 1 else f"## {m.capitalize()} picks ({lo:.0%}+, fair odds "
                f"up to {1 / lo:.2f})", "", f"{MODE_TEXT[m]}. At most {PER_GAME} per game.", ""]
        xs = by[m][:per_mode]
        out += [l for i, x in enumerate(xs, 1) for l in _block(x, f"{i}. ")] or ["None today.", ""]
    out += ["## Leans on the bookmakers' lines", "",
            "The bookmakers set these lines as near coin flips, so no lean here is better than about 55%. "
            "Model agreement is shown for interest only: on past games it did not make picks more accurate.", "",
            "| Pick | Chance | Level | Model agrees | Game | Tip (IST) |", "| --- | --- | --- | --- | --- | --- |"]
    for x in leans[:8]:
        out.append(f"| {x['pick']} | {x['p']:.0%} | {lean_level(x['p'])} | {'yes' if x['model_agrees'] else 'no'} "
                   f"| {x['game']} | {_ist(x['tip_utc'])} |")
    return "\n".join(out) + "\n"


def write(date_us: str) -> Path | None:
    from .board import boards_for
    boards = boards_for(date_us)
    OUT.mkdir(parents=True, exist_ok=True)
    md = render(date_us, boards)
    path = OUT / f"{date_us}.md"
    path.write_text(md, encoding="utf-8")
    (OUT / "latest.md").write_text(md, encoding="utf-8")
    return path


# ---------------------------------------------------------------- calibration check (FR-16 passes-when)

def check() -> dict:
    """Anchored milestone chances vs outcomes on the 2026-27 pick-time lines of the past-games comparison."""
    import pandas as pd

    from . import evaluate as E
    from .board import load_model

    lines = pd.read_csv(DATA / "backtest" / "lines.csv.gz", dtype={"game_id": str})
    L = lines[(lines["when"] == "pick") & (lines["season"] == "2026-27")]
    X = E.load()
    X["player_id"] = X["player_id"].astype(int)
    J = L.merge(X[X["season"] == "2026-27"], on=["game_id", "player_id"], suffixes=("", "_x"))
    pmf = load_model("2026-27").pmf(J)
    rows, picked = [], []
    for i in range(len(J)):
        m = milestones(pmf[i], J["line"].iat[i], J["p_mkt"].iat[i])
        y = int(J["points"].iat[i])
        for t, p in m.items():
            rows.append((t, p, int(y >= t)))
        for mode in MODES:                                   # the pick each mode would have offered
            t = select(m, mode)
            if t is not None:
                picked.append((mode, t, m[t], int(y >= t)))
    r = pd.DataFrame(rows, columns=["t", "p", "y"])
    r = r[(r["p"] > 0.01) & (r["p"] < 0.995)]
    b = pd.cut(r["p"], [0, .25, .4, .5, .6, .7, .75, .8, .85, .9, .95, 1])
    tab = r.groupby(b, observed=True).agg(n=("y", "size"), stated=("p", "mean"), actual=("y", "mean"))
    pk = pd.DataFrame(picked, columns=["mode", "t", "p", "y"])
    modes = {m: {"n": int(len(g)), "stated": round(float(g["p"].mean()), 4), "actual": round(float(g["y"].mean()), 4),
                 "mean_mark": round(float(g["t"].mean()), 1), "fair_odds": round(float((1 / g["p"]).mean()), 2)}
             for m, g in pk.groupby("mode")}
    res = {"lines": len(J), "milestone_outcomes": len(r),
           "table": [{"bin": str(k), "n": int(v.n), "stated": round(v.stated, 4), "actual": round(v.actual, 4)}
                     for k, v in tab.iterrows()],
           "modes": modes}
    print(json.dumps(res, indent=1))
    return res


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "check":
        res = check()
        (ROOT / "docs" / "evidence" / "fr16_confidence_check.json").write_text(json.dumps(res, indent=1),
                                                                                encoding="utf-8")
    else:
        from .board import utc_now
        print(write(sys.argv[1] if len(sys.argv) > 1 else utc_now().strftime("%Y-%m-%d")))
