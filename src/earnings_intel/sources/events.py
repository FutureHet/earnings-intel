"""Pluggable SEC 8-K Corporate Events adapter built on EdgarAdapter fair-access transport."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Any

from earnings_intel.sources.edgar import SEC_ARCHIVES_DOC_URL, EdgarAdapter

ITEM_LABELS: dict[str, str] = {
    "1.01": "Entry into Material Definitive Agreement",
    "1.02": "Termination of Material Definitive Agreement",
    "2.01": "Completion of Acquisition or Disposition of Assets",
    "2.02": "Results of Operations and Financial Condition (Earnings Release)",
    "2.05": "Costs Associated with Exit or Disposal Activities",
    "2.06": "Material Impairments",
    "3.02": "Unregistered Sales of Equity Securities",
    "4.02": "Non-Reliance on Previously Issued Financial Statements (Restatement)",
    "5.02": "Departure/Election of Directors or Principal Officers",
    "5.07": "Submission of Matters to a Vote of Security Holders",
    "7.01": "Regulation FD Disclosure",
    "8.01": "Other Events",
    "9.01": "Financial Statements and Exhibits",
}


@dataclass(frozen=True)
class CorporateEvent:
    """Normalized SEC 8-K current report event carrying point-in-time filing metadata."""

    ticker: str
    cik: str
    form: str
    accession: str
    filed_date: date
    report_date: date | None
    items: tuple[str, ...]
    item_descriptions: tuple[str, ...]
    primary_document: str
    source_url: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "ticker": self.ticker,
            "cik": self.cik,
            "form": self.form,
            "accession": self.accession,
            "filed_date": self.filed_date.isoformat(),
            "report_date": self.report_date.isoformat() if self.report_date else None,
            "items": list(self.items),
            "item_descriptions": list(self.item_descriptions),
            "primary_document": self.primary_document,
            "source_url": self.source_url,
        }


def parse_8k_events_from_submissions(
    ticker: str,
    cik: str,
    submissions: dict[str, Any],
    *,
    as_of: date | None = None,
    limit: int = 12,
) -> list[CorporateEvent]:
    """Extract point-in-time 8-K corporate events from an SEC submissions JSON payload."""
    recent = submissions.get("filings", {}).get("recent", {})
    forms = recent.get("form", [])
    accs = recent.get("accessionNumber", [])
    filed_dates = recent.get("filingDate", [])
    report_dates = recent.get("reportDate", [])
    docs = recent.get("primaryDocument", [])
    raw_items = recent.get("items", [])

    padded = cik.zfill(10)
    cik_int = str(int(padded))
    events: list[CorporateEvent] = []

    for idx, form in enumerate(forms):
        norm_form = str(form).upper()
        if norm_form not in {"8-K", "8-K/A"}:
            continue
        filed_dt = date.fromisoformat(str(filed_dates[idx]))
        if as_of is not None and filed_dt > as_of:
            continue

        accession = str(accs[idx])
        acc_nodash = accession.replace("-", "")
        primary_doc = str(docs[idx]) if idx < len(docs) else ""
        rep_raw = str(report_dates[idx]) if idx < len(report_dates) else ""
        rep_dt = date.fromisoformat(rep_raw) if rep_raw else None

        item_entry = raw_items[idx] if idx < len(raw_items) else []
        if isinstance(item_entry, str):
            codes = tuple(c.strip() for c in item_entry.split(",") if c.strip())
        elif isinstance(item_entry, list):
            codes = tuple(str(c).strip() for c in item_entry if str(c).strip())
        else:
            codes = ()
        descs = tuple(ITEM_LABELS.get(code, f"Item {code}") for code in codes)

        events.append(
            CorporateEvent(
                ticker=ticker.upper(),
                cik=padded,
                form=norm_form,
                accession=accession,
                filed_date=filed_dt,
                report_date=rep_dt,
                items=codes,
                item_descriptions=descs,
                primary_document=primary_doc,
                source_url=SEC_ARCHIVES_DOC_URL.format(
                    cik_int=cik_int,
                    accession_nodash=acc_nodash,
                    primary_doc=primary_doc,
                ),
            )
        )
        if len(events) >= limit:
            break
    return events


class EdgarEventsAdapter:
    """Fetches 8-K corporate events via EdgarAdapter's cached, throttled transport."""

    def __init__(self, edgar: EdgarAdapter) -> None:
        self._edgar = edgar

    def list_events(
        self,
        ticker: str,
        *,
        as_of: date | None = None,
        limit: int = 12,
    ) -> list[CorporateEvent]:
        cik = self._edgar.resolve_cik(ticker)
        submissions = self._edgar.fetch_submissions(cik)
        return parse_8k_events_from_submissions(
            ticker=ticker,
            cik=cik,
            submissions=submissions,
            as_of=as_of,
            limit=limit,
        )
