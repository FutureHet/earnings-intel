"""Fiscal period classification and navigation helpers."""

from __future__ import annotations

from enum import StrEnum

from earnings_intel.xbrl.facts import FactRecord


class PeriodKind(StrEnum):
    """Duration bucket for XBRL flow facts."""

    INSTANT = "INSTANT"
    QUARTER = "Q"
    SIX_MONTH = "6M"
    NINE_MONTH = "9M"
    FULL_YEAR = "FY"
    OTHER = "OTHER"


def classify_duration_days(days: int | None) -> PeriodKind:
    """Classify an XBRL fact duration span, tolerant of 52/53-week fiscal calendars."""
    if days is None:
        return PeriodKind.INSTANT
    if 75 <= days <= 105:
        return PeriodKind.QUARTER
    if 165 <= days <= 198:
        return PeriodKind.SIX_MONTH
    if 255 <= days <= 292:
        return PeriodKind.NINE_MONTH
    if 345 <= days <= 385:
        return PeriodKind.FULL_YEAR
    return PeriodKind.OTHER


def infer_fiscal_period(fact: FactRecord) -> tuple[int, str] | None:
    """Return canonical ``(fiscal_year, fiscal_period)`` when unambiguous."""
    if fact.fy is None or fact.fp is None:
        return None
    fp = fact.fp.upper()
    if fp in {"Q1", "Q2", "Q3", "Q4", "FY"}:
        return (fact.fy, fp)
    return None


def previous_quarter(fiscal_year: int, fiscal_period: str) -> tuple[int, str]:
    """Return the immediately preceding fiscal quarter."""
    fp = fiscal_period.upper()
    if fp == "Q1":
        return (fiscal_year - 1, "Q4")
    if fp == "Q2":
        return (fiscal_year, "Q1")
    if fp == "Q3":
        return (fiscal_year, "Q2")
    if fp in {"Q4", "FY"}:
        return (fiscal_year, "Q3")
    raise ValueError(f"Unsupported fiscal_period: {fiscal_period!r}")


def prior_year_period(fiscal_year: int, fiscal_period: str) -> tuple[int, str]:
    """Return the same fiscal period in the prior fiscal year."""
    return (fiscal_year - 1, fiscal_period.upper())
