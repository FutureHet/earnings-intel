"""Deterministic validator checking numeric accuracy, citations, and advisory language."""

from __future__ import annotations

import re

from earnings_intel.analysis.schemas import ReportPayload, ValidationFinding, ValidationResult

# Matches numbers with optional currency/scale/percent suffixes:
# e.g., $12.4B, 15.2%, -340 bps, 123456.78, 1.5 million
_NUMBER_RE = re.compile(
    r"(?<![A-Za-z0-9_])\$?(-?\d{1,3}(?:,\d{3})*(?:\.\d+)?|-?\d+(?:\.\d+)?)\s*"
    r"(%|bps|billion|million|thousand|B|M|K|bn|mn)?(?![A-Za-z0-9_])",
    re.IGNORECASE,
)

_SCALE_FACTORS: dict[str, float] = {
    "": 1.0,
    "%": 1.0,
    "bps": 1.0,
    "k": 1e3,
    "thousand": 1e3,
    "m": 1e6,
    "mn": 1e6,
    "million": 1e6,
    "b": 1e9,
    "bn": 1e9,
    "billion": 1e9,
}

_BANNED_ADVICE_RE = re.compile(
    r"\b(strong\s+buy|buy\s+rating|sell\s+rating|hold\s+rating|price\s+target|"
    r"we\s+recommend\s+(?:buying|selling|holding)|outperform\s+rating|underperform\s+rating)\b",
    re.IGNORECASE,
)

# Ignore standalone fiscal years (1990-2040) and small filing references (e.g. 10-K)
_IGNORE_YEAR_RANGE = range(1990, 2041)


def _expand_allowed_values(allowed_values: list[float]) -> list[float]:
    """Expand computed values with legitimate unit presentations (%, bps, raw)."""
    expanded: list[float] = []
    for val in allowed_values:
        expanded.append(val)
        # Allow ratios expressed as percentage (e.g. 0.152 -> 15.2%)
        if abs(val) <= 10.0:
            expanded.append(val * 100.0)
            expanded.append(val * 10000.0)
    return expanded


def _matches_any(candidate: float, allowed: list[float], rel_tol: float) -> bool:
    for ref in allowed:
        abs_diff = abs(candidate - ref)
        if abs_diff <= max(1e-6, abs(ref) * rel_tol):
            return True
    return False


def extract_numbers(text: str) -> list[tuple[str, float]]:
    """Extract numeric tokens scaled by suffix (K/M/B/thousand/million/billion)."""
    results: list[tuple[str, float]] = []
    for match in _NUMBER_RE.finditer(text):
        raw_num = match.group(1).replace(",", "")
        suffix = (match.group(2) or "").lower()
        try:
            num = float(raw_num)
        except ValueError:
            continue
        # Skip plain 4-digit calendar/fiscal years without units or decimals
        if (
            suffix == ""
            and "." not in raw_num
            and num.is_integer()
            and int(num) in _IGNORE_YEAR_RANGE
        ):
            continue
        # Skip Q1/Q2/Q3/Q4 & 10-K/10-Q fragments already excluded by lookbehind/lookahead
        scaled = num * _SCALE_FACTORS.get(suffix, 1.0)
        results.append((match.group(0).strip(), scaled))
    return results


def _check_text_block(
    text: str,
    location: str,
    expanded_allowed: list[float],
    rel_tol: float,
    findings: list[ValidationFinding],
) -> tuple[int, int]:
    checked = 0
    flagged = 0
    for token, scaled in extract_numbers(text):
        checked += 1
        if not _matches_any(scaled, expanded_allowed, rel_tol):
            flagged += 1
            findings.append(
                ValidationFinding(
                    code="UNVERIFIED_NUMBER",
                    severity="error",
                    location=location,
                    detail=f"Number {token!r} (scaled={scaled}) not in allowed XBRL metrics",
                )
            )
    if _BANNED_ADVICE_RE.search(text):
        findings.append(
            ValidationFinding(
                code="ADVISORY_LANGUAGE",
                severity="error",
                location=location,
                detail="Output contains prohibited buy/sell/hold or recommendation phrasing",
            )
        )
    return checked, flagged


def validate_report(
    report: ReportPayload,
    allowed_values: list[float],
    valid_chunk_ids: set[str],
    rel_tol: float = 0.005,
) -> ValidationResult:
    """Validate every number, citation, and compliance rule on a generated report.

    Mutates claim ``unverified`` flags in place when a claim fails checks.
    """
    findings: list[ValidationFinding] = []
    expanded = _expand_allowed_values(allowed_values)
    total_checked = 0
    total_flagged = 0

    c, f = _check_text_block(report.headline, "headline", expanded, rel_tol, findings)
    total_checked += c
    total_flagged += f

    for idx, driver in enumerate(report.drivers):
        loc = f"drivers[{idx}]"
        c, f = _check_text_block(driver.claim, loc, expanded, rel_tol, findings)
        total_checked += c
        total_flagged += f
        if f > 0:
            driver.unverified = True
        if not driver.citations:
            driver.unverified = True
            findings.append(
                ValidationFinding(
                    code="MISSING_CITATION",
                    severity="error",
                    location=loc,
                    detail="Driver claim lacks at least one retrieved chunk_id citation",
                )
            )
        else:
            invalid = [cid for cid in driver.citations if cid not in valid_chunk_ids]
            if invalid:
                driver.unverified = True
                findings.append(
                    ValidationFinding(
                        code="INVALID_CITATION",
                        severity="error",
                        location=loc,
                        detail=f"Unknown citation chunk_id(s): {invalid}",
                    )
                )

    for idx, risk in enumerate(report.risks):
        loc = f"risks[{idx}]"
        c, f = _check_text_block(risk.claim, loc, expanded, rel_tol, findings)
        total_checked += c
        total_flagged += f
        if f > 0:
            risk.unverified = True
        if not risk.citations:
            risk.unverified = True
            findings.append(
                ValidationFinding(
                    code="MISSING_CITATION",
                    severity="error",
                    location=loc,
                    detail="Risk claim lacks at least one retrieved chunk_id citation",
                )
            )
        else:
            invalid = [cid for cid in risk.citations if cid not in valid_chunk_ids]
            if invalid:
                risk.unverified = True
                findings.append(
                    ValidationFinding(
                        code="INVALID_CITATION",
                        severity="error",
                        location=loc,
                        detail=f"Unknown citation chunk_id(s): {invalid}",
                    )
                )

    for idx, caveat in enumerate(report.caveats):
        c, f = _check_text_block(caveat, f"caveats[{idx}]", expanded, rel_tol, findings)
        total_checked += c
        total_flagged += f

    return ValidationResult(
        is_valid=len(findings) == 0,
        findings=findings,
        checked_numbers=total_checked,
        flagged_numbers=total_flagged,
    )
