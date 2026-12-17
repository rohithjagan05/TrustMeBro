"""FR-17 local app: today's picks, game boards, track record and ledgers.

Python standard library only. Listens on 127.0.0.1 (this computer only), opens the database read-only
and never writes to it. Static files are in src/nba_edge/ui_static/.

Usage: .venv/Scripts/python -m nba_edge.ui [--port 8765] [--no-browser]
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import webbrowser
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from . import picks as P
from .board import boards_for, ist
from .config import ROOT, load_config

CFG = load_config()
DATA = ROOT / CFG["paths"]["data_dir"]
BOARDS = DATA / "boards"
STATIC = Path(__file__).parent / "ui_static"
EVID = ROOT / "docs" / "evidence"
TYPES = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8",
         ".css": "text/css; charset=utf-8", ".svg": "image/svg+xml", ".woff2": "font/woff2"}


def db() -> sqlite3.Connection:
    con = sqlite3.connect(f"file:{ROOT / CFG['paths']['database']}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    return con


def now_utc() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def box(con, game_id: str) -> dict[int, sqlite3.Row] | None:
    rows = con.execute("SELECT player_id, points, played FROM player_games WHERE game_id = ?", (game_id,)).fetchall()
    return {r["player_id"]: r for r in rows} if rows else None


def result(con, cache: dict, game_id: str, pid: int, hit) -> dict:
    """hit: function(points) -> bool. 'pending' until the box score is in; 'void' if he did not play."""
    if game_id not in cache:
        cache[game_id] = box(con, game_id)
    b = cache[game_id]
    if b is None:
        return {"state": "pending"}
    r = b.get(pid)
    if r is None or not r["played"]:
        return {"state": "void"}
    return {"state": "hit" if hit(r["points"]) else "miss", "points": r["points"]}


def pick_json(x: dict, rank: int | None, con, cache) -> dict:
    r = x["row"]
    t = x["threshold"]
    why, watch = P.reasons(r, t - 0.5, True)
    return {"id": f"{x['game_id']}:{r['player_id']}:{t}", "player": r["player_name"], "player_id": r["player_id"],
            "team": r.get("team"), "mark": t, "pick": x["pick"], "p": x["p"], "level": P.level(x["p"]),
            "mode": x.get("mode", "safe"), "fair_odds": P.fair_odds(x["p"]),
            "game_id": x["game_id"], "game": x["game"], "tip_utc": x["tip_utc"], "tip_ist": ist(x["tip_utc"]),
            "line": r["line"], "market_over": r["market_p_over"], "predicted": r.get("predicted_points"),
            "last10": (r.get("context") or {}).get("last10", []), "milestones": r.get("milestones"),
            "why": why[:5], "watch": watch[:3], "rank": rank, "top": rank is not None,
            "stage": x.get("stage", "final"), "odds_ist": ist(x["odds_utc"]) if x.get("odds_utc") else None,
            "result": result(con, cache, x["game_id"], r["player_id"], lambda pts: pts >= t)}


def lean_json(x: dict, con, cache) -> dict:
    r, side, line = x["row"], x["side"], x["row"]["line"]
    return {"pick": x["pick"], "player": r["player_name"], "p": x["p"], "level": P.lean_level(x["p"]),
            "model_agrees": x["model_agrees"], "game": x["game"], "game_id": x["game_id"], "tip_ist": ist(x["tip_utc"]),
            "result": result(con, cache, x["game_id"], r["player_id"],
                             lambda pts: pts > line if side == "Over" else pts < line)}


def api_day(date: str) -> dict:
    con, cache = db(), {}
    bs = boards_for(date)
    have = {b["game_id"]: b.get("stage", "final") for b in bs}
    with_ms = {b["game_id"] for b in bs if any(r.get("milestones") for r in b["rows"])}
    games = []
    now = now_utc()
    for g in con.execute("SELECT * FROM games WHERE game_date_us = ? ORDER BY tip_utc", (date,)):
        due = datetime.fromisoformat(g["tip_utc"].replace("Z", "+00:00")) - timedelta(minutes=90)
        state = "final" if g["status"] == 3 or box(con, g["game_id"]) else ("live" if g["tip_utc"] <= now else "upcoming")
        games.append({"game_id": g["game_id"], "matchup": f"{g['away']} @ {g['home']}", "tip_utc": g["tip_utc"],
                      "tip_ist": ist(g["tip_utc"]), "state": state, "board": g["game_id"] in have,
                      "has_picks": g["game_id"] in with_ms, "stage": have.get(g["game_id"]),
                      "picks_from_ist": ist(due.strftime("%Y-%m-%dT%H:%M:%SZ"))})
    pk, top_of = [], {}
    for mode in P.MODES:
        top, _ = P.candidates(bs, mode=mode)
        allm, _ = P.candidates(bs, per_game=None, mode=mode)
        rank = {(x["game_id"], x["row"]["player_id"], x["threshold"]): i + 1 for i, x in enumerate(top[:P.TOP_N])}
        ms = [pick_json(x, rank.get((x["game_id"], x["row"]["player_id"], x["threshold"])), con, cache) for x in allm]
        top_of[mode] = next((m["id"] for m in ms if m["rank"] == 1), None)
        pk += ms
    leans = P.candidates(bs)[1]
    return {"date": date, "updated_ist": ist(now), "games": games, "picks": pk, "top_of": top_of,
            "pick_of_day": top_of.get("safe"), "leans": [lean_json(x, con, cache) for x in leans[:12]],
            "modes": mode_info(),
            "settings": {"top_n": P.TOP_N, "per_game": P.PER_GAME},
            "early_from_hours": CFG["early"]["hours_before_first_tip"]}


def mode_info() -> dict:
    """Each mode's range and its tested record on past games (FR-16 evidence)."""
    ev = EVID / "fr16_confidence_check.json"
    tested = json.loads(ev.read_text(encoding="utf-8")).get("modes", {}) if ev.exists() else {}
    return {m: {"lo": lo, "hi": hi, "text": P.MODE_TEXT[m], "tested": tested.get(m)} for m, (lo, hi) in P.MODES.items()}


def api_board(date: str, game_id: str) -> dict:
    con, cache = db(), {}
    b = next((b for b in boards_for(date) if b["game_id"] == game_id), None)
    if b is None:
        return {"error": "no board for this game yet"}
    rows = []
    for r in b["rows"]:
        if not r.get("prediction"):
            rows.append({"player": r["player_name"], "line": r["line"], "reason": r["reason"]})
            continue
        res = result(con, cache, game_id, r["player_id"], lambda pts, l=r["line"]: pts > l)
        rows.append({"player": r["player_name"], "player_id": r["player_id"], "team": r.get("team"), "line": r["line"],
                     "books": r["books"], "market_over": r["market_p_over"], "model_over": r["p_over"],
                     "predicted": r["predicted_points"], "recent10": r["recent_avg_l10"],
                     "milestones": r.get("milestones"), "status": (r.get("context") or {}).get("own_status"),
                     "points": res.get("points"), "state": res["state"]})
    return {"game_id": game_id, "matchup": b["matchup"], "tip_ist": ist(b["tip_utc"]),
            "written_ist": ist(b["written_utc"]), "stage": b.get("stage", "final"),
            "odds_ist": ist(b.get("odds_fetched_utc") or b["written_utc"]), "rows": rows}


def api_record() -> dict:
    """The published top picks (as on each day's picks page) and how they turned out."""
    con, cache = db(), {}
    days, every = [], []
    for d in sorted((p.name for p in BOARDS.iterdir() if p.is_dir()), reverse=True) if BOARDS.exists() else []:
        bs = boards_for(d)
        ps = [pick_json(x, i + 1, con, cache) | {"date": d}
              for mode in P.MODES for i, x in enumerate(P.candidates(bs, mode=mode)[0][:P.TOP_N])]
        done = [p for p in ps if p["result"]["state"] in ("hit", "miss")]
        days.append({"date": d, "n": len(ps), "settled": len(done), "hits": sum(p["result"]["state"] == "hit" for p in done),
                     "stated": sum(p["p"] for p in done) / len(done) if done else None})
        every += ps
    done = [p for p in every if p["result"]["state"] in ("hit", "miss")]
    bands = []
    for name, (lo, hi) in P.MODES.items():
        b = [p for p in done if p["mode"] == name]
        bands.append({"level": name, "range": f"{lo:.0%}–{min(hi, 1):.0%}", "n": len(b),
                      "stated": sum(p["p"] for p in b) / len(b) if b else None,
                      "actual": sum(p["result"]["state"] == "hit" for p in b) / len(b) if b else None})
    check = json.loads((EVID / "fr16_confidence_check.json").read_text(encoding="utf-8")) \
        if (EVID / "fr16_confidence_check.json").exists() else None
    return {"live": {"n": len(done), "stated": sum(p["p"] for p in done) / len(done) if done else None,
                     "actual": sum(p["result"]["state"] == "hit" for p in done) / len(done) if done else None,
                     "pending": sum(p["result"]["state"] == "pending" for p in every)},
            "bands": bands, "days": days, "recent": every[:60], "backtest": check, "modes": mode_info()}


def api_ledgers() -> dict:
    con = db()
    out = []
    for name, P_, L_, pf, label in (("model_only", "model_only_picks", "model_only_ledger", "model_only",
                                     "Model only (FR-15)"),
                                    ("market_only", "picks", "ledger", "market_only", "Market only"),
                                    ("random", "picks", "ledger", "random", "Random")):
        dep = con.execute(f"SELECT COALESCE(SUM(amount),0) FROM {L_} WHERE portfolio=? AND kind='deposit'", (pf,)).fetchone()[0]
        bal = con.execute(f"SELECT COALESCE(SUM(amount),0) FROM {L_} WHERE portfolio=?", (pf,)).fetchone()[0]
        bets = []
        for p in con.execute(f"SELECT * FROM {P_} WHERE portfolio=? ORDER BY locked_utc DESC LIMIT 60", (pf,)):
            s = con.execute(f"SELECT kind, amount FROM {L_} WHERE pick_id=? AND kind!='stake'", (p["pick_id"],)).fetchone()
            bets.append({"date": p["game_date_us"], "pick": f"{p['player_name']} {p['side']} {p['line']}",
                         "book": p["bookmaker"], "price": p["price"], "stake": p["stake"], "prob": p["prob"],
                         "locked_ist": ist(p["locked_utc"]), "result": s["kind"] if s else "open",
                         "pl": round(s["amount"] - p["stake"], 2) if s else None})
        open_ = sum(b["stake"] for b in bets if b["result"] == "open")
        out.append({"name": name, "label": label, "started": bool(dep), "deposited": dep, "balance": round(bal, 2),
                    "open": open_, "pl": round(bal + open_ - dep, 2) if dep else 0, "bets": bets})
    mc = json.loads((EVID / "phase3_market_comparison.json").read_text(encoding="utf-8")) \
        if (EVID / "phase3_market_comparison.json").exists() else None
    return {"books": out, "market_comparison": mc and {
        "lines": mc["pick_time"]["test_w_spec"]["n"], "w": mc["w_chosen"],
        "logloss_market": mc["pick_time"]["test_w_spec"]["logloss_market"],
        "logloss_model": mc["pick_time"]["test_w_spec"]["logloss_model"],
        "clv": mc["betting"]["test_w_spec"]["clv_mean"], "roi": mc["betting"]["test_w_spec"]["roi"]}}


def api_meta() -> dict:
    con = db()
    dates = [r[0] for r in con.execute("SELECT DISTINCT game_date_us FROM games ORDER BY game_date_us")]
    now = now_utc()
    # "today" = the US date of the next game still to tip off, else the last date with a board
    nxt = con.execute("SELECT game_date_us FROM games WHERE tip_utc > ? ORDER BY tip_utc LIMIT 1", (now,)).fetchone()
    with_boards = sorted(p.name for p in BOARDS.iterdir() if p.is_dir()) if BOARDS.exists() else []
    cur = nxt[0] if nxt else (with_boards[-1] if with_boards else (dates[-1] if dates else None))
    if with_boards and cur and with_boards[-1] < cur:
        # before the first board of a new day, keep showing the latest picks until they are settled
        last = with_boards[-1]
        if con.execute("SELECT 1 FROM games WHERE game_date_us = ? AND tip_utc > ?", (last, now)).fetchone():
            cur = last
    return {"dates": dates, "today": cur, "with_boards": with_boards, "now_ist": ist(now)}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):          # quiet console
        pass

    def send(self, code: int, body: bytes, ctype: str) -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        u = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        try:
            if u.path.startswith("/api/"):
                fn = {"/api/meta": lambda: api_meta(), "/api/day": lambda: api_day(q["date"]),
                      "/api/board": lambda: api_board(q["date"], q["game"]), "/api/record": api_record,
                      "/api/ledgers": api_ledgers}.get(u.path)
                if fn is None:
                    return self.send(404, b'{"error":"not found"}', "application/json")
                return self.send(200, json.dumps(fn(), default=str).encode(), "application/json; charset=utf-8")
            name = "index.html" if u.path in ("/", "") else u.path.lstrip("/")
            f = (STATIC / name).resolve()
            if STATIC.resolve() not in f.parents or not f.is_file():
                return self.send(404, b"not found", "text/plain")
            return self.send(200, f.read_bytes(), TYPES.get(f.suffix, "application/octet-stream"))
        except KeyError as e:
            return self.send(400, json.dumps({"error": f"missing {e}"}).encode(), "application/json")
        except Exception as e:                  # show the problem in the app instead of a dead page
            return self.send(500, json.dumps({"error": f"{type(e).__name__}: {e}"}).encode(), "application/json")


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(description="NBA Edge local app (FR-17)")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--no-browser", action="store_true")
    a = ap.parse_args(argv)
    srv = ThreadingHTTPServer(("127.0.0.1", a.port), Handler)
    url = f"http://127.0.0.1:{a.port}/"
    print(f"NBA Edge app on {url} (this computer only). Ctrl+C to stop.")
    if not a.no_browser:
        webbrowser.open(url)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
