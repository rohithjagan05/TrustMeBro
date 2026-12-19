"""FR-10: the 18 Dec 2026 'early' migration re-pointed picks.snapshot_id at a dropped table (SQLite 3.26+
rename behaviour), so every new pick failed with 'no such table: main.odds_snapshots_old'. FAKE database only."""
import sqlite3

from nba_edge import db


def _break_like_18_dec(path):
    con = sqlite3.connect(path)
    con.execute("PRAGMA foreign_keys = OFF")
    sql = con.execute("SELECT sql FROM sqlite_master WHERE name = 'odds_snapshots'").fetchone()[0]
    con.executescript("ALTER TABLE odds_snapshots RENAME TO odds_snapshots_old;" + sql + ";"
                      "INSERT INTO odds_snapshots SELECT * FROM odds_snapshots_old; DROP TABLE odds_snapshots_old;")
    con.commit()
    assert con.execute("SELECT count(*) FROM sqlite_master WHERE sql LIKE '%odds_snapshots_old%'").fetchone()[0] == 2
    con.close()


def test_fr10_connect_repairs_picks_that_point_at_the_dropped_odds_table(tmp_path):
    path = tmp_path / "FAKE.sqlite"
    db.connect(path).close()
    _break_like_18_dec(path)
    con = db.connect(path)
    assert con.execute("SELECT count(*) FROM sqlite_master WHERE sql LIKE '%odds_snapshots_old%'").fetchone()[0] == 0
    assert con.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    assert con.execute("PRAGMA foreign_key_check").fetchall() == []


def test_fr10_future_snapshot_migrations_leave_picks_references_alone(tmp_path, monkeypatch):
    path = tmp_path / "FAKE.sqlite"
    db.connect(path).close()
    con = sqlite3.connect(path)                     # pretend the table predates 'early', forcing a migration
    con.execute("PRAGMA writable_schema = ON")
    con.execute("UPDATE sqlite_master SET sql = replace(sql, ', ''early''', '') WHERE name = 'odds_snapshots'")
    v = con.execute("PRAGMA schema_version").fetchone()[0]
    con.execute(f"PRAGMA schema_version = {v + 1}")
    con.commit(); con.close()
    con = db.connect(path)
    assert "'early'" in con.execute("SELECT sql FROM sqlite_master WHERE name = 'odds_snapshots'").fetchone()[0]
    assert con.execute("SELECT count(*) FROM sqlite_master WHERE sql LIKE '%odds_snapshots_old%'").fetchone()[0] == 0
    assert con.execute("PRAGMA foreign_key_check").fetchall() == []
