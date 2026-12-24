"""Abstract source adapter protocol so future sources (market data, news) plug in cleanly."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Any, Protocol


@dataclass(frozen=True)
class FilingRecord:
    """Normalized metadata for a regulatory filing."""

    ticker: str
    cik: str
    form: str
    accession: str
    filing_date: date
    report_date: date | None
    primary_document: str
    source_url: str


class SourceAdapter(Protocol):
    """Interface implemented by every external filing/data source adapter."""

    def resolve_cik(self, ticker: str) -> str:
        """Resolve a stock ticker symbol to a zero-padded 10-digit CIK string."""

    def list_filings(
        self,
        ticker: str,
        forms: tuple[str, ...] = ("10-K", "10-Q"),
        limit: int = 12,
    ) -> list[FilingRecord]:
        """Return recent filings matching the requested forms."""

    def fetch_filing_html(self, filing: FilingRecord) -> str:
        """Fetch primary HTML document body for a filing (cached on disk)."""

    def fetch_company_facts(self, cik: str) -> dict[str, Any]:
        """Fetch structured XBRL companyfacts JSON payload for a CIK."""
