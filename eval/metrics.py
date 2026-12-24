"""Evaluation metrics: numeric accuracy, recall@k, MRR, citation P/R, faithfulness, catch rate."""

from __future__ import annotations

import math
from collections.abc import Sequence

from earnings_intel.analysis.schemas import ReportPayload
from earnings_intel.analysis.validator import validate_report


def numeric_accuracy(
    predictions: Sequence[float | None],
    expected: Sequence[float],
    rel_tol: float = 0.005,
) -> float:
    """Fraction of numeric predictions matching expected XBRL ground truth within tolerance."""
    if not expected:
        return 0.0
    hits = 0
    for pred, target in zip(predictions, expected, strict=True):
        if pred is None:
            continue
        if abs(pred - target) <= max(1e-6, abs(target) * rel_tol):
            hits += 1
    return round(hits / len(expected), 4)


def recall_at_k(
    retrieved_lists: Sequence[Sequence[str]],
    relevant_sets: Sequence[set[str]],
    k: int = 8,
) -> float:
    """Mean Recall@k across retrieval queries."""
    if not relevant_sets:
        return 0.0
    total = 0.0
    for retrieved, relevant in zip(retrieved_lists, relevant_sets, strict=True):
        if not relevant:
            continue
        hits = len(set(retrieved[:k]) & relevant)
        total += hits / len(relevant)
    return round(total / len(relevant_sets), 4)


def mean_reciprocal_rank(
    retrieved_lists: Sequence[Sequence[str]],
    relevant_sets: Sequence[set[str]],
) -> float:
    """Mean Reciprocal Rank (MRR) across retrieval queries."""
    if not relevant_sets:
        return 0.0
    total = 0.0
    for retrieved, relevant in zip(retrieved_lists, relevant_sets, strict=True):
        rr = 0.0
        for rank_idx, doc_id in enumerate(retrieved, start=1):
            if doc_id in relevant:
                rr = 1.0 / rank_idx
                break
        total += rr
    return round(total / len(relevant_sets), 4)


def citation_precision_recall(
    cited_sets: Sequence[set[str]],
    required_sets: Sequence[set[str]],
) -> tuple[float, float]:
    """Macro-averaged citation precision and recall across report claims."""
    if not required_sets:
        return (0.0, 0.0)
    prec_sum = 0.0
    rec_sum = 0.0
    for cited, required in zip(cited_sets, required_sets, strict=True):
        if not cited:
            prec = 0.0
        else:
            prec = len(cited & required) / len(cited)
        rec = (len(cited & required) / len(required)) if required else 1.0
        prec_sum += prec
        rec_sum += rec
    n = len(required_sets)
    return (round(prec_sum / n, 4), round(rec_sum / n, 4))


def rule_based_claim_faithfulness(
    claim: str,
    evidence_passages: Sequence[str],
    min_token_overlap: float = 0.25,
) -> bool:
    """Deterministic lexical grounding check requiring non-trivial token overlap."""
    claim_tokens = {tok.lower() for tok in claim.split() if len(tok) > 3}
    if not claim_tokens:
        return True
    evidence_tokens = {tok.lower() for p in evidence_passages for tok in p.split() if len(tok) > 3}
    overlap = len(claim_tokens & evidence_tokens) / len(claim_tokens)
    return overlap >= min_token_overlap


def validator_catch_rate(
    corrupted_reports: Sequence[ReportPayload],
    allowed_value_lists: Sequence[list[float]],
    valid_chunk_id_sets: Sequence[set[str]],
    rel_tol: float = 0.005,
) -> float:
    """Fraction of reports with intentionally wrong numbers caught by the validator."""
    if not corrupted_reports:
        return 0.0
    caught = 0
    for rep, allowed, valid_ids in zip(
        corrupted_reports, allowed_value_lists, valid_chunk_id_sets, strict=True
    ):
        res = validate_report(rep, allowed, valid_ids, rel_tol=rel_tol)
        if any(f.code == "UNVERIFIED_NUMBER" for f in res.findings):
            caught += 1
    return round(caught / len(corrupted_reports), 4)


def safe_drop(current: float, baseline: float) -> float:
    """Return baseline - current (positive means regression)."""
    if math.isnan(current) or math.isnan(baseline):
        return 0.0
    return round(baseline - current, 4)
