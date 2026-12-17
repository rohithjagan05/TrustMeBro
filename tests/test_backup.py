"""Daily backup (owner decision 17 Dec 2026, NFR-01). Uses a FAKE data folder."""
import sqlite3
import zipfile

from nba_edge import backup as B


def test_backup_snapshots_db_zips_data_and_keeps_newest(tmp_path, monkeypatch):
    data = tmp_path / "data"
    (data / "boards").mkdir(parents=True)
    db = data / "nba_edge.sqlite"
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE t (x)")
    con.execute("INSERT INTO t VALUES ('FAKE')")
    con.commit()
    (data / "boards" / "FAKE.json").write_text("{}", encoding="utf-8")
    monkeypatch.setattr(B, "DATA", data)
    monkeypatch.setattr(B, "DB", db)
    monkeypatch.setitem(B.CFG["paths"], "data_dir", "data")
    dest = tmp_path / "backups"
    for i in range(3):
        (dest / f"nba-edge-data-2020010{i}T000000Z.zip").parent.mkdir(exist_ok=True)
        (dest / f"nba-edge-data-2020010{i}T000000Z.zip").write_bytes(b"old")
    out = B.run(dest, keep=2)
    with zipfile.ZipFile(out) as z:
        names = set(z.namelist())
        assert {"data/nba_edge.sqlite", "data/boards/FAKE.json"} <= names
        snap = tmp_path / "snap.sqlite"
        snap.write_bytes(z.read("data/nba_edge.sqlite"))
    assert sqlite3.connect(snap).execute("SELECT x FROM t").fetchone()[0] == "FAKE"
    assert sorted(p.name for p in dest.glob("*.zip"))[-1] == out.name and len(list(dest.glob("*.zip"))) == 2
