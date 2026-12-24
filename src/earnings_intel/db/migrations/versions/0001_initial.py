"""Initial schema: companies, filings, xbrl_facts, filing_chunks (pgvector + FTS).

Revision ID: 0001_initial
Revises:
Create Date: 2026-12-18
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from pgvector.sqlalchemy import Vector
from sqlalchemy.dialects import postgresql

revision: str = "0001_initial"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")

    op.create_table(
        "companies",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("ticker", sa.String(length=16), nullable=False, unique=True),
        sa.Column("cik", sa.String(length=10), nullable=False, unique=True),
        sa.Column("name", sa.String(length=256), nullable=True),
        sa.Column("sector", sa.String(length=64), nullable=True),
        sa.Column("fiscal_year_end_month", sa.Integer(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
    )
    op.create_index("ix_companies_ticker", "companies", ["ticker"])
    op.create_index("ix_companies_cik", "companies", ["cik"])

    op.create_table(
        "filings",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("company_id", sa.Integer(), sa.ForeignKey("companies.id"), nullable=False),
        sa.Column("ticker", sa.String(length=16), nullable=False),
        sa.Column("cik", sa.String(length=10), nullable=False),
        sa.Column("form", sa.String(length=16), nullable=False),
        sa.Column("accession", sa.String(length=32), nullable=False, unique=True),
        sa.Column("filed_date", sa.Date(), nullable=False),
        sa.Column("report_date", sa.Date(), nullable=True),
        sa.Column("fiscal_year", sa.Integer(), nullable=True),
        sa.Column("fiscal_period", sa.String(length=8), nullable=True),
        sa.Column("primary_document", sa.String(length=256), nullable=False),
        sa.Column("source_url", sa.Text(), nullable=False),
        sa.Column("sections_extracted", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
    )
    op.create_index("ix_filings_company_id", "filings", ["company_id"])
    op.create_index("ix_filings_ticker", "filings", ["ticker"])
    op.create_index("ix_filings_accession", "filings", ["accession"])
    op.create_index("ix_filings_filed_date", "filings", ["filed_date"])

    op.create_table(
        "xbrl_facts",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("cik", sa.String(length=10), nullable=False),
        sa.Column("ticker", sa.String(length=16), nullable=False),
        sa.Column("tag", sa.String(length=128), nullable=False),
        sa.Column("unit", sa.String(length=32), nullable=False),
        sa.Column("value", sa.Float(), nullable=False),
        sa.Column("start_date", sa.Date(), nullable=True),
        sa.Column("end_date", sa.Date(), nullable=False),
        sa.Column("fy", sa.Integer(), nullable=True),
        sa.Column("fp", sa.String(length=8), nullable=True),
        sa.Column("form", sa.String(length=16), nullable=False),
        sa.Column("filed_date", sa.Date(), nullable=False),
        sa.Column("accession", sa.String(length=32), nullable=False),
        sa.Column("frame", sa.String(length=32), nullable=True),
        sa.UniqueConstraint(
            "cik",
            "tag",
            "unit",
            "start_date",
            "end_date",
            "accession",
            name="uq_xbrl_fact_identity",
        ),
    )
    op.create_index("ix_xbrl_lookup", "xbrl_facts", ["cik", "tag", "filed_date", "end_date"])

    op.create_table(
        "filing_chunks",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("chunk_id", sa.String(length=128), nullable=False, unique=True),
        sa.Column("filing_id", sa.Integer(), sa.ForeignKey("filings.id"), nullable=False),
        sa.Column("ticker", sa.String(length=16), nullable=False),
        sa.Column("cik", sa.String(length=10), nullable=False),
        sa.Column("form", sa.String(length=16), nullable=False),
        sa.Column("fiscal_year", sa.Integer(), nullable=False),
        sa.Column("fiscal_period", sa.String(length=8), nullable=False),
        sa.Column("section", sa.String(length=64), nullable=False),
        sa.Column("filed_date", sa.Date(), nullable=False),
        sa.Column("accession", sa.String(length=32), nullable=False),
        sa.Column("source_url", sa.Text(), nullable=False),
        sa.Column("is_table", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("chunk_index", sa.Integer(), nullable=False),
        sa.Column("token_count", sa.Integer(), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("embedding", Vector(384), nullable=False),
        sa.Column("content_tsv", postgresql.TSVECTOR(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
    )
    op.create_index(
        "ix_chunk_filter",
        "filing_chunks",
        ["ticker", "fiscal_year", "fiscal_period", "filed_date"],
    )
    op.create_index("ix_chunk_tsv", "filing_chunks", ["content_tsv"], postgresql_using="gin")
    op.execute(
        """
        CREATE INDEX IF NOT EXISTS ix_chunk_embedding_hnsw
        ON filing_chunks USING hnsw (embedding vector_cosine_ops)
        """
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS ix_chunk_embedding_hnsw")
    op.drop_table("filing_chunks")
    op.drop_table("xbrl_facts")
    op.drop_table("filings")
    op.drop_table("companies")
