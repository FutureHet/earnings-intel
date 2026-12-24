"""Parse SEC EDGAR companyfacts JSON into normalized FactRecord items."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Any


@dataclass(frozen=True)
class FactRecord:
    """Normalized us-gaap XBRL fact carrying full provenance and point-in-time filed_date."""

    cik: str
    tag: str
    unit: str
    value: float
    start: date | None
    end: date
    fy: int | None
    fp: str | None
    form: str
    filed: date
    accession: str
    frame: str | None

    @property
    def is_instant(self) -> bool:
        return self.start is None

    @property
    def duration_days(self) -> int | None:
        if self.start is None:
            return None
        return (self.end - self.start).days


def _parse_optional_date(raw: Any) -> date | None:
    if not raw:
        return None
    return date.fromisoformat(str(raw))


def parse_company_facts(
    payload: dict[str, Any],
    allowed_forms: tuple[str, ...] = ("10-K", "10-Q", "10-K/A", "10-Q/A"),
    tags_filter: set[str] | None = None,
) -> list[FactRecord]:
    """Extract normalized us-gaap facts from a data.sec.gov companyfacts JSON payload."""
    cik = str(payload.get("cik", "")).zfill(10)
    us_gaap = payload.get("facts", {}).get("us-gaap", {})
    allowed = {f.upper() for f in allowed_forms}
    records: list[FactRecord] = []

    for tag, tag_body in us_gaap.items():
        if tags_filter is not None and tag not in tags_filter:
            continue
        units = tag_body.get("units", {})
        for unit, entries in units.items():
            for entry in entries:
                form = str(entry.get("form", "")).upper()
                if form not in allowed:
                    continue
                raw_val = entry.get("val")
                if raw_val is None or isinstance(raw_val, bool):
                    continue
                end_dt = _parse_optional_date(entry.get("end"))
                filed_dt = _parse_optional_date(entry.get("filed"))
                if end_dt is None or filed_dt is None:
                    continue
                start_dt = _parse_optional_date(entry.get("start"))
                fy_raw = entry.get("fy")
                fy = int(fy_raw) if isinstance(fy_raw, int) else None
                fp_raw = entry.get("fp")
                fp = str(fp_raw).upper() if fp_raw else None
                frame_raw = entry.get("frame")
                frame = str(frame_raw) if frame_raw else None
                records.append(
                    FactRecord(
                        cik=cik,
                        tag=tag,
                        unit=unit,
                        value=float(raw_val),
                        start=start_dt,
                        end=end_dt,
                        fy=fy,
                        fp=fp,
                        form=form,
                        filed=filed_dt,
                        accession=str(entry.get("accn", "")),
                        frame=frame,
                    )
                )
    return records


def deduplicate_restatements(
    facts: list[FactRecord],
    as_of: date | None = None,
) -> list[FactRecord]:
    """Point-in-time restatement deduplication.

    Filters to facts filed on or before ``as_of`` (when provided), then keeps the
    latest filed fact per ``(cik, tag, unit, start, end)`` key (tie-breaking on
    accession number for deterministic output).
    """
    best: dict[tuple[str, str, str, date | None, date], FactRecord] = {}
    for fact in facts:
        if as_of is not None and fact.filed > as_of:
            continue
        key = (fact.cik, fact.tag, fact.unit, fact.start, fact.end)
        prev = best.get(key)
        if prev is None or (fact.filed, fact.accession) >= (prev.filed, prev.accession):
            best[key] = fact
    return list(best.values())
