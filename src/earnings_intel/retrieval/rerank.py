"""Cross-encoder reranking with deterministic CI stub fallback."""

from __future__ import annotations

import re
from typing import Protocol

_WORD_RE = re.compile(r"[a-z0-9]+")


class Reranker(Protocol):
    """Protocol implemented by rerankers scoring (query, passage) pairs."""

    def score(self, query: str, passages: list[str]) -> list[float]:
        """Return relevance scores aligned to ``passages``."""


class LexicalOverlapReranker:
    """Fast deterministic reranker stub for CI/unit tests (NOT for production eval)."""

    def score(self, query: str, passages: list[str]) -> list[float]:
        q_terms = set(_WORD_RE.findall(query.lower()))
        if not q_terms:
            return [0.0] * len(passages)
        out: list[float] = []
        for text in passages:
            d_terms = _WORD_RE.findall(text.lower())
            if not d_terms:
                out.append(0.0)
                continue
            d_set = set(d_terms)
            overlap = len(q_terms & d_set) / len(q_terms)
            # Small bonus for exact phrase match
            phrase_bonus = 0.25 if query.lower().strip() in text.lower() else 0.0
            out.append(round(overlap + phrase_bonus, 6))
        return out


class CrossEncoderReranker:
    """Production reranker backed by sentence-transformers CrossEncoder."""

    def __init__(self, model_name: str = "BAAI/bge-reranker-base") -> None:
        from sentence_transformers import CrossEncoder

        self._model = CrossEncoder(model_name)

    def score(self, query: str, passages: list[str]) -> list[float]:
        if not passages:
            return []
        pairs = [(query, p) for p in passages]
        preds = self._model.predict(pairs)
        return [float(x) for x in preds]


def build_reranker(
    model_name: str = "BAAI/bge-reranker-base",
    use_stub: bool = False,
) -> Reranker:
    """Build either the deterministic overlap stub or the cross-encoder reranker."""
    if use_stub:
        return LexicalOverlapReranker()
    return CrossEncoderReranker(model_name=model_name)
