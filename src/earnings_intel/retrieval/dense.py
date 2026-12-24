"""Dense vector search backed by pgvector cosine distance (and numpy helper for tests)."""

from __future__ import annotations

import math
from datetime import date

from sqlalchemy import and_, select
from sqlalchemy.orm import Session

from earnings_intel.db.models import FilingChunk


def cosine_similarity(a: list[float], b: list[float]) -> float:
    """Compute cosine similarity between two equal-length vectors."""
    dot = sum(x * y for x, y in zip(a, b, strict=True))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na == 0.0 or nb == 0.0:
        return 0.0
    return dot / (na * nb)


def dense_search_db(
    session: Session,
    query_vec: list[float],
    *,
    ticker: str,
    fiscal_year: int | None = None,
    fiscal_period: str | None = None,
    as_of: date | None = None,
    allow_comparison_periods: bool = False,
    limit: int = 50,
) -> list[tuple[FilingChunk, float]]:
    """Query pgvector cosine similarity with mandatory ticker & point-in-time filters."""
    conditions = [FilingChunk.ticker == ticker.upper()]
    if not allow_comparison_periods:
        if fiscal_year is not None:
            conditions.append(FilingChunk.fiscal_year == fiscal_year)
        if fiscal_period is not None:
            conditions.append(FilingChunk.fiscal_period == fiscal_period.upper())
    if as_of is not None:
        conditions.append(FilingChunk.filed_date <= as_of)

    distance = FilingChunk.embedding.cosine_distance(query_vec)
    stmt = (
        select(FilingChunk, (1.0 - distance).label("score"))
        .where(and_(*conditions))
        .order_by(distance.asc())
        .limit(limit)
    )
    rows = session.execute(stmt).all()
    return [(row[0], float(row[1])) for row in rows]
