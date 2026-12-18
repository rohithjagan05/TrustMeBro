"""Cloud state for GitHub Actions runs (D2, owner decision 18 Dec 2026).

Each run downloads the working data (database, history, models, boards, picks, caches) from the repository's
"state" release, decrypts it, runs the jobs, then encrypts and uploads it again. The repository is public, so
everything is encrypted with STATE_KEY (Fernet, AES-128 + HMAC), a secret the owner keeps in .env and in the
repository's Actions secrets. Raw downloads (FR-01) are archived, encrypted, to a monthly "raw-YYYY-MM" release
on settle runs. The first state comes from the owner's computer through the "state-seed" branch.

Usage: python -m nba_edge.cloud pull | push [--archive-raw] | seed
"""
from __future__ import annotations

import io
import os
import sys
import tarfile
import time
from datetime import datetime, timezone
from pathlib import Path

import requests

from .config import ROOT, get_secret, load_config

CFG = load_config()
DATA = ROOT / CFG["paths"]["data_dir"]
SKIP = {"backtest", "logs"}                 # not needed by the scheduled jobs; raw is archived separately
API = "https://api.github.com"
KEEP_STATES = 3
SEED_BRANCH = "state-seed"
SEED_FILE = "state.tar.gz.enc"


def _fernet():
    from cryptography.fernet import Fernet
    key = get_secret("STATE_KEY")
    if not key:
        raise SystemExit("STATE_KEY missing: add it to .env and to the repository's Actions secrets")
    return Fernet(key.encode())


def pack(include_raw: bool = True) -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        for p in sorted(DATA.iterdir()):
            if p.name in SKIP or (p.name == "raw" and not include_raw) or p.suffix in (".part", ".tmp"):
                continue
            tar.add(p, arcname=p.name)
    return _fernet().encrypt(buf.getvalue())


def unpack(blob: bytes) -> None:
    raw = _fernet().decrypt(blob)
    DATA.mkdir(parents=True, exist_ok=True)
    with tarfile.open(fileobj=io.BytesIO(raw), mode="r:gz") as tar:
        tar.extractall(DATA, filter="data")


# ---------------------------------------------------------------- GitHub releases (GITHUB_TOKEN in Actions)

def _gh(method: str, url: str, **kw):
    h = {"Authorization": f"Bearer {os.environ['GITHUB_TOKEN']}", "Accept": "application/vnd.github+json",
         "X-GitHub-Api-Version": "2022-11-28", **kw.pop("headers", {})}
    for attempt in range(3):
        r = requests.request(method, url, headers=h, timeout=300, **kw)
        if r.status_code < 500:
            return r
        time.sleep(5 * (attempt + 1))
    return r


def _repo() -> str:
    return os.environ["GITHUB_REPOSITORY"]


def release(tag: str, note: str) -> dict:
    r = _gh("GET", f"{API}/repos/{_repo()}/releases/tags/{tag}")
    if r.status_code == 200:
        return r.json()
    r = _gh("POST", f"{API}/repos/{_repo()}/releases", json={"tag_name": tag, "name": tag, "body": note,
                                                             "prerelease": True})
    r.raise_for_status()
    return r.json()


def assets(rel: dict) -> list[dict]:
    r = _gh("GET", f"{API}/repos/{_repo()}/releases/{rel['id']}/assets", params={"per_page": 100})
    r.raise_for_status()
    return r.json()


def upload(rel: dict, name: str, blob: bytes) -> None:
    url = rel["upload_url"].split("{")[0]
    r = _gh("POST", url, params={"name": name}, data=blob, headers={"Content-Type": "application/octet-stream"})
    r.raise_for_status()


def download(asset: dict) -> bytes:
    r = _gh("GET", asset["url"], headers={"Accept": "application/octet-stream"})
    r.raise_for_status()
    return r.content


# ---------------------------------------------------------------- commands

def pull() -> None:
    rel = release("state", "Encrypted working data of NBA Edge (D2). Not readable without the owner's STATE_KEY.")
    states = sorted((a for a in assets(rel) if a["name"].startswith("state-")), key=lambda a: a["name"])
    if states:
        unpack(download(states[-1]))
        print(f"state restored from {states[-1]['name']}")
        return
    url = f"https://raw.githubusercontent.com/{_repo()}/{SEED_BRANCH}/{SEED_FILE}"
    r = requests.get(url, timeout=300)
    r.raise_for_status()
    unpack(r.content)
    print("state restored from the seed branch (first cloud run)")


def push(archive_raw: bool = False) -> None:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    raw_dir = DATA / "raw"
    if archive_raw and raw_dir.exists() and any(raw_dir.rglob("*")):
        buf = io.BytesIO()
        with tarfile.open(fileobj=buf, mode="w:gz") as tar:
            tar.add(raw_dir, arcname="raw")
        month = stamp[:4] + "-" + stamp[4:6]
        upload(release(f"raw-{month}", "Encrypted raw API responses (FR-01), archived twice a day."),
               f"raw-{stamp}.tar.gz.enc", _fernet().encrypt(buf.getvalue()))
        for p in sorted(raw_dir.rglob("*"), reverse=True):     # archived: start the next day's raw folder empty
            p.unlink() if p.is_file() else p.rmdir()
        print("raw responses archived")
    rel = release("state", "Encrypted working data of NBA Edge (D2). Not readable without the owner's STATE_KEY.")
    upload(rel, f"state-{stamp}.tar.gz.enc", pack())
    old = sorted((a for a in assets(rel) if a["name"].startswith("state-")), key=lambda a: a["name"])[:-KEEP_STATES]
    for a in old:
        _gh("DELETE", f"{API}/repos/{_repo()}/releases/assets/{a['id']}")
    print(f"state saved as state-{stamp}")


def seed(out: Path) -> None:
    """On the owner's computer: write the encrypted first state (raw responses stay on the computer)."""
    out.write_bytes(pack(include_raw=False))
    print(f"{out} ({out.stat().st_size / 1e6:.0f} MB, encrypted)")


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "pull":
        pull()
    elif cmd == "push":
        push(archive_raw="--archive-raw" in sys.argv)
    elif cmd == "seed":
        seed(Path(sys.argv[2]) if len(sys.argv) > 2 else ROOT / SEED_FILE)
    else:
        raise SystemExit(__doc__)
