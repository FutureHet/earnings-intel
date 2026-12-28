"""Idempotent ingestion pipeline wiring SourceAdapter -> DB (facts + chunks)."""

from __future__ import annotations

import json
import logging
from collections import Counter
from dataclasses import dataclass
from datetime import date

from sqlalchemy import CursorResult, func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from earnings_intel.db.models import Company, Filing, FilingChunk, XbrlFact
from earnings_intel.ingest.chunking import chunk_section_blocks
from earnings_intel.ingest.embed import Embedder
from earnings_intel.ingest.sections import expected_sections_for_form, extract_sections
from earnings_intel.sources.base import FilingRecord, SourceAdapter
from earnings_intel.xbrl.facts import parse_company_facts

logger = logging.getLogger(__name__)


@dataclass
class IngestReport:
    """Summary metrics produced after ingesting a company's filings and facts."""

    ticker: str
    cik: str
    facts_upserted: int
    filings_processed: int
    chunks_inserted: int
    section_coverage: dict[str, float]


def _infer_filing_period(
    filing: FilingRecord,
    accession_periods: dict[str, tuple[int, str]] | None = None,
) -> tuple[int, str]:
    if accession_periods and filing.accession in accession_periods:
        return accession_periods[filing.accession]
    dt: date = filing.report_date or filing.filing_date
    if filing.form.upper().startswith("10-K"):
        return (dt.year, "FY")
    quarter = ((dt.month - 1) // 3) + 1
    return (dt.year, f"Q{quarter}")


def _build_accession_period_map(
    facts: list[object],
) -> dict[str, tuple[int, str]]:
    counts: dict[str, Counter[tuple[int, str]]] = {}
    for item in facts:
        acc = getattr(item, "accession", None)
        fy = getattr(item, "fy", None)
        fp = getattr(item, "fp", None)
        if isinstance(acc, str) and isinstance(fy, int) and isinstance(fp, str) and fp:
            counts.setdefault(acc, Counter())[(fy, fp.upper())] += 1
    return {acc: counter.most_common(1)[0][0] for acc, counter in counts.items() if counter}


def upsert_company(session: Session, ticker: str, cik: str, sector: str | None = None) -> Company:
    existing = session.scalar(select(Company).where(Company.ticker == ticker.upper()))
    if existing is not None:
        return existing
    company = Company(ticker=ticker.upper(), cik=cik.zfill(10), sector=sector)
    session.add(company)
    session.flush()
    return company


def ingest_company(
    session: Session,
    adapter: SourceAdapter,
    embedder: Embedder,
    ticker: str,
    *,
    forms: tuple[str, ...] = ("10-K", "10-Q"),
    max_filings: int = 8,
    sector: str | None = None,
) -> IngestReport:
    """Idempotently ingest XBRL facts, filing HTML sections, and chunk embeddings."""
    cik = adapter.resolve_cik(ticker)
    company = upsert_company(session, ticker, cik, sector=sector)

    # 1. XBRL facts
    facts_payload = adapter.fetch_company_facts(cik)
    facts = parse_company_facts(facts_payload)
    facts_upserted = 0
    for f in facts:
        stmt = (
            pg_insert(XbrlFact)
            .values(
                cik=f.cik,
                ticker=ticker.upper(),
                tag=f.tag,
                unit=f.unit,
                value=f.value,
                start_date=f.start,
                end_date=f.end,
                fy=f.fy,
                fp=f.fp,
                form=f.form,
                filed_date=f.filed,
                accession=f.accession,
                frame=f.frame,
            )
            .on_conflict_do_nothing(constraint="uq_xbrl_fact_identity")
        )
        res = session.execute(stmt)
        if isinstance(res, CursorResult):
            facts_upserted += int(res.rowcount or 0)

    # 2. Filings + sections + chunks
    accession_periods = _build_accession_period_map(list(facts))
    filings = adapter.list_filings(ticker, forms=forms, limit=max_filings)
    chunks_inserted = 0
    coverage: dict[str, float] = {}

    for rec in filings:
        existing_filing = session.scalar(select(Filing).where(Filing.accession == rec.accession))
        fy, fp = _infer_filing_period(rec, accession_periods)
        if existing_filing is None:
            html = adapter.fetch_filing_html(rec)
            sections = extract_sections(html, rec.form)
            expected = set(expected_sections_for_form(rec.form))
            found = {s.name for s in sections}
            cov = (len(found & expected) / len(expected)) if expected else 1.0
            coverage[rec.accession] = round(cov, 3)

            filing_row = Filing(
                company_id=company.id,
                ticker=ticker.upper(),
                cik=cik,
                form=rec.form,
                accession=rec.accession,
                filed_date=rec.filing_date,
                report_date=rec.report_date,
                fiscal_year=fy,
                fiscal_period=fp,
                primary_document=rec.primary_document,
                source_url=rec.source_url,
                sections_extracted=json.dumps(sorted(found)),
            )
            session.add(filing_row)
            session.flush()

            all_chunks = []
            for sec in sections:
                all_chunks.extend(
                    chunk_section_blocks(
                        sec,
                        ticker=ticker.upper(),
                        cik=cik,
                        form=rec.form,
                        fiscal_year=fy,
                        fiscal_period=fp,
                        filed_date=rec.filing_date,
                        accession=rec.accession,
                        source_url=rec.source_url,
                    )
                )
            if all_chunks:
                vectors = embedder.embed([c.content for c in all_chunks])
                for c, vec in zip(all_chunks, vectors, strict=True):
                    chunk_stmt = (
                        pg_insert(FilingChunk)
                        .values(
                            chunk_id=c.chunk_id,
                            filing_id=filing_row.id,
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
                            chunk_index=c.chunk_index,
                            token_count=c.token_count,
                            content=c.content,
                            embedding=vec,
                            content_tsv=func.to_tsvector("english", c.content),
                        )
                        .on_conflict_do_nothing(index_elements=["chunk_id"])
                    )
                    res = session.execute(chunk_stmt)
                    if isinstance(res, CursorResult):
                        chunks_inserted += int(res.rowcount or 0)
        else:
            coverage[rec.accession] = 1.0  # Already ingested (idempotent no-op)

    session.commit()
    return IngestReport(
        ticker=ticker.upper(),
        cik=cik,
        facts_upserted=facts_upserted,
        filings_processed=len(filings),
        chunks_inserted=chunks_inserted,
        section_coverage=coverage,
    )
