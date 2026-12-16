"""Match player names across sources to nba_api person IDs (Phase 1, FR-02).

Sources write names differently: "Paolo Banchero" (The Odds API), "Banchero, Paolo"
(OddsPapi, injury report). A name is matched only when exactly one player fits;
otherwise it stays unmatched and is logged, never guessed.
"""
from __future__ import annotations

import re
import tomllib
import unicodedata

from .config import ROOT

SUFFIXES = {"jr", "sr", "ii", "iii", "iv", "v"}


def name_key(name: str) -> str:
    """Normalise a name to 'first last', lower case, no accents, punctuation or suffixes."""
    name = name.strip()
    if "," in name:                                   # "Last, First" or "Last,First"
        last, first = name.split(",", 1)
        name = f"{first} {last}"
    name = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    name = re.sub(r"[.'’`-]", "", name.lower())  # D'Angelo -> dangelo, P.J. -> pj
    parts = [p for p in re.split(r"[^a-z0-9]+", name) if p and p not in SUFFIXES]
    return " ".join(parts)


def load_aliases() -> dict[str, int]:
    """Manual overrides in player_aliases.toml: name_key -> player_id."""
    path = ROOT / "player_aliases.toml"
    if not path.exists():
        return {}
    with open(path, "rb") as f:
        data = tomllib.load(f).get("aliases", {})
    return {name_key(k): int(v) for k, v in data.items()}


class Matcher:
    """players: iterable of (player_id, full_name, team_tricode or None)."""

    def __init__(self, players, aliases: dict[str, int] | None = None):
        self.by_key: dict[str, list[tuple[int, str | None]]] = {}
        for pid, full, team in players:
            self.by_key.setdefault(name_key(full), []).append((int(pid), team))
        self.aliases = aliases if aliases is not None else load_aliases()

    def match(self, raw: str, teams: tuple[str, ...] = ()) -> tuple[int | None, str]:
        """Return (player_id or None, how). `teams` narrows candidates to the game's teams."""
        key = name_key(raw)
        if key in self.aliases:
            return self.aliases[key], "alias"
        cands = self.by_key.get(key, [])
        if teams:
            on_team = [c for c in cands if c[1] in teams]
            if len(on_team) == 1:
                return on_team[0][0], "exact+team"
        if len(cands) == 1:
            return cands[0][0], "exact"
        if len(cands) > 1:
            return None, f"ambiguous: {len(cands)} players named {key!r}"
        return None, f"no player named {key!r}"
