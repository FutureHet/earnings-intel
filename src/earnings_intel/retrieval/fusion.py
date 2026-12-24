"""Reciprocal Rank Fusion (RRF) for combining heterogeneous retrieval rankings."""

from __future__ import annotations

from collections.abc import Sequence


def reciprocal_rank_fusion(
    ranked_lists: Sequence[Sequence[str]],
    k: int = 60,
) -> list[tuple[str, float]]:
    """Fuse multiple ordered ID lists via ``sum(1 / (k + rank))`` (1-indexed rank)."""
    scores: dict[str, float] = {}
    for ranking in ranked_lists:
        seen: set[str] = set()
        for rank_idx, item_id in enumerate(ranking, start=1):
            if item_id in seen:
                continue
            seen.add(item_id)
            scores[item_id] = scores.get(item_id, 0.0) + 1.0 / (k + rank_idx)
    return sorted(scores.items(), key=lambda pair: (-pair[1], pair[0]))
