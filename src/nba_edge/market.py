"""Market baseline (Phase 2): margin removal (FR-03), expected value (FR-06), cross-book comparison.

All prices are decimal odds. Probabilities are for one player/line/book unless stated.
"""
from __future__ import annotations

from statistics import median


def implied(price: float) -> float:
    if price <= 1:
        raise ValueError(f"decimal price must be > 1, got {price}")
    return 1.0 / price


def margin(over: float, under: float) -> float:
    """Bookmaker margin (overround): implied probabilities minus 1."""
    return implied(over) + implied(under) - 1.0


def devig(over: float, under: float) -> tuple[float, float]:
    """Fair (over, under) probabilities by the multiplicative method: implied / sum. Sums to 1 (FR-03)."""
    io, iu = implied(over), implied(under)
    total = io + iu
    return io / total, iu / total


def expected_value(p_win: float, p_push: float, price: float) -> float:
    """EV per 1 unit staked (FR-06). Win pays price - 1, push returns the stake, loss costs 1.

    p_win + p_push + p_lose must be 1; p_push is 0 for half-point lines."""
    p_lose = 1.0 - p_win - p_push
    if min(p_win, p_push, p_lose) < -1e-12:
        raise ValueError("probabilities must be non-negative and sum to at most 1")
    return p_win * (price - 1.0) - p_lose


def compare_books(quotes: list[dict]) -> dict:
    """Compare one player/line across books.

    quotes: [{"bookmaker", "over", "under"}, ...] all at the same line.
    Returns the consensus fair probability (median of each book's de-margined over),
    the best price per side, and the EV of each best price against the consensus.
    """
    if not quotes:
        raise ValueError("no quotes")
    fair_over = median(devig(q["over"], q["under"])[0] for q in quotes)
    best_over = max(quotes, key=lambda q: q["over"])
    best_under = max(quotes, key=lambda q: q["under"])
    return {
        "books": len(quotes),
        "fair_over": fair_over,
        "best_over": (best_over["bookmaker"], best_over["over"]),
        "best_under": (best_under["bookmaker"], best_under["under"]),
        "ev_best_over": expected_value(fair_over, 0.0, best_over["over"]),
        "ev_best_under": expected_value(1 - fair_over, 0.0, best_under["under"]),
    }
