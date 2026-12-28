"""Evaluation metrics: numeric accuracy, recall@k, MRR, citation P/R, faithfulness, catch rate."""

from __future__ import annotations

import json
import math
import re
from collections.abc import Sequence

from earnings_intel.analysis.schemas import ReportPayload
from earnings_intel.analysis.validator import validate_report
from earnings_intel.llm.base import LLMClient

_WORD_RE = re.compile(r"[a-z0-9]+")
_STOPWORDS = frozenset(
    {
        "about",
        "across",
        "after",
        "also",
        "amid",
        "attributed",
        "because",
        "between",
        "company",
        "compared",
        "continued",
        "disclosed",
        "driven",
        "during",
        "filing",
        "filings",
        "fiscal",
        "from",
        "into",
        "management",
        "noted",
        "other",
        "over",
        "period",
        "primarily",
        "quarter",
        "reflect",
        "reflecting",
        "remain",
        "reported",
        "results",
        "supported",
        "that",
        "their",
        "there",
        "these",
        "this",
        "through",
        "under",
        "were",
        "which",
        "while",
        "with",
        "year",
    }
)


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
        prec = 0.0 if not cited else len(cited & required) / len(cited)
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
    """Deterministic lexical grounding check requiring non-trivial content-token overlap."""
    raw_tokens = [tok for tok in _WORD_RE.findall(claim.lower()) if len(tok) > 3]
    claim_tokens = {tok for tok in raw_tokens if tok not in _STOPWORDS}
    if not claim_tokens:
        return bool(evidence_passages)
    evidence_tokens = {
        tok
        for p in evidence_passages
        for tok in _WORD_RE.findall(p.lower())
        if len(tok) > 3 and tok not in _STOPWORDS
    }
    overlap = len(claim_tokens & evidence_tokens) / len(claim_tokens)
    return overlap >= min_token_overlap


def llm_judge_claim_faithfulness(
    claim: str,
    evidence_passages: Sequence[str],
    llm_client: LLMClient,
) -> bool:
    """Optional LLM-as-a-judge entailment check behind ``--llm-judge`` flag."""
    if not evidence_passages:
        return False
    sys_prompt = (
        "You evaluate whether a financial claim is entailed by cited SEC filing passages. "
        'Reply ONLY with JSON: {"faithful": true} or {"faithful": false}.'
    )
    joined = "\n---\n".join(evidence_passages)
    user_prompt = f"CLAIM:\n{claim}\n\nEVIDENCE:\n{joined}"
    resp = llm_client.generate(sys_prompt, user_prompt)
    try:
        parsed = json.loads(resp.text)
        if isinstance(parsed, dict) and "faithful" in parsed:
            return bool(parsed["faithful"])
    except json.JSONDecodeError:
        pass
    return rule_based_claim_faithfulness(claim, evidence_passages)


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
