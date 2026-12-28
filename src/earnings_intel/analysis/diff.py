"""Deterministic filing narrative diffing and XBRL restatement audit engine."""

from __future__ import annotations

import difflib
import re
from dataclasses import dataclass
from datetime import date
from typing import Any

from earnings_intel.xbrl.facts import FactRecord

_SENT_SPLIT_RE = re.compile(r"(?<=[.!?])\s+")
_NORM_RE = re.compile(r"[^a-z0-9]+")


@dataclass(frozen=True)
class RestatementFinding:
    """Detected numeric revision of the same XBRL period across two SEC accessions."""

    ticker: str
    tag: str
    unit: str
    start_date: date | None
    end_date: date
    original_value: float
    restated_value: float
    abs_delta: float
    pct_delta: float | None
    original_filed: date
    restated_filed: date
    original_accession: str
    restated_accession: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "ticker": self.ticker,
            "tag": self.tag,
            "unit": self.unit,
            "start_date": self.start_date.isoformat() if self.start_date else None,
            "end_date": self.end_date.isoformat(),
            "original_value": self.original_value,
            "restated_value": self.restated_value,
            "abs_delta": self.abs_delta,
            "pct_delta": self.pct_delta,
            "original_filed": self.original_filed.isoformat(),
            "restated_filed": self.restated_filed.isoformat(),
            "original_accession": self.original_accession,
            "restated_accession": self.restated_accession,
        }


@dataclass(frozen=True)
class NarrativeDiffResult:
    """Deterministic sentence-level narrative drift comparison between two SEC filings."""

    ticker: str
    section: str
    current_period: str
    baseline_period: str
    similarity_ratio: float
    drift_score: float
    added_sentences: list[str]
    removed_sentences: list[str]
    unchanged_count: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "ticker": self.ticker,
            "section": self.section,
            "current_period": self.current_period,
            "baseline_period": self.baseline_period,
            "similarity_ratio": self.similarity_ratio,
            "drift_score": self.drift_score,
            "added_sentences": self.added_sentences,
            "removed_sentences": self.removed_sentences,
            "unchanged_count": self.unchanged_count,
        }


def detect_restatements(
    ticker: str,
    facts: list[FactRecord],
    *,
    as_of: date | None = None,
    min_rel_change: float = 0.001,
) -> list[RestatementFinding]:
    """Identify XBRL facts whose reported value changed in a later SEC filing."""
    groups: dict[tuple[str, str, date | None, date], list[FactRecord]] = {}
    for f in facts:
        if as_of is not None and f.filed > as_of:
            continue
        key = (f.tag, f.unit, f.start, f.end)
        groups.setdefault(key, []).append(f)

    findings: list[RestatementFinding] = []
    for (tag, unit, start_dt, end_dt), rows in groups.items():
        if len(rows) < 2:
            continue
        ordered = sorted(rows, key=lambda r: (r.filed, r.accession))
        first = ordered[0]
        latest = ordered[-1]
        if first.accession == latest.accession:
            continue
        abs_delta = round(latest.value - first.value, 6)
        if abs(abs_delta) <= max(1e-6, abs(first.value) * min_rel_change):
            continue
        pct_delta = round(abs_delta / abs(first.value), 6) if first.value != 0 else None
        findings.append(
            RestatementFinding(
                ticker=ticker.upper(),
                tag=tag,
                unit=unit,
                start_date=start_dt,
                end_date=end_dt,
                original_value=first.value,
                restated_value=latest.value,
                abs_delta=abs_delta,
                pct_delta=pct_delta,
                original_filed=first.filed,
                restated_filed=latest.filed,
                original_accession=first.accession,
                restated_accession=latest.accession,
            )
        )

    findings.sort(
        key=lambda item: (item.restated_filed, abs(item.pct_delta or 0.0)),
        reverse=True,
    )
    return findings


def _split_sentences(texts: list[str]) -> list[str]:
    out: list[str] = []
    for block in texts:
        for raw in _SENT_SPLIT_RE.split(block.strip()):
            cleaned = " ".join(raw.split())
            if len(cleaned) >= 40:
                out.append(cleaned)
    return out


def compute_narrative_diff(
    *,
    ticker: str,
    section: str,
    current_period: str,
    baseline_period: str,
    current_texts: list[str],
    baseline_texts: list[str],
    max_items: int = 8,
) -> NarrativeDiffResult:
    """Compare two filing sections deterministically to surface new/removed disclosures."""
    cur_sents = _split_sentences(current_texts)
    base_sents = _split_sentences(baseline_texts)

    cur_norm = [_NORM_RE.sub(" ", s.lower()).strip() for s in cur_sents]
    base_norm = [_NORM_RE.sub(" ", s.lower()).strip() for s in base_sents]

    matcher = difflib.SequenceMatcher(a=base_norm, b=cur_norm)
    sim = round(matcher.ratio(), 4)
    drift = round(1.0 - sim, 4)

    base_set = set(base_norm)
    cur_set = set(cur_norm)

    added: list[str] = []
    seen_add: set[str] = set()
    for orig, norm in zip(cur_sents, cur_norm, strict=True):
        if norm not in base_set and norm not in seen_add:
            seen_add.add(norm)
            added.append(orig)
            if len(added) >= max_items:
                break

    removed: list[str] = []
    seen_rem: set[str] = set()
    for orig, norm in zip(base_sents, base_norm, strict=True):
        if norm not in cur_set and norm not in seen_rem:
            seen_rem.add(norm)
            removed.append(orig)
            if len(removed) >= max_items:
                break

    unchanged = len(base_set & cur_set)
    return NarrativeDiffResult(
        ticker=ticker.upper(),
        section=section,
        current_period=current_period,
        baseline_period=baseline_period,
        similarity_ratio=sim,
        drift_score=drift,
        added_sentences=added,
        removed_sentences=removed,
        unchanged_count=unchanged,
    )
