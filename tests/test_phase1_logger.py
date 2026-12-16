"""Phase 1 data logger tests (FR-01, FR-02, NFR-03, NFR-04).

Fixtures named FAKE_* are invented for tests and never touch the real database.
The injury PDF fixture is a REAL public report, copied unchanged.
"""
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

import pytest

from nba_edge import db as dbmod
from nba_edge import logger as lg
from nba_edge.injuries import parse_pdf, player_rows, report_time_from_url
from nba_edge.names import Matcher, name_key

FIX = Path(__file__).parent / "fixtures"

# ---------------------------------------------------------------- FR-02 name matching

FAKE_PLAYERS = [(1, "Paolo Banchero", "ORL"), (2, "Ernest Udeh Jr.", "ORL"), (3, "Nae'Qwan Tomlin", "CLE"),
                (4, "Sergio de Larrea", "NOP"), (5, "Jalen Williams", "OKC"), (6, "Jalen Williams", "PHX")]


@pytest.mark.parametrize("raw, key", [
    ("Banchero, Paolo", "paolo banchero"), ("Banchero,Paolo", "paolo banchero"),
    ("Udeh Jr., Ernest", "ernest udeh"), ("Tomlin, Nae'Qwan", "naeqwan tomlin"),
    ("de Larrea, Sergio", "sergio de larrea"), ("Nikola Jokić", "nikola jokic"), ("P.J. Washington", "pj washington"),
])
def test_fr02_name_key_normalises_source_formats(raw, key):
    assert name_key(raw) == key


def test_fr02_match_formats_from_all_sources_to_one_id():
    m = Matcher(FAKE_PLAYERS, aliases={})
    assert m.match("Paolo Banchero")[0] == 1          # The Odds API
    assert m.match("Banchero, Paolo")[0] == 1         # OddsPapi / injury report
    assert m.match("Udeh Jr., Ernest")[0] == 2


def test_fr02_ambiguous_name_needs_team_and_is_never_guessed():
    m = Matcher(FAKE_PLAYERS, aliases={})
    assert m.match("Jalen Williams", ("OKC", "LAL"))[0] == 5
    pid, how = m.match("Jalen Williams")
    assert pid is None and how.startswith("ambiguous")


def test_fr02_unknown_name_stays_unmatched_and_alias_overrides():
    m = Matcher(FAKE_PLAYERS, aliases={})
    assert m.match("Nobody, Fake")[0] is None
    m2 = Matcher(FAKE_PLAYERS, aliases={name_key("Paolo B."): 1})
    assert m2.match("Paolo B.") == (1, "alias")


# ---------------------------------------------------------------- FR-02 injury report parsing (REAL fixture)

def test_fr02_injury_report_parses_every_status_row():
    pdf = (FIX / "REAL_Injury-Report_2026-12-16_02_00PM.pdf").read_bytes()
    players, other = player_rows(parse_pdf(pdf))
    assert len(players) == 129                         # = status words in the PDF's status column
    assert all(p["player"] and p["matchup"] and p["team"] and p["game_date"] for p in players)
    banchero = next(p for p in players if p["player"] == "Banchero, Paolo")
    assert banchero["status"] == "Out" and banchero["matchup"] == "CLE@ORL"
    assert banchero["reason"] == "Injury/Illness - Right High Ankle Sprain"   # wrapped text re-joined
    # rows at the top of a page with no header (page 9) are kept, under the right matchup
    assert {(o["matchup"], o["team"]) for o in other} >= {("POR@IND", "Portland Trail Blazers"),
                                                           ("POR@IND", "Indiana Pacers")}


def test_fr02_injury_report_time_is_eastern_and_stored_as_utc():
    t = report_time_from_url("https://x/Injury-Report_2026-12-16_02_00PM.pdf")
    assert lg.iso(t) == "2026-12-16T19:00:00Z"


# ---------------------------------------------------------------- FR-01 odds snapshots

FAKE_EVENT_ODDS = {"bookmakers": [{"key": "fakebook", "markets": [{
    "key": "player_points", "last_update": "2026-12-16T19:00:00Z", "outcomes": [
        {"name": "Over", "description": "Fake Player", "point": 20.5, "price": 1.9},
        {"name": "Under", "description": "Fake Player", "point": 20.5, "price": 1.9},
        {"name": "Over", "description": "One Side", "point": 10.5, "price": 1.8}]}]}]}


def test_fr01_event_odds_keep_only_complete_over_under_pairs():
    rows = lg.parse_event_odds(FAKE_EVENT_ODDS, "player_points")
    assert rows == [{"bookmaker": "fakebook", "player": "Fake Player", "line": 20.5, "over": 1.9,
                     "under": 1.9, "price_time": "2026-12-16T19:00:00Z"}]


def test_fr01_table_rejects_rows_missing_a_field():
    con = dbmod.connect(":memory:")
    con.execute("INSERT INTO games VALUES ('FAKE1','2026-12-16','2026-12-17T00:00:00Z','AAA','BBB',1,"
                "NULL,NULL,NULL,'2026-12-16T00:00:00Z')")
    base = dict(source="odds_api", snapshot_type="pick", game_id="FAKE1", bookmaker="fakebook",
                market="player_points", player_name_raw="Fake Player", line=20.5, over_price=1.9,
                under_price=1.9, price_time_utc="2026-12-16T19:00:00Z", fetched_utc="2026-12-16T19:01:00Z",
                raw_path="FAKE.json", raw_sha256="0" * 64)
    sql = f"INSERT INTO odds_snapshots ({','.join(base)}) VALUES ({','.join('?' * len(base))})"
    con.execute(sql, list(base.values()))
    for field in ["bookmaker", "line", "over_price", "under_price", "fetched_utc", "raw_path"]:
        with pytest.raises(sqlite3.IntegrityError):
            con.execute(sql, list({**base, field: None}.values()))


# ---------------------------------------------------------------- FR-01/FR-02 closing lines stop at tip-off

FAKE_MARKETS = {"900": {"handicap": 20.5, "outcomes": [{"outcomeId": 900, "outcomeName": "Over"},
                                                       {"outcomeId": 901, "outcomeName": "Under"}]}}


def _p(t, price, active=True):
    return {"createdAt": t, "price": price, "active": active}


FAKE_HIST = {"bookmakers": {"fakebook": {"markets": {"900": {"outcomes": {
    "900": {"players": {"77": [_p("2026-12-16T23:00:00Z", 1.9), _p("2026-12-17T00:30:00Z", 3.0)],
                        "88": [_p("2026-12-16T23:00:00Z", 1.8)]}},
    "901": {"players": {"77": [_p("2026-12-16T23:00:00Z", 1.9), _p("2026-12-16T23:50:00Z", 1.85)],
                        "88": [_p("2026-12-16T23:00:00Z", 2.0, active=False)]}}}}}}}}


def test_fr02_closing_lines_ignore_in_game_prices_and_suspended_sides():
    tip = datetime(2026, 12, 17, 0, 0, tzinfo=timezone.utc)
    rows = lg.closing_lines(FAKE_HIST, FAKE_MARKETS, tip)
    assert len(rows) == 1                               # player 88's Under was suspended at close
    r = rows[0]
    assert (r["player_id"], r["over"], r["under"]) == ("77", 1.9, 1.85)   # 3.0 came after tip-off
    assert r["price_time"] == "2026-12-16T23:50:00Z"


def test_fr02_minutes_parsing_marks_did_not_play():
    assert lg.minutes_value("") is None and lg.minutes_value("  ") is None
    assert lg.minutes_value("24:30") == pytest.approx(24.5)


# ---------------------------------------------------------------- NFR-04 / NFR-03 quota guard

class FakeResp:
    def __init__(self, body, used):
        self.status_code, self._b, self.headers = 200, body, {"x-requests-used": str(used)}

    def json(self):
        return self._b


def test_nfr04_pick_odds_stops_at_monthly_budget(monkeypatch, tmp_path):
    con = dbmod.connect(":memory:")
    con.execute("INSERT INTO games VALUES ('FAKE2','2026-12-16','2026-12-17T00:30:00Z','BOS','WAS',1,"
                "NULL,NULL,NULL,'2026-12-16T00:00:00Z')")
    calls = []

    def fake_get(source, url, params, key_param, key, timeout=30):
        calls.append(url)
        ev = [{"id": "FAKE_EV", "home_team": "Boston Celtics", "away_team": "Washington Wizards",
               "commence_time": "2026-12-17T00:30:00Z"}]
        return FakeResp(ev, lg.CFG["odds_api"]["monthly_budget"])   # budget already used up

    monkeypatch.setattr(lg, "get", fake_get)
    monkeypatch.setattr(lg, "get_secret", lambda k: "FAKE_KEY")
    monkeypatch.setitem(lg.CFG["paths"], "run_log", str(tmp_path / "run_log.jsonl"))
    lg.job_pick_odds(con, window_min=90, now=datetime(2026, 12, 16, 23, 30, tzinfo=timezone.utc))
    assert len(calls) == 1 and calls[0].endswith("/events")          # only the free call was made
    assert "budget" in (tmp_path / "run_log.jsonl").read_text()        # the gap has a logged reason
    assert con.execute("SELECT COUNT(*) FROM odds_snapshots").fetchone()[0] == 0


# ---------------------------------------------------------------- fallback: backfill when the PC was off

# Prices at 22:30 (before the 23:00 backfill cut-off) and 23:40 (after it, before tip-off).
FAKE_HIST_BACKFILL = {"bookmakers": {"fakebook": {"markets": {"900": {"outcomes": {
    "900": {"players": {"77": [_p("2026-12-16T22:30:00Z", 1.95), _p("2026-12-16T23:40:00Z", 1.90)]}},
    "901": {"players": {"77": [_p("2026-12-16T22:30:00Z", 1.85), _p("2026-12-16T23:40:00Z", 1.90)]}}}}}}}}


class FakeOddsPapi:
    key = "FAKE_KEY"

    def __init__(self):
        self.calls = []

    def call(self, path, params):
        self.calls.append(path)
        body = {"fixtures": [{"fixtureId": "FAKE_FX", "participant1Name": "Boston Celtics",
                              "participant2Name": "Washington Wizards", "startTime": "2026-12-17T00:00:00Z",
                              "trueStartTime": "2026-12-17T00:00:00Z"}],
                "historical-odds": FAKE_HIST_BACKFILL,
                "account": {"subscriptions": [{"request_count": 1, "request_limit": 250}]}}[path]
        return FakeResp(body, 0)

    def cached(self, path, params, name, max_age_days):
        if name == "markets":
            return [{**FAKE_MARKETS["900"], "marketId": 900, "marketType": "playertotals-points", "period": "result"}]
        return {"participants": {"1": {"players": [{"playerId": 77, "playerName": "Player, Fake"}]}}}


def _closing_setup(monkeypatch, tmp_path, with_pick):
    con = dbmod.connect(":memory:")
    con.execute("INSERT INTO games VALUES ('FAKE3','2026-12-16','2026-12-17T00:00:00Z','BOS','WAS',3,"
                "NULL,NULL,NULL,'2026-12-16T00:00:00Z')")
    if with_pick:
        con.execute("""INSERT INTO odds_snapshots (source, snapshot_type, game_id, bookmaker, market, player_name_raw,
                       line, over_price, under_price, price_time_utc, fetched_utc, raw_path, raw_sha256)
                       VALUES ('odds_api','pick','FAKE3','fakebook','player_points','Fake Player',20.5,1.9,1.9,
                       '2026-12-16T23:00:00Z','2026-12-16T23:00:00Z','FAKE.json','0')""")
    api = FakeOddsPapi()
    monkeypatch.setattr(lg, "OddsPapi", lambda: api)
    monkeypatch.setattr(lg, "save_raw", lambda *a, **k: tmp_path / "FAKE_raw.json.gz")
    monkeypatch.setattr(lg, "sha256", lambda p: "0" * 64)
    monkeypatch.setattr(lg, "rel", lambda p: "FAKE_raw.json.gz")
    monkeypatch.setitem(lg.CFG["paths"], "run_log", str(tmp_path / "run_log.jsonl"))
    return con


def _counts(con):
    return dict(con.execute("SELECT snapshot_type, COUNT(*) FROM odds_snapshots GROUP BY 1").fetchall())


def test_nfr03_backfill_only_when_pick_missing_and_closing_stored_once(monkeypatch, tmp_path):
    now = datetime(2026, 12, 17, 6, 0, tzinfo=timezone.utc)
    con = _closing_setup(monkeypatch, tmp_path, with_pick=False)
    lg.job_closing(con, now=now)
    first = _counts(con)
    assert first["closing"] == 1 and first["backfill"] == 1
    lg.job_closing(con, now=now)                       # second run must not duplicate anything
    assert _counts(con) == first
    back = con.execute("SELECT * FROM odds_snapshots WHERE snapshot_type = 'backfill'").fetchone()
    assert back["price_time_utc"] == "2026-12-16T22:30:00Z"   # only prices from 60+ min before tip-off
    assert (back["over_price"], back["under_price"]) == (1.95, 1.85)
    close = con.execute("SELECT * FROM odds_snapshots WHERE snapshot_type = 'closing'").fetchone()
    assert (close["over_price"], close["under_price"]) == (1.90, 1.90)
    assert "no pick-time snapshot" in (tmp_path / "run_log.jsonl").read_text()


def test_nfr03_no_backfill_when_pick_snapshot_exists(monkeypatch, tmp_path):
    con = _closing_setup(monkeypatch, tmp_path, with_pick=True)
    lg.job_closing(con, now=datetime(2026, 12, 17, 6, 0, tzinfo=timezone.utc))
    assert _counts(con) == {"pick": 1, "closing": 1}
