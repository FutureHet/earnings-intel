"""Unified hybrid retrieval orchestrator with toggleable ablation stages."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Any

from sqlalchemy.orm import Session

from earnings_intel.db.models import FilingChunk
from earnings_intel.ingest.chunking import ChunkRecord
from earnings_intel.ingest.embed import Embedder
from earnings_intel.retrieval.dense import cosine_similarity, dense_search_db
from earnings_intel.retrieval.fusion import reciprocal_rank_fusion
from earnings_intel.retrieval.lexical import bm25_scores, lexical_search_db
from earnings_intel.retrieval.rerank import Reranker


@dataclass(frozen=True)
class RetrievalFilters:
    """Mandatory point-in-time and fiscal-period filters for chunk retrieval."""

    ticker: str
    fiscal_year: int | None = None
    fiscal_period: str | None = None
    as_of: date | None = None
    allow_comparison_periods: bool = False


@dataclass(frozen=True)
class RetrievalConfig:
    """Toggleable retrieval stage configuration enabling clean ablation runs."""

    use_dense: bool = True
    use_lexical: bool = True
    use_rerank: bool = True
    rrf_k: int = 60
    candidates_per_stage: int = 50
    rerank_top_k: int = 50
    final_top_k: int = 8

    @property
    def mode_name(self) -> str:
        if self.use_dense and self.use_lexical and self.use_rerank:
            return "hybrid+rerank"
        if self.use_dense and self.use_lexical:
            return "hybrid"
        if self.use_dense:
            return "dense-only"
        if self.use_lexical:
            return "lexical-only"
        return "none"


@dataclass(frozen=True)
class RetrievedChunk:
    """Chunk returned by retrieval with provenance metadata and stage score."""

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
    content: str
    score: float
    stage: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "chunk_id": self.chunk_id,
            "ticker": self.ticker,
            "cik": self.cik,
            "form": self.form,
            "fiscal_year": self.fiscal_year,
            "fiscal_period": self.fiscal_period,
            "section": self.section,
            "filed_date": self.filed_date.isoformat(),
            "accession": self.accession,
            "source_url": self.source_url,
            "is_table": self.is_table,
            "content": self.content,
            "score": round(self.score, 6),
            "stage": self.stage,
        }


def _from_orm(row: FilingChunk, score: float, stage: str) -> RetrievedChunk:
    return RetrievedChunk(
        chunk_id=row.chunk_id,
        ticker=row.ticker,
        cik=row.cik,
        form=row.form,
        fiscal_year=row.fiscal_year,
        fiscal_period=row.fiscal_period,
        section=row.section,
        filed_date=row.filed_date,
        accession=row.accession,
        source_url=row.source_url,
        is_table=row.is_table,
        content=row.content,
        score=score,
        stage=stage,
    )


def _apply_filters(chunks: list[ChunkRecord], filters: RetrievalFilters) -> list[ChunkRecord]:
    out: list[ChunkRecord] = []
    target_ticker = filters.ticker.upper()
    target_fp = filters.fiscal_period.upper() if filters.fiscal_period else None
    for c in chunks:
        if c.ticker.upper() != target_ticker:
            continue
        if not filters.allow_comparison_periods:
            if filters.fiscal_year is not None and c.fiscal_year != filters.fiscal_year:
                continue
            if target_fp is not None and c.fiscal_period.upper() != target_fp:
                continue
        if filters.as_of is not None and c.filed_date > filters.as_of:
            continue
        out.append(c)
    return out


def hybrid_search_db(
    session: Session,
    query: str,
    filters: RetrievalFilters,
    config: RetrievalConfig,
    embedder: Embedder,
    reranker: Reranker | None = None,
) -> list[RetrievedChunk]:
    """Run configurable dense/lexical/RRF/rerank search against Postgres/pgvector."""
    if not config.use_dense and not config.use_lexical:
        return []

    by_id: dict[str, FilingChunk] = {}
    ranked_lists: list[list[str]] = []
    score_lookup: dict[str, float] = {}

    if config.use_dense:
        qvec = embedder.embed([query])[0]
        dense_hits = dense_search_db(
            session,
            qvec,
            ticker=filters.ticker,
            fiscal_year=filters.fiscal_year,
            fiscal_period=filters.fiscal_period,
            as_of=filters.as_of,
            allow_comparison_periods=filters.allow_comparison_periods,
            limit=config.candidates_per_stage,
        )
        ranked_lists.append([row.chunk_id for row, _ in dense_hits])
        for row, sc in dense_hits:
            by_id[row.chunk_id] = row
            score_lookup[row.chunk_id] = sc

    if config.use_lexical:
        lex_hits = lexical_search_db(
            session,
            query,
            ticker=filters.ticker,
            fiscal_year=filters.fiscal_year,
            fiscal_period=filters.fiscal_period,
            as_of=filters.as_of,
            allow_comparison_periods=filters.allow_comparison_periods,
            limit=config.candidates_per_stage,
        )
        ranked_lists.append([row.chunk_id for row, _ in lex_hits])
        for row, sc in lex_hits:
            by_id[row.chunk_id] = row
            score_lookup.setdefault(row.chunk_id, sc)

    if len(ranked_lists) > 1:
        fused = reciprocal_rank_fusion(ranked_lists, k=config.rrf_k)
        candidates = [(by_id[cid], sc) for cid, sc in fused[: config.rerank_top_k]]
        stage = "hybrid"
    else:
        ids = ranked_lists[0][: config.rerank_top_k]
        candidates = [(by_id[cid], score_lookup[cid]) for cid in ids]
        stage = config.mode_name

    if config.use_rerank and reranker is not None and candidates:
        scores = reranker.score(query, [c[0].content for c in candidates])
        reranked = sorted(
            ((candidates[i][0], scores[i]) for i in range(len(candidates))),
            key=lambda item: (-item[1], item[0].chunk_id),
        )
        return [_from_orm(row, sc, "hybrid+rerank") for row, sc in reranked[: config.final_top_k]]

    return [_from_orm(row, sc, stage) for row, sc in candidates[: config.final_top_k]]


def hybrid_search_memory(
    chunks: list[ChunkRecord],
    embeddings: dict[str, list[float]],
    query: str,
    filters: RetrievalFilters,
    config: RetrievalConfig,
    embedder: Embedder,
    reranker: Reranker | None = None,
) -> list[RetrievedChunk]:
    """In-memory hybrid retrieval sharing exact filtering, RRF, and rerank logic."""
    eligible = _apply_filters(chunks, filters)
    if not eligible or (not config.use_dense and not config.use_lexical):
        return []

    by_id = {c.chunk_id: c for c in eligible}
    ranked_lists: list[list[str]] = []
    stage_scores: dict[str, float] = {}

    if config.use_dense:
        qvec = embedder.embed([query])[0]
        dense_scored = [
            (c.chunk_id, cosine_similarity(qvec, embeddings[c.chunk_id])) for c in eligible
        ]
        dense_scored.sort(key=lambda pair: (-pair[1], pair[0]))
        top_dense = dense_scored[: config.candidates_per_stage]
        ranked_lists.append([cid for cid, _ in top_dense])
        for cid, sc in top_dense:
            stage_scores[cid] = sc

    if config.use_lexical:
        lex_vals = bm25_scores(query, [c.content for c in eligible])
        lex_scored = [(eligible[i].chunk_id, lex_vals[i]) for i in range(len(eligible))]
        lex_scored.sort(key=lambda pair: (-pair[1], pair[0]))
        top_lex = [(cid, sc) for cid, sc in lex_scored if sc > 0][
            : config.candidates_per_stage
        ]
        ranked_lists.append([cid for cid, _ in top_lex])
        for cid, sc in top_lex:
            stage_scores.setdefault(cid, sc)

    if len(ranked_lists) > 1:
        fused = reciprocal_rank_fusion(ranked_lists, k=config.rrf_k)
        candidates = [(by_id[cid], sc) for cid, sc in fused[: config.rerank_top_k]]
        stage = "hybrid"
    else:
        ids = ranked_lists[0][: config.rerank_top_k]
        candidates = [(by_id[cid], stage_scores[cid]) for cid in ids]
        stage = config.mode_name

    if config.use_rerank and reranker is not None and candidates:
        rr_scores = reranker.score(query, [c[0].content for c in candidates])
        reranked = sorted(
            ((candidates[i][0], rr_scores[i]) for i in range(len(candidates))),
            key=lambda pair: (-pair[1], pair[0].chunk_id),
        )
        candidates = reranked
        stage = "hybrid+rerank"

    return [
        RetrievedChunk(
            chunk_id=c.chunk_id,
            ticker=c.ticker,
            cik=c.cik,
            form=c.form,
            fiscal_year=c.fiscal_year,
            fiscal_period=c.fiscal_period,
            section=c.section,
            filed_date=c.filed_date,
            accession=c.accession,
            source_url=c.source_url,
            is_table=c.is_table,
            content=c.content,
            score=sc,
            stage=stage,
        )
        for c, sc in candidates[: config.final_top_k]
    ]
