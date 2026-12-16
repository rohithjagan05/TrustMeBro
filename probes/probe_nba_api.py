"""Phase 0 probe (NFR-04): fetch one real completed game's box score via nba_api.

Usage: .venv/Scripts/python probes/probe_nba_api.py 2026-12-16   (US game date)
"""
import sys
import time

from nba_api.stats.endpoints import boxscoretraditionalv3, leaguegamefinder

sys.path.insert(0, "src")
from nba_edge.http import save_raw  # noqa: E402

day = sys.argv[1]
us = f"{day[5:7]}/{day[8:10]}/{day[0:4]}"
t0 = time.time()
finder = leaguegamefinder.LeagueGameFinder(
    league_id_nullable="00", date_from_nullable=us, date_to_nullable=us, timeout=60)
games = finder.get_data_frames()[0]
print(f"leaguegamefinder: {len(games)} team-rows, {games['GAME_ID'].nunique()} games "
      f"on {day} ({time.time() - t0:.1f}s)")
print(games[["GAME_ID", "MATCHUP", "WL", "PTS"]].to_string(index=False))
save_raw("nba_api", f"gamefinder_{day}", finder.get_dict(), {"date": day})

game_id = sorted(games["GAME_ID"].unique())[0]
time.sleep(1)
box = boxscoretraditionalv3.BoxScoreTraditionalV3(game_id=game_id, timeout=60)
players = box.get_data_frames()[0]
path = save_raw("nba_api", f"boxscore_{game_id}", box.get_dict(), {"game_id": game_id})
cols = [c for c in ["teamTricode", "firstName", "familyName", "minutes", "points"] if c in players]
print(f"\nbox score {game_id}: {len(players)} player rows -> {path}")
print(players[cols].head(8).to_string(index=False))
