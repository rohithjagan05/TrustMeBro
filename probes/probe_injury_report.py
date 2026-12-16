"""Phase 0 probe (FR-02, NFR-04): fetch and parse the official NBA injury report PDF."""
import io
import re
import sys

import pdfplumber
import requests

sys.path.insert(0, "src")
from nba_edge.config import ROOT, load_config  # noqa: E402
from nba_edge.http import utc_now  # noqa: E402

PAGE = "https://official.nba.com/nba-injury-report-2026-27-season/"
H = {"User-Agent": "Mozilla/5.0"}

html = requests.get(PAGE, headers=H, timeout=30).text
from datetime import datetime


def report_time(link):  # e.g. Injury-Report_2026-12-16_01_15PM.pdf (US Eastern time)
    stamp = link.rsplit("Injury-Report_", 1)[1][:-4]
    return datetime.strptime(stamp, "%Y-%m-%d_%I_%M%p")


links = sorted(set(re.findall(r"https?://[^\"' ]+Injury-Report[^\"' ]+\.pdf", html)), key=report_time)
print(f"{len(links)} report links on the season page; oldest {links[0].rsplit('/', 1)[1]}, "
      f"newest {links[-1].rsplit('/', 1)[1]}")

url = links[-1]
pdf_bytes = requests.get(url, headers=H, timeout=60).content
raw_dir = ROOT / load_config()["paths"]["raw_dir"] / "injury_report"
raw_dir.mkdir(parents=True, exist_ok=True)
out = raw_dir / f"{utc_now():%Y%m%dT%H%M%SZ}_{url.rsplit('/', 1)[1]}"
out.write_bytes(pdf_bytes)

with pdfplumber.open(io.BytesIO(pdf_bytes)) as pdf:
    text = "\n".join(p.extract_text() or "" for p in pdf.pages)
    print(f"{url.rsplit('/', 1)[1]}: {len(pdf.pages)} pages, {len(pdf_bytes)} bytes -> {out}")
lines = [l for l in text.splitlines() if l.strip()]
print("first lines:\n  " + "\n  ".join(lines[:14]))
statuses = {s: text.count(s) for s in ["Out", "Questionable", "Doubtful", "Probable", "Available"]}
print("status word counts:", statuses)

# Is an older report still downloadable by its URL pattern?
for old in ["Injury-Report_2026-11-01_05_00PM.pdf", "Injury-Report_2025-12-15_05_00PM.pdf"]:
    r = requests.get(f"https://ak-static.cms.nba.com/referee/injury/{old}", headers=H, timeout=30)
    print(f"older report {old}: HTTP {r.status_code}, {len(r.content)} bytes, "
          f"pdf={r.content[:4] == b'%PDF'}")
