"""Load config.toml and secrets from .env (NFR-02)."""
from __future__ import annotations

import os
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def load_config(path: Path | None = None) -> dict:
    with open(path or ROOT / "config.toml", "rb") as f:
        return tomllib.load(f)


def get_secret(name: str) -> str | None:
    """Return a key from .env or the environment. Never print or log the value."""
    from dotenv import dotenv_values

    value = os.environ.get(name) or dotenv_values(ROOT / ".env").get(name)
    # Keys never contain spaces or quotes; a value pasted into a GitHub secret with a line break or quotes
    # around it would otherwise be rejected (HTTP 401, seen in the cloud on 18 Dec 2026).
    value = (value or "").strip()
    if value.startswith(name + "="):          # the whole .env line pasted as the secret's value
        value = value[len(name) + 1:].strip()
    value = value.strip("'\"").strip()
    return value or None
