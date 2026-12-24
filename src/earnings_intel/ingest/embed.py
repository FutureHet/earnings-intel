"""Embedding providers: real sentence-transformers and deterministic CI stub."""

from __future__ import annotations

import hashlib
import math
import re
from typing import Protocol

_TOKEN_RE = re.compile(r"[a-z0-9]+")


class Embedder(Protocol):
    """Protocol implemented by all text embedding backends."""

    dim: int

    def embed(self, texts: list[str]) -> list[list[float]]:
        """Encode texts into L2-normalized dense vectors."""


class HashStubEmbedder:
    """Deterministic bag-of-tokens hashed embedder for fast offline tests/CI.

    NOTE: This is NOT a substitute for BAAI/bge-small-en-v1.5 in real benchmarks.
    """

    def __init__(self, dim: int = 384) -> None:
        self.dim = dim

    def embed(self, texts: list[str]) -> list[list[float]]:
        vectors: list[list[float]] = []
        for text in texts:
            vec = [0.0] * self.dim
            for token in _TOKEN_RE.findall(text.lower()):
                bucket = int(hashlib.blake2b(token.encode(), digest_size=4).hexdigest(), 16)
                idx = bucket % self.dim
                sign = 1.0 if ((bucket >> 1) & 1) == 0 else -1.0
                vec[idx] += sign
            norm = math.sqrt(sum(v * v for v in vec)) or 1.0
            vectors.append([v / norm for v in vec])
        return vectors


class SentenceTransformerEmbedder:
    """Production embedder backed by sentence-transformers (default: bge-small-en-v1.5)."""

    def __init__(self, model_name: str = "BAAI/bge-small-en-v1.5", dim: int = 384) -> None:
        from sentence_transformers import SentenceTransformer

        self._model = SentenceTransformer(model_name)
        self.dim = dim

    def embed(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        arr = self._model.encode(texts, normalize_embeddings=True, show_progress_bar=False)
        return [[float(x) for x in row] for row in arr]


def build_embedder(
    model_name: str = "BAAI/bge-small-en-v1.5",
    dim: int = 384,
    use_stub: bool = False,
) -> Embedder:
    """Instantiate either the deterministic stub embedder or sentence-transformers."""
    if use_stub:
        return HashStubEmbedder(dim=dim)
    return SentenceTransformerEmbedder(model_name=model_name, dim=dim)
