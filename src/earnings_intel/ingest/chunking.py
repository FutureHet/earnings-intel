"""Deterministic ~400-token chunking with 15% overlap and separate table chunks."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import date

from earnings_intel.ingest.sections import ExtractedSection


@dataclass(frozen=True)
class ChunkRecord:
    """Chunk ready for embedding and idempotent storage in Postgres/pgvector."""

    chunk_id: str
    ticker: str
    cik: str
    form: str
    fiscal_year: int
    fiscal_period: str
    section: str
    filed_date: date
    accession: str
    source_url: str
    is_table: bool
    chunk_index: int
    token_count: int
    content: str


def estimate_tokens(text: str) -> int:
    """Fast deterministic token approximation (~1.3 tokens per whitespace word)."""
    words = len(text.split())
    return max(1, round(words * 1.3)) if words else 0


def make_chunk_id(
    accession: str,
    section: str,
    chunk_index: int,
    content: str,
) -> str:
    """Stable deterministic chunk identifier guaranteeing idempotent re-ingestion."""
    digest = hashlib.sha256(f"{accession}:{section}:{chunk_index}:{content}".encode()).hexdigest()[
        :12
    ]
    return f"{accession}:{section}:{chunk_index}:{digest}"


def _split_words_with_overlap(
    text: str,
    target_tokens: int = 400,
    overlap_ratio: float = 0.15,
) -> list[str]:
    words = text.split()
    if not words:
        return []
    window_words = max(20, int(target_tokens / 1.3))
    overlap_words = max(0, int(window_words * overlap_ratio))
    step = max(1, window_words - overlap_words)

    pieces: list[str] = []
    start = 0
    while start < len(words):
        end = min(len(words), start + window_words)
        pieces.append(" ".join(words[start:end]))
        if end >= len(words):
            break
        start += step
    return pieces


def chunk_section_blocks(
    section: ExtractedSection,
    *,
    ticker: str,
    cik: str,
    form: str,
    fiscal_year: int,
    fiscal_period: str,
    filed_date: date,
    accession: str,
    source_url: str,
    target_tokens: int = 400,
    overlap_ratio: float = 0.15,
) -> list[ChunkRecord]:
    """Chunk a section into ~400-token windows with 15% overlap, isolating tables."""
    chunks: list[ChunkRecord] = []
    buffer_parts: list[str] = []
    buffer_tokens = 0
    idx = 0

    def _emit(text: str, is_table: bool) -> None:
        nonlocal idx
        cleaned = text.strip()
        if not cleaned:
            return
        chunks.append(
            ChunkRecord(
                chunk_id=make_chunk_id(accession, section.name, idx, cleaned),
                ticker=ticker.upper(),
                cik=cik.zfill(10),
                form=form.upper(),
                fiscal_year=fiscal_year,
                fiscal_period=fiscal_period.upper(),
                section=section.name,
                filed_date=filed_date,
                accession=accession,
                source_url=source_url,
                is_table=is_table,
                chunk_index=idx,
                token_count=estimate_tokens(cleaned),
                content=cleaned,
            )
        )
        idx += 1

    def _flush_buffer() -> None:
        nonlocal buffer_parts, buffer_tokens
        if not buffer_parts:
            return
        joined = "\n\n".join(buffer_parts)
        for piece in _split_words_with_overlap(joined, target_tokens, overlap_ratio):
            _emit(piece, is_table=False)
        buffer_parts = []
        buffer_tokens = 0

    for block in section.blocks:
        if block.is_table:
            _flush_buffer()
            _emit(block.text, is_table=True)
            continue
        tok = estimate_tokens(block.text)
        if buffer_parts and buffer_tokens + tok > target_tokens:
            _flush_buffer()
        buffer_parts.append(block.text)
        buffer_tokens += tok

    _flush_buffer()
    return chunks
