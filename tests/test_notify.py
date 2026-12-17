"""Daily phone message (owner decision 17 Dec 2026). FAKE data; no real message is sent."""
import json

import pytest
import requests

from nba_edge import db as dbmod
from nba_edge import board as board_mod
from nba_edge import notify as N
from nba_edge.picks import THRESHOLDS


def board(gid, tip):
    m = {str(t): max(0.0, 0.99 - 0.03 * (t - 10)) if t >= 10 else 0.99 for t in THRESHOLDS}
    return {"game_id": gid, "matchup": "BBB @ AAA", "tip_utc": tip, "rows": [
        {"player_id": 1, "player_name": "Fake One", "line": 18.5, "books": 4, "market_p_over": .5, "p_over": .5,
         "prediction": True, "predicted_points": 18.0, "milestones": m, "context": {"own_status": "not listed"}}]}


@pytest.fixture
def env(tmp_path, monkeypatch):
    con = dbmod.connect(":memory:")
    for gid, tip in (("G1", "2021-01-11T00:00:00Z"), ("G2", "2021-01-11T03:00:00Z")):
        con.execute("INSERT INTO games VALUES (?, '2021-01-10', ?, 'AAA', 'BBB', 1, NULL, NULL, NULL, 'x')", (gid, tip))
    (tmp_path / "2021-01-10").mkdir()
    (tmp_path / "2021-01-10" / "G1.json").write_text(json.dumps(board("G1", "2021-01-11T00:00:00Z")), encoding="utf-8")
    monkeypatch.setattr(N, "BOARDS", tmp_path)
    monkeypatch.setattr(board_mod, "BOARDS", tmp_path)
    monkeypatch.setattr(N, "SENT", tmp_path / "notified.json")
    keys = {"TELEGRAM_BOT_TOKEN": "FAKE-TOKEN-123", "TELEGRAM_CHAT_ID": "42"}
    monkeypatch.setattr(N, "get_secret", keys.get)
    sent = []

    class R:
        status_code, text = 200, "{}"
    monkeypatch.setattr(N.requests, "post", lambda url, data, timeout: sent.append((url, data)) or R())
    return con, sent, tmp_path


def test_notify_waits_for_the_whole_day_then_sends_once(env):
    from datetime import datetime, timezone
    con, sent, tmp = env
    N.job_notify(con, datetime(2021, 1, 11, 1, 0, tzinfo=timezone.utc))     # G2 not boarded, not tipped
    assert sent == []
    (tmp / "2021-01-10" / "G2.json").write_text(json.dumps(board("G2", "2021-01-11T03:00:00Z")), encoding="utf-8")
    N.job_notify(con, datetime(2021, 1, 11, 2, 0, tzinfo=timezone.utc))
    N.job_notify(con, datetime(2021, 1, 11, 2, 30, tzinfo=timezone.utc))    # already sent: not again
    assert len(sent) == 1
    text = sent[0][1]["text"]
    assert "SAFE" in text and "BALANCED" in text and "BOLD" in text and "Fake One" in text and "fair odds" in text
    assert "FAKE-TOKEN-123" not in text


def test_notify_never_leaks_the_token_in_errors(env, monkeypatch):
    def boom(url, data, timeout):
        raise requests.ConnectionError(f"failed to reach {url}")
    monkeypatch.setattr(N.requests, "post", boom)
    with pytest.raises(RuntimeError) as e:
        N._send("hi")
    assert "FAKE-TOKEN-123" not in str(e.value) and "<token>" in str(e.value)


def test_notify_is_silent_without_keys(env, monkeypatch):
    con, sent, _ = env
    monkeypatch.setattr(N, "get_secret", lambda k: None)
    N.job_notify(con)
    assert sent == []
