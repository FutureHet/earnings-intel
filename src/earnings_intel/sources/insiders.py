"""Pluggable SEC Form 4 Insider Filings adapter built on EdgarAdapter."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Any

from earnings_intel.sources.edgar import SEC_ARCHIVES_DOC_URL, EdgarAdapter


@dataclass(frozen=True)
class InsiderFiling:
    """Point-in-time SEC Form 4 / 4/A beneficial ownership filing record."""

    ticker: str
    cik: str
    form: str
    accession: str
    filed_date: date
    transaction_date: date | None
    primary_document: str
    source_url: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "ticker": self.ticker,
            "cik": self.cik,
            "form": self.form,
            "accession": self.accession,
            "filed_date": self.filed_date.isoformat(),
            "transaction_date": self.transaction_date.isoformat()
            if self.transaction_date
            else None,
            "primary_document": self.primary_document,
            "source_url": self.source_url,
        }


def parse_form4_from_submissions(
    ticker: str,
    cik: str,
    submissions: dict[str, Any],
    *,
    as_of: date | None = None,
    limit: int = 12,
) -> list[InsiderFiling]:
    """Extract point-in-time Form 4 / 4/A filings from SEC submissions JSON."""
    recent = submissions.get("filings", {}).get("recent", {})
    forms = recent.get("form", [])
    accs = recent.get("accessionNumber", [])
    filed_dates = recent.get("filingDate", [])
    report_dates = recent.get("reportDate", [])
    docs = recent.get("primaryDocument", [])

    padded = cik.zfill(10)
    cik_int = str(int(padded))
    out: list[InsiderFiling] = []

    for idx, form in enumerate(forms):
        norm = str(form).upper()
        if norm not in {"4", "4/A"}:
            continue
        filed_dt = date.fromisoformat(str(filed_dates[idx]))
        if as_of is not None and filed_dt > as_of:
            continue
        accession = str(accs[idx])
        acc_nodash = accession.replace("-", "")
        raw_doc = str(docs[idx]) if idx < len(docs) else ""
        # Strip XSLT stylesheet prefix (e.g. "xslF345X05/form4.xml") for clean SEC link
        clean_doc = raw_doc.split("/")[-1] if "/" in raw_doc else raw_doc
        rep_raw = str(report_dates[idx]) if idx < len(report_dates) else ""
        tx_dt = date.fromisoformat(rep_raw) if rep_raw else None

        out.append(
            InsiderFiling(
                ticker=ticker.upper(),
                cik=padded,
                form=f"Form {norm}",
                accession=accession,
                filed_date=filed_dt,
                transaction_date=tx_dt,
                primary_document=clean_doc,
                source_url=SEC_ARCHIVES_DOC_URL.format(
                    cik_int=cik_int,
                    accession_nodash=acc_nodash,
                    primary_doc=raw_doc or clean_doc,
                ),
            )
        )
        if len(out) >= limit:
            break
    return out


class EdgarInsidersAdapter:
    """Fetches SEC Form 4 insider filings via EdgarAdapter."""

    def __init__(self, edgar: EdgarAdapter) -> None:
        self._edgar = edgar

    def list_insider_filings(
        self,
        ticker: str,
        *,
        as_of: date | None = None,
        limit: int = 12,
    ) -> list[InsiderFiling]:
        cik = self._edgar.resolve_cik(ticker)
        submissions = self._edgar.fetch_submissions(cik)
        return parse_form4_from_submissions(
            ticker=ticker,
            cik=cik,
            submissions=submissions,
            as_of=as_of,
            limit=limit,
        )
