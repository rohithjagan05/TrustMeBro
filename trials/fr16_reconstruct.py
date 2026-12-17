"""Reconstruct FR-16 picks for one US date from pre-tip data only (owner request, 17 Dec 2026).

The date's real boards were frozen before FR-16 existed. For each game, this rebuilds the board as of the
moment its real board was written (before tip-off): same pick-time odds snapshot, same model, the injury
report as it stood then, history only before the game date. Output goes to trials/<date>_fr16_reconstructed/
and trials/<date>_fr16_reconstructed.md. Not the frozen boards, not a ledger, no exit check.

Usage: .venv/Scripts/python trials/fr16_reconstruct.py 2026-12-16
"""
import json
import sys
from datetime import datetime

from nba_edge import board as B
from nba_edge import picks as P
from nba_edge.config import ROOT

DATE = sys.argv[1]
SUF = sys.argv[2] if len(sys.argv) > 2 else ""
OUT = ROOT / "trials" / f"{DATE}_fr16_reconstructed{SUF}"
real = {p.stem: json.loads(p.read_text(encoding="utf-8")) for p in (B.BOARDS / DATE).glob("*.json")}
from nba_edge import db as dbmod
con = dbmod.connect()
pg, tg = B.load_history()
pg = pg[pg["game_date"] < DATE]                      # nothing from the date itself or later
tg = tg[tg["game_date"] < DATE]
model = B.load_model()
roster = {r["player_id"]: r["team"] for r in con.execute("SELECT player_id, team FROM players")}
B.BOARDS = OUT.parent / f"{DATE}_fr16_reconstructed_boards_tmp"
boards = []
for gid, rb in sorted(real.items(), key=lambda kv: kv[1]["tip_utc"]):
    g = con.execute("SELECT * FROM games WHERE game_id = ?", (gid,)).fetchone()
    now = datetime.fromisoformat(rb["written_utc"].replace("Z", "+00:00"))
    b = B.write_game_board(con, g, now, pg, tg, model, roster)
    if b is None:
        print(gid, "not rebuilt (odds not fresh at the original board time)")
        continue
    b["note"] = ("RECONSTRUCTED on " + datetime.utcnow().strftime("%Y-%m-%d %H:%M UTC") + " from data available at "
                 + rb["written_utc"] + " (the real board's time, before tip-off). Not the frozen board.")
    boards.append(b)
    n_ms = sum(1 for r in b["rows"] if r.get("milestones"))
    print(gid, b["matchup"], f"{n_ms} players with milestones; odds as of {rb['written_utc']}")
OUT.mkdir(parents=True, exist_ok=True)
for b in boards:
    (OUT / f"{b['game_id']}.json").write_text(json.dumps(b, indent=1), encoding="utf-8")
import shutil
shutil.rmtree(B.BOARDS, ignore_errors=True)
md = P.render(DATE, boards).replace("# Today's picks", "# RECONSTRUCTED picks (from pre-tip data)", 1)
(ROOT / "trials" / f"{DATE}_fr16_reconstructed{SUF}.md").write_text(md, encoding="utf-8")
print("written", OUT)
