"""FR-17 local app. All data here is FAKE, in an in-memory database and a temporary boards folder."""
import json
import sqlite3
import threading
import urllib.request
from http.server import ThreadingHTTPServer

import pytest

from nba_edge import db as dbmod
from nba_edge import board as board_mod
from nba_edge import ui
from nba_edge.picks import THRESHOLDS

DATE = "2021-01-10"


@pytest.fixture
def fake(tmp_path, monkeypatch):
    path = tmp_path / "FAKE.sqlite"
    con = dbmod.connect(path)
    con.execute("INSERT INTO games VALUES ('G1', ?, '2021-01-11T00:00:00Z', 'AAA', 'BBB', 3, NULL, NULL, NULL, 'x')", (DATE,))
    for pid, pts, played in ((1, 22, 1), (2, 3, 1), (3, None, 0)):
        con.execute("INSERT INTO player_games VALUES ('G1', ?, 'AAA', ?, ?, ?, NULL, 'x', 'FAKE')",
                    (pid, None if not played else 30.0, pts, played))
    ms = lambda **kw: {str(t): kw.get(f"t{t}", 0.0) for t in THRESHOLDS}
    row = lambda pid, name, m: {"player_id": pid, "player_name": name, "line": 18.5, "books": 4, "market_p_over": .5,
                                "p_over": .5, "p_under": .5, "prediction": True, "predicted_points": 18.0,
                                "recent_avg_l10": 18.0, "milestones": m, "team": "AAA",
                                "context": {"own_status": "not listed", "last10": [20] * 10}}
    board = {"game_id": "G1", "game_date_us": DATE, "tip_utc": "2021-01-11T00:00:00Z", "matchup": "BBB @ AAA",
             "written_utc": "2021-01-10T23:00:00Z", "model_version": "FAKE",
             "rows": [row(1, "Hit Guy", ms(t10=.95, t15=.85)), row(2, "Miss Guy", ms(t10=.80)),
                      row(3, "Sat Guy", ms(t10=.90))]}
    (tmp_path / DATE).mkdir()
    (tmp_path / DATE / "G1.json").write_text(json.dumps(board), encoding="utf-8")
    con.commit()
    monkeypatch.setattr(ui, "BOARDS", tmp_path)
    monkeypatch.setattr(board_mod, "BOARDS", tmp_path)   # boards_for (shared loader) reads it there

    def ro():                                   # like the app: a new read-only connection per request
        c = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
        c.row_factory = sqlite3.Row
        return c
    monkeypatch.setattr(ui, "db", ro)
    return con


def test_fr17_day_shows_picks_with_results(fake):
    d = ui.api_day(DATE)
    by = {p["player"]: p for p in d["picks"]}
    assert by["Hit Guy"]["mark"] == 15 and by["Hit Guy"]["result"] == {"state": "hit", "points": 22}
    assert by["Hit Guy"]["mode"] == "safe" and by["Hit Guy"]["fair_odds"] == 1.18
    assert by["Miss Guy"]["mode"] == "balanced"
    assert by["Miss Guy"]["result"] == {"state": "miss", "points": 3}
    assert by["Sat Guy"]["result"]["state"] == "void"
    assert d["pick_of_day"] == by["Sat Guy"]["id"] == d["top_of"]["safe"]      # 90% is the most likely
    assert d["top_of"]["balanced"] == by["Miss Guy"]["id"] and d["top_of"]["bold"] is None
    assert d["games"][0]["state"] == "final" and d["games"][0]["has_picks"]


def test_fr17_record_counts_only_settled_picks(fake):
    r = ui.api_record()
    # safe list (85%+, 2 per game): Sat Guy (90%, did not play) and Hit Guy 15+ (85%); balanced: Miss Guy 10+ (80%)
    assert sorted((p["mode"], p["player"]) for p in r["recent"]) == [
        ("balanced", "Miss Guy"), ("safe", "Hit Guy"), ("safe", "Sat Guy")]
    assert r["live"]["n"] == 2 and r["live"]["actual"] == 0.5                   # void left out
    assert {b["level"]: b["n"] for b in r["bands"]} == {"safe": 1, "balanced": 1, "bold": 0}


def test_fr17_server_is_local_only_and_blocks_paths_outside_the_app(fake):
    srv = ThreadingHTTPServer(("127.0.0.1", 0), ui.Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    try:
        assert b"NBA Edge" in urllib.request.urlopen(base + "/").read()
        day = json.loads(urllib.request.urlopen(f"{base}/api/day?date={DATE}").read())
        assert len(day["picks"]) == 3
        for bad in ("/../config.toml", "/%2e%2e/%2e%2e/.env", "/..%5c..%5c.env"):
            with pytest.raises(urllib.error.HTTPError) as e:
                urllib.request.urlopen(base + bad)
            assert e.value.code == 404
    finally:
        srv.shutdown()
    src = (ui.Path(ui.__file__)).read_text(encoding="utf-8")
    assert 'ThreadingHTTPServer(("127.0.0.1", a.port)' in src and "mode=ro" in src
