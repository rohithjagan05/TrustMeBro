"""SQLite tables for the data logger (FR-01, FR-02). Times are stored as UTC ISO strings."""
from __future__ import annotations

import sqlite3
from pathlib import Path

from .config import ROOT, load_config

SCHEMA = """
CREATE TABLE IF NOT EXISTS games (
    game_id             TEXT PRIMARY KEY,          -- nba_api game ID
    game_date_us        TEXT NOT NULL,             -- US (ET) game date, YYYY-MM-DD
    tip_utc             TEXT NOT NULL,             -- scheduled tip-off
    home                TEXT NOT NULL,             -- tricode
    away                TEXT NOT NULL,
    status              INTEGER NOT NULL,          -- 1 scheduled, 2 live, 3 final
    odds_api_event_id   TEXT,
    oddspapi_fixture_id TEXT,
    true_tip_utc        TEXT,                      -- actual tip-off, from OddsPapi
    updated_utc         TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS players (
    player_id   INTEGER PRIMARY KEY,               -- nba_api person ID
    full_name   TEXT NOT NULL,
    name_key    TEXT NOT NULL,                     -- normalised name for matching
    team        TEXT,                              -- tricode when last refreshed
    updated_utc TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS player_games (
    game_id     TEXT NOT NULL REFERENCES games(game_id),
    player_id   INTEGER NOT NULL,
    team        TEXT NOT NULL,
    minutes     REAL,                              -- NULL when the player did not play
    points      INTEGER,
    played      INTEGER NOT NULL,                  -- 1 if minutes > 0
    comment     TEXT,                              -- e.g. DNP reason from the box score
    fetched_utc TEXT NOT NULL,
    raw_path    TEXT NOT NULL,
    PRIMARY KEY (game_id, player_id)
);

CREATE TABLE IF NOT EXISTS injuries (
    report_time_utc TEXT NOT NULL,                 -- report's own time (published in ET)
    game_date_us    TEXT NOT NULL,
    matchup         TEXT NOT NULL,
    team            TEXT NOT NULL,
    player_name_raw TEXT NOT NULL,
    player_id       INTEGER,                       -- NULL if the name did not match
    status          TEXT NOT NULL,
    reason          TEXT,
    fetched_utc     TEXT NOT NULL,
    raw_path        TEXT NOT NULL,
    PRIMARY KEY (report_time_utc, team, player_name_raw)
);

CREATE TABLE IF NOT EXISTS odds_snapshots (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    source          TEXT NOT NULL CHECK (source IN ('odds_api', 'oddspapi')),
    snapshot_type   TEXT NOT NULL CHECK (snapshot_type IN ('pick', 'closing', 'backfill', 'early')),
                                                   -- backfill: rebuilt after tip-off; never used for picks (FR-10)
                                                   -- early: the evening before, for FR-16 early picks only; never a bet
    game_id         TEXT NOT NULL REFERENCES games(game_id),
    bookmaker       TEXT NOT NULL,
    market          TEXT NOT NULL,
    player_name_raw TEXT NOT NULL,
    player_id       INTEGER,
    line            REAL NOT NULL,
    over_price      REAL NOT NULL CHECK (over_price > 1),
    under_price     REAL NOT NULL CHECK (under_price > 1),
    price_time_utc  TEXT NOT NULL,                 -- bookmaker's update time for this price
    fetched_utc     TEXT NOT NULL,                 -- when we downloaded it
    raw_path        TEXT NOT NULL,
    raw_sha256      TEXT NOT NULL,
    UNIQUE (source, snapshot_type, game_id, bookmaker, player_name_raw, line, fetched_utc)
);
"""


def db_path() -> Path:
    return ROOT / load_config()["paths"]["database"]


def connect(path: Path | str | None = None) -> sqlite3.Connection:
    path = path or db_path()
    if str(path) != ":memory:":
        Path(path).parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(path)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys = ON")
    con.executescript(SCHEMA)
    _migrate(con)
    from .ledger import ensure as ensure_ledger      # picks and ledger tables (Phase 2)
    ensure_ledger(con)
    return con


def _repair_references(con: sqlite3.Connection) -> None:
    """Databases migrated on 18 Dec 2026 have picks tables whose snapshot reference points at the dropped table
    'odds_snapshots_old', so every new pick failed. Point it back at odds_snapshots. Only the reference text in
    the table definition changes; no row is touched, so the append-only hash chains are unchanged."""
    bad = con.execute("SELECT name FROM sqlite_master WHERE type = 'table' AND sql LIKE '%odds_snapshots_old%'"
                      ).fetchall()
    if not bad or con.execute("SELECT 1 FROM sqlite_master WHERE name = 'odds_snapshots_old'").fetchone():
        return
    ver = con.execute("PRAGMA schema_version").fetchone()[0]
    con.execute("PRAGMA writable_schema = ON")
    con.execute("""UPDATE sqlite_master SET sql = replace(replace(sql, 'REFERENCES "odds_snapshots_old"',
                   'REFERENCES odds_snapshots'), 'REFERENCES odds_snapshots_old', 'REFERENCES odds_snapshots')
                   WHERE type = 'table' AND sql LIKE '%odds_snapshots_old%'""")
    con.execute(f"PRAGMA schema_version = {ver + 1}")
    con.execute("PRAGMA writable_schema = OFF")
    con.commit()
    if con.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
        raise RuntimeError("database integrity check failed after repairing the picks reference")


def _migrate(con: sqlite3.Connection) -> None:
    """Allow snapshot types added later ('backfill' 17 Dec 2026, 'early' 18 Dec 2026) in older databases."""
    _repair_references(con)
    sql = con.execute("SELECT sql FROM sqlite_master WHERE name = 'odds_snapshots'").fetchone()[0]
    if "'early'" in sql:
        return
    con.execute("PRAGMA foreign_keys = OFF")
    # legacy_alter_table: without it SQLite 3.26+ re-points other tables' references (picks.snapshot_id) to the
    # renamed table, which is then dropped, and every later pick fails (found 19 Dec 2026).
    con.execute("PRAGMA legacy_alter_table = ON")
    con.executescript("ALTER TABLE odds_snapshots RENAME TO odds_snapshots_old;" + SCHEMA +
                      "INSERT INTO odds_snapshots SELECT * FROM odds_snapshots_old; DROP TABLE odds_snapshots_old;")
    con.execute("PRAGMA legacy_alter_table = OFF")
    con.execute("PRAGMA foreign_keys = ON")
    con.commit()
