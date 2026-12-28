"""Thread-safe in-memory SEC snapshot store enabling zero-Postgres demo & fallback mode."""

from __future__ import annotations

import json
import threading
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

from earnings_intel.ingest.chunking import ChunkRecord
from earnings_intel.ingest.embed import Embedder
from earnings_intel.retrieval.rerank import Reranker
from earnings_intel.retrieval.search import (
    RetrievalConfig,
    RetrievalFilters,
    RetrievedChunk,
    hybrid_search_memory,
)
from earnings_intel.sources.market import PriceBar
from earnings_intel.xbrl.facts import FactRecord


@dataclass(frozen=True)
class CompanySummary:
    """High-level issuer catalog entry returned by GET /v1/companies."""

    ticker: str
    cik: str
    sector: str | None
    fiscal_year_end_month: int | None
    periods: list[dict[str, Any]]
    fact_count: int
    chunk_count: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "ticker": self.ticker,
            "cik": self.cik,
            "sector": self.sector,
            "fiscal_year_end_month": self.fiscal_year_end_month,
            "periods": self.periods,
            "fact_count": self.fact_count,
            "chunk_count": self.chunk_count,
        }


class SnapshotStore:
    """Loads recorded SEC EDGAR XBRL facts and 10-K/10-Q chunks from JSON into memory."""

    def __init__(
        self,
        snapshot_path: Path,
        seed_metadata: dict[str, dict[str, Any]] | None = None,
    ) -> None:
        self._path = snapshot_path
        self._seed_meta = seed_metadata or {}
        self._facts_by_ticker: dict[str, tuple[str, list[FactRecord]]] = {}
        self._chunks: list[ChunkRecord] = []
        self._events_by_ticker: dict[str, list[dict[str, Any]]] = {}
        self._insiders_by_ticker: dict[str, list[dict[str, Any]]] = {}
        self._prices_by_ticker: dict[str, list[PriceBar]] = {}
        self._embeddings: dict[str, list[float]] | None = None
        self._lock = threading.Lock()
        self._load()

    def _load(self) -> None:
        if not self._path.exists():
            return
        raw = json.loads(self._path.read_text(encoding="utf-8"))
        for ticker, entry in raw.get("companies", {}).items():
            cik = str(entry["cik"]).zfill(10)
            facts = [
                FactRecord(
                    cik=str(f["cik"]).zfill(10),
                    tag=str(f["tag"]),
                    unit=str(f["unit"]),
                    value=float(f["value"]),
                    start=date.fromisoformat(f["start"]) if f.get("start") else None,
                    end=date.fromisoformat(str(f["end"])),
                    fy=int(f["fy"]) if f.get("fy") is not None else None,
                    fp=str(f["fp"]) if f.get("fp") is not None else None,
                    form=str(f["form"]),
                    filed=date.fromisoformat(str(f["filed"])),
                    accession=str(f["accession"]),
                    frame=str(f["frame"]) if f.get("frame") else None,
                )
                for f in entry.get("facts", [])
            ]
            self._facts_by_ticker[ticker.upper()] = (cik, facts)

        self._chunks = [
            ChunkRecord(
                chunk_id=str(c["chunk_id"]),
                ticker=str(c["ticker"]).upper(),
                cik=str(c["cik"]).zfill(10),
                form=str(c["form"]),
                fiscal_year=int(c["fiscal_year"]),
                fiscal_period=str(c["fiscal_period"]),
                section=str(c["section"]),
                filed_date=date.fromisoformat(str(c["filed_date"])),
                accession=str(c["accession"]),
                source_url=str(c["source_url"]),
                is_table=bool(c.get("is_table", False)),
                chunk_index=int(c["chunk_index"]),
                token_count=int(c["token_count"]),
                content=str(c["content"]),
            )
            for c in raw.get("chunks", [])
        ]
        for ticker, ev_list in raw.get("events", {}).items():
            if isinstance(ev_list, list):
                self._events_by_ticker[ticker.upper()] = list(ev_list)
        for ticker, ins_list in raw.get("insiders", {}).items():
            if isinstance(ins_list, list):
                self._insiders_by_ticker[ticker.upper()] = list(ins_list)
        for ticker, bar_list in raw.get("prices", {}).items():
            if isinstance(bar_list, list):
                self._prices_by_ticker[ticker.upper()] = [
                    PriceBar(
                        trade_date=date.fromisoformat(str(b["date"])),
                        open=float(b["open"]),
                        high=float(b["high"]),
                        low=float(b["low"]),
                        close=float(b["close"]),
                        volume=int(b.get("volume", 0)),
                    )
                    for b in bar_list
                ]

    @property
    def is_loaded(self) -> bool:
        return bool(self._facts_by_ticker)

    def get_company_facts(self, ticker: str) -> tuple[str, list[FactRecord]] | None:
        return self._facts_by_ticker.get(ticker.upper())

    def get_chunks(
        self,
        ticker: str,
        *,
        section: str | None = None,
        as_of: date | None = None,
    ) -> list[ChunkRecord]:
        tk = ticker.upper()
        out: list[ChunkRecord] = []
        for c in self._chunks:
            if c.ticker != tk:
                continue
            if section and c.section != section:
                continue
            if as_of is not None and c.filed_date > as_of:
                continue
            out.append(c)
        return out

    def get_events(
        self,
        ticker: str,
        *,
        as_of: date | None = None,
        limit: int = 12,
    ) -> list[dict[str, Any]]:
        rows = self._events_by_ticker.get(ticker.upper(), [])
        filtered: list[dict[str, Any]] = []
        for ev in rows:
            filed_str = str(ev.get("filed_date", ""))
            if as_of is not None and filed_str and date.fromisoformat(filed_str) > as_of:
                continue
            filtered.append(ev)
            if len(filtered) >= limit:
                break
        return filtered

    def get_insiders(
        self,
        ticker: str,
        *,
        as_of: date | None = None,
        limit: int = 12,
    ) -> list[dict[str, Any]]:
        rows = self._insiders_by_ticker.get(ticker.upper(), [])
        filtered: list[dict[str, Any]] = []
        for item in rows:
            filed_str = str(item.get("filed_date", ""))
            if as_of is not None and filed_str and date.fromisoformat(filed_str) > as_of:
                continue
            filtered.append(item)
            if len(filtered) >= limit:
                break
        return filtered

    def get_price_bars(
        self,
        ticker: str,
        *,
        as_of: date | None = None,
    ) -> list[PriceBar]:
        bars = self._prices_by_ticker.get(ticker.upper(), [])
        if as_of is None:
            return list(bars)
        return [b for b in bars if b.trade_date <= as_of]

    def list_companies(self) -> list[CompanySummary]:
        chunks_by_ticker: dict[str, list[ChunkRecord]] = {}
        for c in self._chunks:
            chunks_by_ticker.setdefault(c.ticker, []).append(c)

        summaries: list[CompanySummary] = []
        for ticker, (cik, facts) in sorted(self._facts_by_ticker.items()):
            period_set: set[tuple[int, str]] = set()
            for f in facts:
                if f.fy is not None and f.fp in {"Q1", "Q2", "Q3", "Q4", "FY"}:
                    period_set.add((f.fy, f.fp))
            t_chunks = chunks_by_ticker.get(ticker, [])
            chunk_periods = {(c.fiscal_year, c.fiscal_period) for c in t_chunks}
            ordered = sorted(
                period_set,
                key=lambda p: (p[0], 5 if p[1] == "FY" else int(p[1][1])),
                reverse=True,
            )
            meta = self._seed_meta.get(ticker, {})
            summaries.append(
                CompanySummary(
                    ticker=ticker,
                    cik=cik,
                    sector=str(meta["sector"]) if meta.get("sector") else None,
                    fiscal_year_end_month=(
                        int(meta["fiscal_year_end_month"])
                        if meta.get("fiscal_year_end_month") is not None
                        else None
                    ),
                    periods=[
                        {
                            "fiscal_year": fy,
                            "fiscal_period": fp,
                            "has_chunks": (fy, fp) in chunk_periods,
                        }
                        for fy, fp in ordered[:10]
                    ],
                    fact_count=len(facts),
                    chunk_count=len(t_chunks),
                )
            )
        return summaries

    def _ensure_embeddings(self, embedder: Embedder) -> dict[str, list[float]]:
        if self._embeddings is not None:
            return self._embeddings
        with self._lock:
            if self._embeddings is None:
                vecs = embedder.embed([c.content for c in self._chunks])
                self._embeddings = {c.chunk_id: v for c, v in zip(self._chunks, vecs, strict=True)}
        return self._embeddings

    def search(
        self,
        query: str,
        filters: RetrievalFilters,
        config: RetrievalConfig,
        embedder: Embedder,
        reranker: Reranker | None = None,
    ) -> list[RetrievedChunk]:
        if not self._chunks:
            return []
        embeddings = self._ensure_embeddings(embedder)
        return hybrid_search_memory(
            self._chunks,
            embeddings,
            query,
            filters,
            config,
            embedder,
            reranker,
        )
