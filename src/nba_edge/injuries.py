"""Parse the official NBA injury report PDF into rows (FR-02).

The PDF has columns Game Date, Game Time, Matchup, Team, Player Name, Current Status,
Reason. Blank cells repeat the value above. Long reasons wrap above and below the
player's line, so reason-only lines are attached to the nearest player line.
"""
from __future__ import annotations

import io
import re
from datetime import datetime
from zoneinfo import ZoneInfo

import pdfplumber

ET = ZoneInfo("America/New_York")
COLUMNS = [("game_date", "Game"), ("game_time", "Game"), ("matchup", "Matchup"), ("team", "Team"),
           ("player", "Player"), ("status", "Current"), ("reason", "Reason")]
STATUSES = {"Out", "Questionable", "Doubtful", "Probable", "Available"}


def report_time_from_url(url: str) -> datetime:
    """Injury-Report_2026-12-16_02_00PM.pdf -> aware datetime in ET."""
    stamp = re.search(r"Injury-Report_(\d{4}-\d{2}-\d{2}_\d{2}_\d{2}[AP]M)\.pdf", url).group(1)
    return datetime.strptime(stamp, "%Y-%m-%d_%I_%M%p").replace(tzinfo=ET)


def _column_starts(words) -> list[tuple[str, float]] | None:
    header = [w for w in words if w["text"] in {"Game", "Matchup", "Team", "Player", "Current", "Reason"}]
    if not header:
        return None
    top = min(w["top"] for w in header if w["text"] == "Matchup") if any(
        w["text"] == "Matchup" for w in header) else None
    if top is None:
        return None
    row = sorted((w for w in header if abs(w["top"] - top) < 3), key=lambda w: w["x0"])
    if [w["text"] for w in row] != [c[1] for c in COLUMNS]:
        return None
    return [(name, w["x0"]) for (name, _), w in zip(COLUMNS, row)], top


def _lines(words, header_top):
    lines: list[list[dict]] = []
    for w in sorted(words, key=lambda w: (w["top"], w["x0"])):
        if w["top"] <= header_top + 3:
            continue
        if lines and abs(lines[-1][0]["top"] - w["top"]) < 2.5:
            lines[-1].append(w)
        else:
            lines.append([w])
    return lines


def parse_pdf(pdf_bytes: bytes) -> list[dict]:
    rows: list[dict] = []
    carry = {"game_date": None, "game_time": None, "matchup": None, "team": None}
    with pdfplumber.open(io.BytesIO(pdf_bytes)) as pdf:
        starts = None
        for page in pdf.pages:
            words = page.extract_words(x_tolerance=1.5)
            found = _column_starts(words)
            header_top = -1.0                      # pages without a header keep every line
            if found:
                starts, header_top = found
            if not starts:
                raise ValueError("injury report header not found")
            anchors: list[dict] = []
            loose: list[tuple[float, str]] = []
            for line in _lines(words, header_top):
                cells: dict[str, list[str]] = {}
                for w in line:
                    col = [n for n, x in starts if w["x0"] >= x - 4]
                    cells.setdefault(col[-1] if col else starts[0][0], []).append(w["text"])
                text = {k: " ".join(v) for k, v in cells.items()}
                joined = " ".join(w["text"] for w in line)
                if re.match(r"^Page \d+ of \d+$", joined) or joined.startswith("Injury Report:"):
                    continue
                if set(text) == {"reason"}:
                    loose.append((line[0]["top"], text["reason"]))
                    continue
                for k in carry:
                    if text.get(k):
                        carry[k] = text[k]
                row = {**carry, "player": text.get("player"), "status": text.get("status"),
                       "reason_parts": [(line[0]["top"], text.get("reason", ""))], "top": line[0]["top"]}
                anchors.append(row)
            for top, frag in loose:  # attach wrapped reason text to the nearest line
                if anchors:
                    min(anchors, key=lambda a: abs(a["top"] - top))["reason_parts"].append((top, frag))
            for a in anchors:
                a["reason"] = " ".join(t for _, t in sorted(a.pop("reason_parts")) if t).strip() or None
                a.pop("top")
                rows.append(a)
    return rows


def player_rows(rows: list[dict]) -> tuple[list[dict], list[dict]]:
    """Split into player status rows and other lines (e.g. NOT YET SUBMITTED)."""
    players = [r for r in rows if r["player"] and r["status"] in STATUSES]
    other = [r for r in rows if r not in players]
    return players, other


def game_date_iso(us_date: str) -> str:
    return datetime.strptime(us_date, "%m/%d/%Y").date().isoformat()
