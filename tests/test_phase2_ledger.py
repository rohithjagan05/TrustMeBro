"""Phase 2 ledger, portfolio and report tests (FR-08 caps, FR-10, FR-11, FR-12, FR-13, NFR-01).

Everything here is FAKE and lives in an in-memory database; nothing touches the real ledger.
"""
import sqlite3

import pytest

from nba_edge import db as dbmod
from nba_edge import ledger as L
from nba_edge import portfolios as P
from nba_edge import report as R

TIP = "2026-12-17T00:00:00Z"
BEFORE = "2026-12-16T23:00:00Z"


def fake_db():
    con = dbmod.connect(":memory:")
    con.execute("INSERT INTO games VALUES ('FAKEG','2026-12-16',?,'BOS','WAS',1,NULL,NULL,NULL,?)", (TIP, BEFORE))
    return con


def add_snap(con, player_id, name, book, line, over, under, kind="pick"):
    cur = con.execute("""INSERT INTO odds_snapshots (source, snapshot_type, game_id, bookmaker, market,
                         player_name_raw, player_id, line, over_price, under_price, price_time_utc, fetched_utc,
                         raw_path, raw_sha256) VALUES ('odds_api', ?, 'FAKEG', ?, 'player_points', ?, ?, ?, ?, ?,
                         ?, ?, 'FAKE.json', '0')""", (kind, book, name, player_id, line, over, under, BEFORE, BEFORE))
    return cur.lastrowid


def fake_pick(con, snapshot_id, **kw):
    p = dict(portfolio="random", game_id="FAKEG", game_date_us="2026-12-16", player_id=1, player_name="Fake One",
             side="Over", line=20.5, bookmaker="fakebook", price=2.0, stake=5.0, prob=0.5, ev=0.0,
             snapshot_id=snapshot_id, tip_utc=TIP, reason="FAKE test pick", model_version="none (test)")
    p.update(kw)
    return p


# ---------------------------------------------------------------- FR-10 locking

def test_fr10_late_pick_is_rejected():
    con = fake_db(); L.open_bankroll(con, "random", BEFORE)
    sid = add_snap(con, 1, "Fake One", "fakebook", 20.5, 2.0, 1.8)
    with pytest.raises(L.LateError):
        L.lock_pick(con, fake_pick(con, sid), now_utc=TIP)                    # at tip-off is too late
    with pytest.raises(L.LateError):
        L.lock_pick(con, fake_pick(con, sid), now_utc="2026-12-17T00:05:00Z")
    assert con.execute("SELECT COUNT(*) FROM picks").fetchone()[0] == 0


def test_fr10_picks_never_use_backfill_or_closing_prices():
    con = fake_db(); L.open_bankroll(con, "random", BEFORE)
    for kind in ("backfill", "closing"):
        sid = add_snap(con, 1, "Fake One", "fakebook", 20.5, 2.0, 1.8, kind=kind)
        with pytest.raises(ValueError):
            L.lock_pick(con, fake_pick(con, sid), now_utc=BEFORE)


def test_fr10_edits_are_refused_and_detectable():
    con = fake_db(); L.open_bankroll(con, "random", BEFORE)
    sid = add_snap(con, 1, "Fake One", "fakebook", 20.5, 2.0, 1.8)
    L.lock_pick(con, fake_pick(con, sid), now_utc=BEFORE)
    assert L.verify(con) == []
    with pytest.raises(sqlite3.IntegrityError):
        con.execute("UPDATE picks SET price = 3.0")
    with pytest.raises(sqlite3.IntegrityError):
        con.execute("DELETE FROM ledger")
    # Someone removes the guard and edits a row: the hash chain shows it.
    con.execute("DROP TRIGGER picks_no_update")
    con.execute("UPDATE picks SET price = 3.0")
    assert any("contents changed" in p for p in L.verify(con))


# ---------------------------------------------------------------- FR-11 settlement

@pytest.mark.parametrize("side, line, points, played, result", [
    ("Over", 20.5, 25, True, "win"), ("Over", 20.5, 18, True, "loss"),
    ("Under", 20.5, 18, True, "win"), ("Under", 20.5, 25, True, "loss"),
    ("Over", 20.0, 20, True, "push"), ("Under", 20.0, 20, True, "push"),
    ("Over", 20.5, None, False, "void"),       # no box-score row (inactive)
    ("Under", 20.5, 0, False, "void"),         # 0 minutes
])
def test_fr11_outcomes(side, line, points, played, result):
    assert L.outcome(side, line, points, played) == result


def test_fr11_ledger_balance_equals_sum_of_entries_and_no_double_settlement():
    con = fake_db(); L.open_bankroll(con, "random", BEFORE)
    results = [(25, True), (18, True), (None, False), (20, True)]
    for i, (pts, played) in enumerate(results):
        sid = add_snap(con, 10 + i, f"Fake {i}", "fakebook", 20.0 if i == 3 else 20.5, 2.0, 1.8)
        L.lock_pick(con, fake_pick(con, sid, player_id=10 + i, player_name=f"Fake {i}",
                                   line=20.0 if i == 3 else 20.5), now_utc=BEFORE)
    for p, (pts, played) in zip(con.execute("SELECT * FROM picks ORDER BY pick_id").fetchall(), results):
        L.settle_pick(con, p, pts, played, "2026-12-17T03:00:00Z")
    # 500 - 4 x 5 staked + 10 (win) + 0 (loss) + 5 (void) + 5 (push) = 500
    total = con.execute("SELECT SUM(amount) FROM ledger WHERE portfolio = 'random'").fetchone()[0]
    assert L.balance(con, "random") == pytest.approx(total) == pytest.approx(500.0)
    with pytest.raises(ValueError):
        L.settle_pick(con, con.execute("SELECT * FROM picks LIMIT 1").fetchone(), 25, True, "2026-12-17T03:00:00Z")
    assert L.verify(con) == []


# ---------------------------------------------------------------- FR-13, FR-08 caps, NFR-01

def market_setup(con):
    """Player 1: three books agree (fair 0.5) but fakeC pays 2.25 on the Over -> EV +12.5%.
    Player 2: no edge. Player 3: only two books."""
    for book, o, u in (("fakeA", 1.91, 1.91), ("fakeB", 1.91, 1.91), ("fakeC", 2.25, 1.65)):
        add_snap(con, 1, "Fake One", book, 20.5, o, u)
    add_snap(con, 1, "Fake One", "fakeC", 22.5, 2.9, 1.4)          # alternate ladder line, not the main line
    for book in ("fakeA", "fakeB", "fakeC"):
        add_snap(con, 2, "Fake Two", book, 10.5, 1.87, 1.87)
    for book in ("fakeA", "fakeB"):
        add_snap(con, 3, "Fake Three", book, 5.5, 1.87, 1.87)


def test_fr13_both_portfolios_logged_the_same_way_with_caps(monkeypatch, tmp_path):
    monkeypatch.setitem(P.CFG["paths"], "data_dir", str(tmp_path))
    con = fake_db(); market_setup(con)
    game = con.execute("SELECT * FROM games").fetchone()
    res = P.decide_game(con, game, BEFORE)
    mo = [p for p in con.execute("SELECT * FROM picks WHERE portfolio = 'market_only'")]
    assert len(mo) == 1
    p = mo[0]
    assert (p["player_id"], p["side"], p["line"], p["bookmaker"], p["price"]) == (1, "Over", 20.5, "fakeC", 2.25)
    assert p["stake"] <= 0.03 * 500 + 1e-9                         # FR-08 per-bet cap
    assert {r["reason"].split(" (")[0] for r in res["rejected_players"]} == {"only 2 book(s) at the consensus line"}
    rnd = con.execute("SELECT * FROM picks WHERE portfolio = 'random'").fetchall()
    assert all(r["stake"] == 5.0 for r in rnd) and len(rnd) == len({r["player_id"] for r in rnd})
    cols = lambda pf: {k for k in con.execute("SELECT * FROM picks WHERE portfolio = ?", (pf,)).fetchone().keys()}
    if rnd:
        assert cols("market_only") == cols("random")
    for r in [*mo, *rnd]:                                           # NFR-01
        assert r["code_version"] and r["model_version"] and r["config_hash"]
    assert (tmp_path / "decisions" / "2026-12-16" / "FAKEG.json").exists()


def test_fr13_random_slots_are_reproducible_and_total_five():
    ids = ["FAKE1", "FAKE2", "FAKE3"]
    a, b = P.random_slots("2026-12-16", ids), P.random_slots("2026-12-16", ids)
    assert a == b and sum(a.values()) == 5


def test_fr08_zero_bets_is_allowed(monkeypatch, tmp_path):
    monkeypatch.setitem(P.CFG["paths"], "data_dir", str(tmp_path))
    con = fake_db()
    for book in ("fakeA", "fakeB", "fakeC"):
        add_snap(con, 2, "Fake Two", book, 10.5, 1.87, 1.87)
    P.decide_game(con, con.execute("SELECT * FROM games").fetchone(), BEFORE)
    assert con.execute("SELECT COUNT(*) FROM picks WHERE portfolio = 'market_only'").fetchone()[0] == 0
    assert L.balance(con, "market_only") == 500.0


# ---------------------------------------------------------------- FR-12 report

def test_fr12_report_contains_every_daily_output_item(monkeypatch, tmp_path):
    monkeypatch.setitem(P.CFG["paths"], "data_dir", str(tmp_path))
    monkeypatch.setitem(R.CFG["paths"], "data_dir", str(tmp_path))
    monkeypatch.setitem(R.CFG["paths"], "run_log", str(tmp_path / "run_log.jsonl"))
    con = fake_db(); market_setup(con)
    P.decide_game(con, con.execute("SELECT * FROM games").fetchone(), BEFORE)
    text = R.build(con, "2026-12-16")
    for item in ["### Selected bets", "| Odds | Prob | EV | Stake |", "### Rejected candidates",
                 "unspent bankroll", "Expected return", "Chance of a losing day", "Worst case",
                 "P/L", "Mean CLV", "## Calibration", "Ledger hash chain: intact"]:
        assert item in text, item
    assert "EV below 3%" in text and "too few books at the consensus line" in text


def test_fr12_day_risk_hand_worked():
    bets = [{"stake": 10.0, "price": 2.0, "prob": 0.5, "ev": 0.0}]
    exp, p_lose, worst = R.day_risk(bets, seed=1)
    assert exp == 0.0 and worst == -10.0 and abs(p_lose - 0.5) < 0.02


# ---------------------------------------------------------------- NFR-03 stale odds mean no bet

def test_nfr03_stale_pick_odds_mean_no_bet(monkeypatch, tmp_path):
    from datetime import datetime, timezone
    from nba_edge import logger as lg
    monkeypatch.setitem(lg.CFG["paths"], "data_dir", str(tmp_path))
    monkeypatch.setitem(lg.CFG["paths"], "run_log", str(tmp_path / "run_log.jsonl"))
    monkeypatch.setitem(P.CFG["paths"], "data_dir", str(tmp_path))
    con = fake_db(); market_setup(con)                 # snapshots fetched at 23:00
    lg.job_decide(con, now=datetime(2026, 12, 16, 23, 45, tzinfo=timezone.utc))   # 45 min old
    assert con.execute("SELECT COUNT(*) FROM picks").fetchone()[0] == 0
    assert "NFR-03" in (tmp_path / "run_log.jsonl").read_text()
    lg.job_decide(con, now=datetime(2026, 12, 16, 23, 10, tzinfo=timezone.utc))   # 10 min old: decides
    assert con.execute("SELECT COUNT(*) FROM picks WHERE portfolio = 'market_only'").fetchone()[0] == 1
