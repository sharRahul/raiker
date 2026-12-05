"""The Library's meaning floor follows the field, measured per embedding model."""
from __future__ import annotations

import math
from collections.abc import Callable

from raiker.context.meaning_search import rank_by_meaning

QUERY = "Japan holiday"


def _embedder(scores: dict[str, float]) -> Callable[[str], list[float] | None]:
    def embed(text: str) -> list[float] | None:
        if text == QUERY:
            return [1.0, 0.0]
        score = scores[text]
        return [score, math.sqrt(1 - score * score)]

    return embed


def _rank(scores: dict[str, float]) -> list[str]:
    return rank_by_meaning(
        QUERY, ((text, text) for text in scores), _embedder(scores), threshold=0.52, relative=True
    )


# Measured 2026-12-05, nomic-embed-text-v2-moe, twelve Library items.
V2_MOE = {
    "Kyoto flight options": 0.414, "Tokyo itinerary plan": 0.327, "JR pass comparison": 0.451,
    "Invoice for March": 0.105, "budget for 2026": 0.098, "resume version three": 0.09,
    "cover letter acme": 0.107, "test_api.py output": 0.118, "screenshot of login": 0.11,
    "lasagne recipe link": 0.1, "tomato planting guide": 0.095, "car insurance renewal": 0.108,
}
# Same items, nomic-embed-text v1.5.
V15 = {
    "Kyoto flight options": 0.528, "Tokyo itinerary plan": 0.483, "JR pass comparison": 0.605,
    "Invoice for March": 0.398, "budget for 2026": 0.41, "resume version three": 0.39,
    "cover letter acme": 0.395, "test_api.py output": 0.401, "screenshot of login": 0.385,
    "lasagne recipe link": 0.36, "tomato planting guide": 0.37, "car insurance renewal": 0.392,
}


def test_v2_moe_finds_the_trip_although_it_scores_below_052() -> None:
    assert _rank(V2_MOE) == ["JR pass comparison"]


def test_v15_keeps_its_052_floor() -> None:
    assert _rank(V15) == ["JR pass comparison"]


def test_an_unrelated_query_still_finds_nothing_with_v2_moe() -> None:
    # "quantum physics": best unrelated 0.255 over a 0.112 median.
    flat = {text: 0.11 for text in V2_MOE}
    flat["tomato planting guide"] = 0.255
    assert _rank(flat) == []
