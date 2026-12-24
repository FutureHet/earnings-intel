"""Lexical FTS ranking via Postgres tsvector/ts_rank_cd (and BM25-style memory scorer)."""

from __future__ import annotations

import math
import re
from collections import Counter
from datetime import date

from sqlalchemy import and_, func, select
from sqlalchemy.orm import Session

from earnings_intel.db.models import FilingChunk

_WORD_RE = re.compile(r"[a-z0-9]+")


def tokenize(text: str) -> list[str]:
    return _WORD_RE.findall(text.lower())


def bm25_scores(
    query: str,
    docs: list[str],
    k1: float = 1.5,
    b: float = 0.75,
) -> list[float]:
    """Compact BM25 scorer used for offline unit tests and in-memory ablations."""
    q_terms = tokenize(query)
    if not q_terms or not docs:
        return [0.0] * len(docs)

    doc_tokens = [tokenize(d) for d in docs]
    doc_lens = [len(t) for t in doc_tokens]
    avg_dl = (sum(doc_lens) / len(doc_lens)) or 1.0
    n_docs = len(docs)

    df: Counter[str] = Counter()
    tfs: list[Counter[str]] = []
    for toks in doc_tokens:
        c = Counter(toks)
        tfs.append(c)
        for term in c:
            df[term] += 1

    scores: list[float] = []
    for idx, tf_map in enumerate(tfs):
        dl = doc_lens[idx]
        s = 0.0
        for term in q_terms:
            tf = tf_map.get(term, 0)
            if tf == 0:
                continue
            idf = math.log((n_docs - df[term] + 0.5) / (df[term] + 0.5) + 1.0)
            denom = tf + k1 * (1.0 - b + b * dl / avg_dl)
            s += idf * (tf * (k1 + 1.0)) / denom
        scores.append(s)
    return scores


def lexical_search_db(
    session: Session,
    query: str,
    *,
    ticker: str,
    fiscal_year: int | None = None,
    fiscal_period: str | None = None,
    as_of: date | None = None,
    allow_comparison_periods: bool = False,
    limit: int = 50,
) -> list[tuple[FilingChunk, float]]:
    """Query Postgres FTS (websearch_to_tsquery + ts_rank_cd) with mandatory filters."""
    conditions = [FilingChunk.ticker == ticker.upper()]
    if not allow_comparison_periods:
        if fiscal_year is not None:
            conditions.append(FilingChunk.fiscal_year == fiscal_year)
        if fiscal_period is not None:
            conditions.append(FilingChunk.fiscal_period == fiscal_period.upper())
    if as_of is not None:
        conditions.append(FilingChunk.filed_date <= as_of)

    tsq = func.websearch_to_tsquery("english", query)
    rank = func.ts_rank_cd(FilingChunk.content_tsv, tsq)
    conditions.append(FilingChunk.content_tsv.op("@@")(tsq))

    stmt = (
        select(FilingChunk, rank.label("score"))
        .where(and_(*conditions))
        .order_by(rank.desc())
        .limit(limit)
    )
    rows = session.execute(stmt).all()
    return [(row[0], float(row[1])) for row in rows]
