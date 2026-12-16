"""NFR-02: API keys are never in the repository."""
import subprocess
from pathlib import Path

from nba_edge.config import ROOT, get_secret
from nba_edge.http import redact


def test_nfr02_env_is_gitignored():
    out = subprocess.run(["git", "check-ignore", "-q", ".env"], cwd=ROOT)
    assert out.returncode == 0, ".env must be ignored by git"


def test_nfr02_redact_hides_key_values():
    url = "https://api.example.com/v4/x?apiKey=abc123&regions=us&api_key=zzz"
    safe = redact(url)
    assert "abc123" not in safe and "zzz" not in safe
    assert "regions=us" in safe


def test_nfr02_no_key_values_in_tracked_files():
    keys = [k for k in (get_secret("ODDS_API_KEY"), get_secret("ODDSPAPI_KEY")) if k]
    files = subprocess.run(["git", "ls-files", "--cached", "--others", "--exclude-standard"],
                           cwd=ROOT, capture_output=True, text=True).stdout.split()
    for name in files:
        text = Path(ROOT, name).read_text(encoding="utf-8", errors="ignore")
        for k in keys:
            assert k not in text, f"a key value appears in {name}"
