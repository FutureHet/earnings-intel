"""End-to-end period report generator connecting metrics, retrieval, LLM, and validator."""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

from earnings_intel import DISCLAIMER
from earnings_intel.analysis.schemas import ReportPayload
from earnings_intel.analysis.validator import validate_report
from earnings_intel.llm.base import LLMClient
from earnings_intel.llm.prompts import SYSTEM_PROMPT, build_report_user_prompt
from earnings_intel.logging_utils import timed_stage
from earnings_intel.retrieval.search import RetrievedChunk
from earnings_intel.xbrl.metrics import PeriodMetrics

RetrieverFn = Callable[[str], list[RetrievedChunk]]


def select_notable_changes(
    metrics: PeriodMetrics,
    growth_threshold: float = 0.10,
    margin_bps_threshold: int = 150,
) -> list[str]:
    """Identify metrics moving beyond configured thresholds (deterministic selection)."""
    notable: list[str] = []
    for key, mv in metrics.metrics.items():
        if mv.value is None:
            continue
        if (key.endswith("_yoy") and abs(mv.value) >= growth_threshold) or (
            key.endswith("_yoy_bps") and abs(mv.value) >= margin_bps_threshold
        ):
            notable.append(key)
    if not notable:
        # Always prioritize headline income/cash flow metrics when movements are muted.
        for fallback in ("revenue", "operating_income", "net_income", "free_cash_flow"):
            fallback_mv = metrics.metrics.get(fallback)
            if fallback_mv is not None and fallback_mv.value is not None:
                notable.append(fallback)
    return notable


def _build_queries_for_changes(metrics: PeriodMetrics, notable: list[str]) -> list[str]:
    queries: list[str] = []
    for key in notable[:3]:
        clean = key.replace("_yoy_bps", "").replace("_yoy", "").replace("_", " ")
        queries.append(f"{metrics.ticker} {metrics.period_label} {clean} drivers changes")
    queries.append(f"{metrics.ticker} {metrics.period_label} key risk factors")
    return queries


def generate_report(
    metrics: PeriodMetrics,
    retrieve_fn: RetrieverFn,
    llm_client: LLMClient,
    *,
    growth_threshold: float = 0.10,
    margin_bps_threshold: int = 150,
    rel_tol: float = 0.005,
) -> dict[str, Any]:
    """Generate a validated, cited JSON report with timings and token/cost metadata."""
    timings_ms: dict[str, float] = {}

    with timed_stage(timings_ms, "select_changes"):
        notable = select_notable_changes(metrics, growth_threshold, margin_bps_threshold)
        queries = _build_queries_for_changes(metrics, notable)

    with timed_stage(timings_ms, "retrieve"):
        seen_ids: set[str] = set()
        passages: list[RetrievedChunk] = []
        for q in queries:
            for chunk in retrieve_fn(q):
                if chunk.chunk_id not in seen_ids:
                    seen_ids.add(chunk.chunk_id)
                    passages.append(chunk)

    with timed_stage(timings_ms, "llm_generate"):
        user_prompt = build_report_user_prompt(metrics, notable, passages)
        llm_resp = llm_client.generate(SYSTEM_PROMPT, user_prompt)
        parsed = ReportPayload.model_validate(json.loads(llm_resp.text))

    with timed_stage(timings_ms, "validate"):
        validation = validate_report(
            parsed,
            allowed_values=metrics.allowed_values(),
            valid_chunk_ids={p.chunk_id for p in passages},
            rel_tol=rel_tol,
        )

    return {
        "ticker": metrics.ticker,
        "cik": metrics.cik,
        "period": metrics.period_label,
        "as_of": metrics.as_of.isoformat() if metrics.as_of else None,
        "notable_metrics": notable,
        "report": parsed.model_dump(),
        "validation": validation.model_dump(),
        "metrics": metrics.to_dict()["metrics"],
        "sources": [p.to_dict() for p in passages],
        "metadata": {
            "provider": llm_resp.provider,
            "model": llm_resp.model,
            "input_tokens": llm_resp.input_tokens,
            "output_tokens": llm_resp.output_tokens,
            "estimated_cost_usd": llm_resp.estimated_cost_usd,
            "timings_ms": timings_ms,
        },
        "disclaimer": DISCLAIMER,
    }
