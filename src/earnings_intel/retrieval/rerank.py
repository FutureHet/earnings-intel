"""Cross-encoder reranking with deterministic CI stub fallback."""

from __future__ import annotations

import re
from typing import Protocol

_WORD_RE = re.compile(r"[a-z0-9]+")
_QUERY_STOPWORDS = frozenset(
    {
        "a",
        "about",
        "affect",
        "and",
        "are",
        "as",
        "at",
        "by",
        "compared",
        "describe",
        "did",
        "disclose",
        "disclosures",
        "do",
        "does",
        "drive",
        "drove",
        "during",
        "explain",
        "fiscal",
        "for",
        "from",
        "how",
        "in",
        "into",
        "is",
        "of",
        "on",
        "or",
        "regarding",
        "summarize",
        "that",
        "the",
        "their",
        "to",
        "was",
        "were",
        "what",
        "which",
        "why",
        "with",
    }
)


class Reranker(Protocol):
    """Protocol implemented by rerankers scoring (query, passage) pairs."""

    def score(self, query: str, passages: list[str]) -> list[float]:
        """Return relevance scores aligned to ``passages``."""


class LexicalOverlapReranker:
    """Fast deterministic content-term & bigram reranker stub for CI/unit tests."""

    def score(self, query: str, passages: list[str]) -> list[float]:
        raw_q = _WORD_RE.findall(query.lower())
        content_q = [t for t in raw_q if t not in _QUERY_STOPWORDS and len(t) > 1]
        q_terms = set(content_q or raw_q)
        if not q_terms:
            return [0.0] * len(passages)
        q_bigrams = (
            {(content_q[i], content_q[i + 1]) for i in range(len(content_q) - 1)}
            if len(content_q) >= 2
            else set()
        )

        out: list[float] = []
        for text in passages:
            d_raw = _WORD_RE.findall(text.lower())
            if not d_raw:
                out.append(0.0)
                continue
            d_set = set(d_raw)
            overlap = len(q_terms & d_set) / len(q_terms)
            d_content = [t for t in d_raw if t not in _QUERY_STOPWORDS and len(t) > 1]
            d_bigrams = (
                {(d_content[i], d_content[i + 1]) for i in range(len(d_content) - 1)}
                if len(d_content) >= 2
                else set()
            )
            bigram_bonus = (
                0.20 * (len(q_bigrams & d_bigrams) / len(q_bigrams)) if q_bigrams else 0.0
            )
            phrase_bonus = 0.25 if query.lower().strip() in text.lower() else 0.0
            out.append(round(overlap + bigram_bonus + phrase_bonus, 6))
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
