"""Paper picks and ledger (Phase 2: FR-10, FR-11, NFR-01). Virtual money only; nothing is ever placed.

Both tables are append-only (SQLite triggers refuse UPDATE and DELETE) and hash-chained:
each row stores the previous row's hash, so any edit to an earlier row breaks verify().

Two separate books with identical rules: "main" (tables picks, ledger) and "model_only"
(tables model_only_picks, model_only_ledger; FR-15, never mixed with the main ledger).
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
import subprocess
from datetime import datetime

from .config import ROOT

STARTING_BANKROLL = 500.0
PORTFOLIOS = ("market_only", "random")      # the model portfolio is added in Phase 3/4
GENESIS = "0" * 64
BOOKS = {"main": ("picks", "ledger"), "model_only": ("model_only_picks", "model_only_ledger")}

SCHEMA = """
CREATE TABLE IF NOT EXISTS {P} (
    pick_id        INTEGER PRIMARY KEY,
    portfolio      TEXT NOT NULL,
    game_id        TEXT NOT NULL REFERENCES games(game_id),
    game_date_us   TEXT NOT NULL,
    player_id      INTEGER NOT NULL,
    player_name    TEXT NOT NULL,
    side           TEXT NOT NULL CHECK (side IN ('Over', 'Under')),
    line           REAL NOT NULL,
    bookmaker      TEXT NOT NULL,
    price          REAL NOT NULL CHECK (price > 1),
    stake          REAL NOT NULL CHECK (stake > 0),
    prob           REAL NOT NULL CHECK (prob > 0 AND prob < 1),   -- probability used for the decision
    ev             REAL NOT NULL,
    snapshot_id    INTEGER NOT NULL REFERENCES odds_snapshots(id),
    tip_utc        TEXT NOT NULL,
    locked_utc     TEXT NOT NULL CHECK (locked_utc < tip_utc),    -- FR-10: locked before tip-off
    reason         TEXT NOT NULL,
    code_version   TEXT NOT NULL,                                 -- NFR-01
    model_version  TEXT NOT NULL,
    config_hash    TEXT NOT NULL,
    prev_hash      TEXT NOT NULL,
    hash           TEXT NOT NULL UNIQUE
);

CREATE TABLE IF NOT EXISTS {L} (
    entry_id   INTEGER PRIMARY KEY,
    utc        TEXT NOT NULL,
    portfolio  TEXT NOT NULL,
    kind       TEXT NOT NULL CHECK (kind IN ('deposit', 'stake', 'win', 'loss', 'push', 'void')),
    pick_id    INTEGER REFERENCES {P}(pick_id),
    amount     REAL NOT NULL,             -- money in (+) or out (-) of the bankroll
    note       TEXT,
    prev_hash  TEXT NOT NULL,
    hash       TEXT NOT NULL UNIQUE
);

CREATE TRIGGER IF NOT EXISTS {P}_no_update BEFORE UPDATE ON {P}
BEGIN SELECT RAISE(ABORT, '{P} are append-only'); END;
CREATE TRIGGER IF NOT EXISTS {P}_no_delete BEFORE DELETE ON {P}
BEGIN SELECT RAISE(ABORT, '{P} are append-only'); END;
CREATE TRIGGER IF NOT EXISTS {L}_no_update BEFORE UPDATE ON {L}
BEGIN SELECT RAISE(ABORT, '{L} is append-only'); END;
CREATE TRIGGER IF NOT EXISTS {L}_no_delete BEFORE DELETE ON {L}
BEGIN SELECT RAISE(ABORT, '{L} is append-only'); END;
"""

PICK_FIELDS = ["portfolio", "game_id", "game_date_us", "player_id", "player_name", "side", "line", "bookmaker",
               "price", "stake", "prob", "ev", "snapshot_id", "tip_utc", "locked_utc", "reason",
               "code_version", "model_version", "config_hash"]
LEDGER_FIELDS = ["utc", "portfolio", "kind", "pick_id", "amount", "note"]


class LateError(ValueError):
    """FR-10: a pick at or after tip-off is rejected."""


def ensure(con: sqlite3.Connection) -> None:
    for P, L in BOOKS.values():
        con.executescript(SCHEMA.replace("{P}", P).replace("{L}", L))


def _hash(prev: str, row: dict, fields: list[str]) -> str:
    body = json.dumps({f: row[f] for f in fields}, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256((prev + body).encode()).hexdigest()


def _last_hash(con, table: str) -> str:
    r = con.execute(f"SELECT hash FROM {table} ORDER BY rowid DESC LIMIT 1").fetchone()
    return r[0] if r else GENESIS


def code_version() -> str:
    try:
        sha = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, capture_output=True,
                             text=True, timeout=10).stdout.strip()
        dirty = subprocess.run(["git", "status", "--porcelain", "--untracked-files=no"], cwd=ROOT,
                               capture_output=True, text=True, timeout=10).stdout.strip()
        return (sha or "unknown") + ("-dirty" if dirty else "")
    except (OSError, subprocess.SubprocessError):
        return "unknown"


def config_hash() -> str:
    return hashlib.sha256((ROOT / "config.toml").read_bytes()).hexdigest()[:16]


def append_entry(con, portfolio: str, kind: str, amount: float, utc: str,
                 pick_id: int | None = None, note: str | None = None, book: str = "main") -> int:
    L = BOOKS[book][1]
    row = {"utc": utc, "portfolio": portfolio, "kind": kind, "pick_id": pick_id,
           "amount": round(amount, 2), "note": note}
    prev = _last_hash(con, L)
    h = _hash(prev, row, LEDGER_FIELDS)
    cur = con.execute(f"INSERT INTO {L} ({','.join(LEDGER_FIELDS)}, prev_hash, hash) "
                      f"VALUES ({','.join('?' * len(LEDGER_FIELDS))}, ?, ?)",
                      [row[f] for f in LEDGER_FIELDS] + [prev, h])
    return cur.lastrowid


def balance(con, portfolio: str, book: str = "main") -> float:
    """FR-11: the balance is the sum of the ledger entries, nothing else."""
    return round(con.execute(f"SELECT COALESCE(SUM(amount), 0) FROM {BOOKS[book][1]} WHERE portfolio = ?",
                             (portfolio,)).fetchone()[0], 2)


def open_bankroll(con, portfolio: str, utc: str, book: str = "main") -> None:
    if not con.execute(f"SELECT 1 FROM {BOOKS[book][1]} WHERE portfolio = ? AND kind = 'deposit'",
                       (portfolio,)).fetchone():
        append_entry(con, portfolio, "deposit", STARTING_BANKROLL, utc, note="starting virtual bankroll", book=book)


def lock_pick(con, pick: dict, now_utc: str, book: str = "main") -> int:
    """Append a pick and its stake. Rejects late picks (FR-10) and stakes above the balance."""
    if now_utc >= pick["tip_utc"]:
        raise LateError(f"pick at {now_utc} is not before tip-off {pick['tip_utc']}")
    snap = con.execute("SELECT snapshot_type FROM odds_snapshots WHERE id = ?", (pick["snapshot_id"],)).fetchone()
    if not snap or snap[0] != "pick":
        raise ValueError("picks may only use live pick-time snapshots, never backfill or closing prices")
    stake = round(pick["stake"], 2)
    if stake <= 0 or stake > balance(con, pick["portfolio"], book):
        raise ValueError(f"stake {stake} is not within the available balance")
    row = {**pick, "stake": stake, "locked_utc": now_utc, "code_version": pick.get("code_version") or code_version(),
           "config_hash": pick.get("config_hash") or config_hash()}
    P = BOOKS[book][0]
    prev = _last_hash(con, P)
    h = _hash(prev, row, PICK_FIELDS)
    cur = con.execute(f"INSERT INTO {P} ({','.join(PICK_FIELDS)}, prev_hash, hash) "
                      f"VALUES ({','.join('?' * len(PICK_FIELDS))}, ?, ?)",
                      [row[f] for f in PICK_FIELDS] + [prev, h])
    pid = cur.lastrowid
    append_entry(con, pick["portfolio"], "stake", -stake, now_utc, pid,
                 f"{pick['player_name']} {pick['side']} {pick['line']} @ {pick['price']} ({pick['bookmaker']})",
                 book=book)
    return pid


def outcome(side: str, line: float, points: int | None, played: bool) -> str:
    """FR-11 with the 17 Dec 2026 void rule: void if 0 minutes or no box-score row."""
    if not played or points is None:
        return "void"
    if points == line:
        return "push"
    over_wins = points > line
    return "win" if over_wins == (side == "Over") else "loss"


def settle_pick(con, pick: sqlite3.Row, points: int | None, played: bool, utc: str, book: str = "main") -> str:
    if con.execute(f"SELECT 1 FROM {BOOKS[book][1]} WHERE pick_id = ? AND kind != 'stake'",
                   (pick["pick_id"],)).fetchone():
        raise ValueError(f"pick {pick['pick_id']} is already settled")
    res = outcome(pick["side"], pick["line"], points, played)
    amount = {"win": pick["stake"] * pick["price"], "loss": 0.0,
              "push": pick["stake"], "void": pick["stake"]}[res]
    note = "no box-score row or 0 minutes" if res == "void" else f"scored {points}"
    append_entry(con, pick["portfolio"], res, amount, utc, pick["pick_id"], note, book=book)
    return res


def verify(con) -> list[str]:
    """Recompute every hash chain (both books). Returns a list of problems (empty = intact)."""
    problems = []
    chains = [(t, f, k) for P, L in BOOKS.values()
              for t, f, k in ((P, PICK_FIELDS, "pick_id"), (L, LEDGER_FIELDS, "entry_id"))]
    for table, fields, key in chains:
        prev = GENESIS
        for r in con.execute(f"SELECT * FROM {table} ORDER BY rowid"):
            row = dict(r)
            if row["prev_hash"] != prev:
                problems.append(f"{table} {row[key]}: chain broken (prev_hash)")
            if _hash(row["prev_hash"], row, fields) != row["hash"]:
                problems.append(f"{table} {row[key]}: contents changed after it was written")
            prev = row["hash"]
    return problems


def now_iso() -> str:
    from datetime import timezone
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
