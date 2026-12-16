"""Phase 0 setup checks for config.toml (NFR-04 quota settings present)."""
from nba_edge.config import load_config


def test_nfr04_quota_limits_configured():
    cfg = load_config()
    assert cfg["odds_api"]["monthly_credits"] == 500
    assert cfg["oddspapi"]["monthly_requests"] == 250


def test_times_stored_in_utc_shown_in_ist():
    cfg = load_config()
    assert cfg["time"]["store_tz"] == "UTC"
    assert cfg["time"]["display_tz"] == "Asia/Kolkata"
