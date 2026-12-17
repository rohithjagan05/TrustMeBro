"""Daily phone message with the top picks (owner decision, 17 Dec 2026), sent through a Telegram bot.

Needs TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID in .env (filled in by the owner). Without them it does nothing.
One message per US game date, sent once every game of that date has its board (or has tipped off), so it
holds the whole day. It sends only pick text (player, mark, chance, fair odds, game, time); no keys or
account data. The token sits in the request URL, so it is scrubbed from every error message and never logged.

Usage: .venv/Scripts/python -m nba_edge.notify [DATE] [--test]
"""
from __future__ import annotations

import json
import sys
from datetime import datetime, timezone

import requests

from . import picks as P
from .board import BOARDS, ist
from .config import ROOT, get_secret, load_config

CFG = load_config()
SENT = ROOT / CFG["paths"]["data_dir"] / "notified.json"
API = "https://api.telegram.org/bot{token}/sendMessage"
PER_MODE = 3


def _send(text: str) -> None:
    token, chat = get_secret("TELEGRAM_BOT_TOKEN"), get_secret("TELEGRAM_CHAT_ID")
    if not token or not chat:
        raise RuntimeError("TELEGRAM_BOT_TOKEN or TELEGRAM_CHAT_ID missing from .env")
    try:
        r = requests.post(API.format(token=token), data={"chat_id": chat, "text": text}, timeout=20)
        body = r.text
    except requests.RequestException as exc:
        raise RuntimeError(str(exc).replace(token, "<token>")) from None
    if r.status_code != 200:
        raise RuntimeError(f"Telegram HTTP {r.status_code}: {body.replace(token, '<token>')[:200]}")


def message(date_us: str, boards: list[dict]) -> str | None:
    by = {m: P.candidates(boards, mode=m)[0][:PER_MODE] for m in P.MODES}
    if not any(by.values()):
        return None
    lines = [f"NBA Edge picks, US {date_us}", "Predictions to follow, not bets. Fair odds have no bookmaker margin."]
    for m, xs in by.items():
        lo, hi = P.MODES[m]
        lines += ["", f"{m.upper()} ({lo:.0%}{'+' if hi >= 1 else f'-{hi:.0%}'})"]
        for x in xs:
            lines.append(f"- {x['pick']}: {x['p']:.0%}, fair odds {P.fair_odds(x['p']):.2f} "
                         f"({x['game']}, {ist(x['tip_utc']).split(' ')[-1]} IST)")
        if not xs:
            lines.append("- none today")
    lines += ["", "Reasons and all picks: open the NBA Edge app (scripts/app.cmd)."]
    return "\n".join(lines)


def due(con, date_us: str, now: str) -> bool:
    """True once every game of the date has a board or has already tipped off."""
    have = {p.stem for p in (BOARDS / date_us).glob("*.json")} if (BOARDS / date_us).exists() else set()
    games = con.execute("SELECT game_id, tip_utc FROM games WHERE game_date_us = ?", (date_us,)).fetchall()
    return bool(games) and bool(have) and all(g["game_id"] in have or g["tip_utc"] <= now for g in games)


def job_notify(con, now: datetime | None = None) -> str | None:
    from .logger import log

    if not get_secret("TELEGRAM_BOT_TOKEN") or not get_secret("TELEGRAM_CHAT_ID"):
        return None                                        # not set up: stay silent
    now_s = (now or datetime.now(timezone.utc)).strftime("%Y-%m-%dT%H:%M:%SZ")
    sent = json.loads(SENT.read_text(encoding="utf-8")) if SENT.exists() else {}
    for d in sorted({p.name for p in BOARDS.iterdir() if p.is_dir()} if BOARDS.exists() else []):
        if d in sent or not due(con, d, now_s):
            continue
        boards = [json.loads(p.read_text(encoding="utf-8")) for p in (BOARDS / d).glob("*.json")]
        text = message(d, boards)
        if text is None:
            sent[d] = {"utc": now_s, "status": "no picks"}
        else:
            try:
                _send(text)
                sent[d] = {"utc": now_s, "status": "sent"}
                log("notify", "info", f"daily picks message sent for US {d}")
            except RuntimeError as e:
                log("notify", "error", str(e))
                continue
        SENT.write_text(json.dumps(sent, indent=1), encoding="utf-8")
    return None


if __name__ == "__main__":
    if "--test" in sys.argv:
        _send("NBA Edge: test message. Daily picks will arrive here.")
        print("test message sent")
    else:
        from . import db as dbmod
        job_notify(dbmod.connect())
