"""Shared test setup. Keeps FAKE test runs out of the real run log (data/run_log.jsonl)."""
import pytest

from nba_edge import logger


@pytest.fixture(autouse=True)
def _private_run_log(tmp_path, monkeypatch):
    monkeypatch.setitem(logger.CFG["paths"], "run_log", str(tmp_path / "run_log.jsonl"))
