"""Cloud state for GitHub Actions runs (D2, owner decision 18 Dec 2026).

Each run downloads the working data (database, history, models, boards, picks, caches) from the repository's
"state" release, decrypts it, runs the jobs, then encrypts and uploads it again. The repository is public, so
everything is encrypted with STATE_KEY (Fernet, AES-128 + HMAC), a secret the owner keeps in .env and in the
repository's Actions secrets. Raw downloads (FR-01) are archived, encrypted, to a monthly "raw-YYYY-MM" release
on settle runs. The first state comes from the owner's computer through the "state-seed" branch.

Each run also checks both odds keys with free calls (check-keys) and works out for itself which job groups
are due (groups), so a late or skipped GitHub timer never loses a settle run: GitHub's scheduled runs can be
delayed for hours or dropped (seen 18 Dec 2026: 2 of about 20 ran).

Waking up: GitHub's own timer ran only every 3-4 hours on 18-19 Dec 2026, so each run also works out when the
next job is due (next-due) and the workflow's wait job sleeps until then and starts the next run itself.

Usage: python -m nba_edge.cloud pull | push [--archive-raw] | seed | check-keys | groups [pick|settle] | settled
       | next-due | health [SINCE_UTC]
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
RETRY_MIN = 15                              # pick window already open: try again after this
RUNS = DATA / "cloud_runs.json"             # when the last settle group finished in the cloud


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


# ---------------------------------------------------------------- keys and due groups

def check_keys() -> list[str]:
    """Check both odds keys with calls that cost nothing (The Odds API /sports: 0 credits, measured 18 Dec 2026;
    OddsPapi /account is not counted). Prints GitHub annotations; never prints a key. Returns the problems."""
    checks = [("ODDS_API_KEY", "https://api.the-odds-api.com/v4/sports"),
              ("ODDSPAPI_KEY", CFG["oddspapi"]["base_url"] + "/account")]
    problems = []
    for name, url in checks:
        key = (get_secret(name) or "").strip()
        if not key:
            problems.append(f"{name} is not set")
            continue
        try:
            code = requests.get(url, params={"apiKey": key}, timeout=30).status_code
        except requests.RequestException as exc:
            print(f"::warning::{name}: could not reach the service ({type(exc).__name__}); not checked")
            continue
        if code in (401, 403):
            problems.append(f"{name} was rejected (HTTP {code}). Re-enter it in Settings > Secrets and variables > "
                            "Actions: only the value after '=' in .env, no quotes or spaces")
        else:
            print(f"{name}: accepted (HTTP {code})")
    for p in problems:
        print(f"::error title=Odds key problem::{p}")
    return problems


def settle_slots(now: datetime) -> list[datetime]:
    out = []
    for day in (now.date().toordinal() - 1, now.date().toordinal()):
        d = datetime.fromordinal(day).replace(tzinfo=timezone.utc)
        for hm in CFG["cloud"]["settle_utc"]:
            h, m = map(int, hm.split(":"))
            out.append(d.replace(hour=h, minute=m))
    return sorted(t for t in out if t <= now)


def due_groups(now: datetime, forced: str = "") -> list[str]:
    """Settle when a settle time has passed since the last cloud settle; pick on every run. 'pick' or 'settle'
    forces that group alone (manual runs)."""
    if forced in ("pick", "settle"):
        return [forced]
    import json
    last = json.loads(RUNS.read_text(encoding="utf-8")).get("last_settle_utc") if RUNS.exists() else None
    slots = settle_slots(now)
    due = bool(slots) and (last is None or datetime.fromisoformat(last) < slots[-1])
    return ["settle", "pick"] if due else ["pick"]


def next_due(con, now: datetime) -> datetime:
    """The next moment a run has work: a settle time, a date's early-picks try, or a game's final-pick window
    (aimed 85 minutes before tip-off, inside the 60-90 minute window)."""
    import json
    from datetime import timedelta

    ec, pick_min = CFG["early"], CFG["odds_api"]["pick_window_minutes"]
    soon = now + timedelta(minutes=1)
    times = []
    for day in (0, 1):
        d = datetime.fromordinal(now.date().toordinal() + day).replace(tzinfo=timezone.utc)
        for hm in CFG["cloud"]["settle_utc"]:
            h, m = map(int, hm.split(":"))
            times.append(d.replace(hour=h, minute=m))
    games = con.execute("""SELECT g.game_id, g.game_date_us, g.tip_utc,
                                  EXISTS (SELECT 1 FROM odds_snapshots s WHERE s.game_id = g.game_id
                                          AND s.snapshot_type = 'pick') AS has_pick,
                                  EXISTS (SELECT 1 FROM odds_snapshots s WHERE s.game_id = g.game_id
                                          AND s.snapshot_type IN ('early', 'pick')) AS has_early
                           FROM games g WHERE g.status = 1 AND g.tip_utc > ? AND g.tip_utc <= ?""",
                        (now.isoformat().replace("+00:00", "Z"),
                         (now + timedelta(hours=40)).isoformat().replace("+00:00", "Z"))).fetchall()
    first: dict[str, datetime] = {}
    early_missing: set[str] = set()
    for g in games:
        tip = datetime.fromisoformat(g["tip_utc"].replace("Z", "+00:00"))
        first[g["game_date_us"]] = min(first.get(g["game_date_us"], tip), tip)
        if not g["has_pick"]:
            aim = tip - timedelta(minutes=pick_min - 5)
            if aim >= soon:
                times.append(aim)
            elif tip > now + timedelta(minutes=RETRY_MIN + 10):  # window open and this run just tried: retry later
                times.append(now + timedelta(minutes=RETRY_MIN))
        if not g["has_early"]:
            early_missing.add(g["game_date_us"])
    state_file = DATA / "early_state.json"
    state = json.loads(state_file.read_text(encoding="utf-8")) if state_file.exists() else {}
    for d in early_missing:
        tries = state.get(d, [])
        if len(tries) >= ec["max_tries_per_date"]:
            continue
        t = first[d] - timedelta(hours=ec["hours_before_first_tip"])
        if tries:
            t = max(t, datetime.fromisoformat(tries[-1].replace("Z", "+00:00")) + timedelta(hours=ec["retry_after_hours"]))
        times.append(t)
    future = [t for t in times if t >= soon]
    return min(future) if future else now + timedelta(hours=CFG["cloud"]["max_wait_hours"])


HEALTH = DATA / "health.json"               # last health check, shown on the website


def health(con, now: datetime, since: str | None = None) -> list[str]:
    """Problems a green run can hide (NFR-03): a job raised (it is logged and the others go on, so the run
    stays green; 18 Dec 2026 lost a day of virtual bets that way), a game tipped off without final pick odds,
    a finished game without its result, or no settle run for too long. Writes HEALTH for the website."""
    import json
    from datetime import timedelta

    z = lambda t: t.isoformat().replace("+00:00", "Z")
    problems = []
    log = ROOT / CFG["paths"]["run_log"]
    if since and log.exists():
        seen = set()
        for line in log.read_text(encoding="utf-8").splitlines():
            try:
                r = json.loads(line)
            except ValueError:
                continue
            if r.get("level") == "error" and r.get("utc", "") >= since:
                msg = f"job {r['job']} failed: {r['msg'][:160]}"
                if msg not in seen:
                    seen.add(msg)
                    problems.append(msg)
    for g in con.execute("""SELECT away, home FROM games g WHERE tip_utc > ? AND tip_utc <= ? AND NOT EXISTS
                            (SELECT 1 FROM odds_snapshots s WHERE s.game_id = g.game_id AND s.snapshot_type = 'pick')
                            ORDER BY tip_utc""", (z(now - timedelta(hours=18)), z(now))):
        problems.append(f"{g['away']} at {g['home']} tipped off without final pick odds")
    late = con.execute("SELECT COUNT(*) FROM games WHERE status != 3 AND tip_utc > ? AND tip_utc <= ?",
                       (z(now - timedelta(days=7)), z(now - timedelta(hours=CFG["cloud"]["results_due_hours"])))).fetchone()[0]
    if late:
        problems.append(f"{late} finished game(s) still without results")
    last = json.loads(RUNS.read_text(encoding="utf-8")).get("last_settle_utc") if RUNS.exists() else None
    if last and now - datetime.fromisoformat(last) > timedelta(hours=CFG["cloud"]["settle_due_hours"]):
        problems.append(f"no settle run since {last[:16].replace('T', ' ')} UTC")
    HEALTH.write_text(json.dumps({"checked_utc": z(now), "ok": not problems, "problems": problems}), encoding="utf-8")
    return problems


def mark_settled(now: datetime) -> None:
    import json
    RUNS.write_text(json.dumps({"last_settle_utc": now.isoformat()}), encoding="utf-8")


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "pull":
        pull()
    elif cmd == "push":
        push(archive_raw="--archive-raw" in sys.argv)
    elif cmd == "seed":
        seed(Path(sys.argv[2]) if len(sys.argv) > 2 else ROOT / SEED_FILE)
    elif cmd == "check-keys":
        check_keys()
    elif cmd == "groups":
        print(" ".join(due_groups(datetime.now(timezone.utc), sys.argv[2] if len(sys.argv) > 2 else "")))
    elif cmd == "next-due":
        from datetime import timedelta

        from .db import connect
        now = datetime.now(timezone.utc)
        due = min(next_due(connect(), now), now + timedelta(hours=CFG["cloud"]["max_wait_hours"]))
        print(due.strftime("%Y-%m-%dT%H:%M:%SZ"))
    elif cmd == "health":                   # health [SINCE_UTC]: exit 1 when there is a problem
        from .db import connect
        found = health(connect(), datetime.now(timezone.utc), sys.argv[2] if len(sys.argv) > 2 else None)
        for p in found:
            print(f"::error title=Health::{p}")
        print("healthy" if not found else f"{len(found)} problem(s)")
        sys.exit(1 if found else 0)
    elif cmd == "settled":
        mark_settled(datetime.now(timezone.utc))
    else:
        raise SystemExit(__doc__)
