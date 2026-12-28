"""Cross-company comparative Q&A synthesis with multi-issuer numeric & citation validation."""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

from earnings_intel import DISCLAIMER
from earnings_intel.analysis.schemas import ReportPayload
from earnings_intel.analysis.validator import validate_report
from earnings_intel.llm.base import LLMClient
from earnings_intel.llm.prompts import SYSTEM_PROMPT
from earnings_intel.logging_utils import timed_stage
from earnings_intel.retrieval.search import RetrievedChunk
from earnings_intel.xbrl.metrics import PeriodMetrics


def _build_comparative_prompt(
    question: str,
    metrics_by_ticker: dict[str, PeriodMetrics],
    passages: list[RetrievedChunk],
) -> str:
    lines: list[str] = [
        f"COMPARATIVE QUESTION: {question}",
        f"COMPANIES: {', '.join(metrics_by_ticker.keys())}",
        "",
        "METRICS (exact computed values from SEC XBRL - do not invent new numbers):",
    ]
    key_subset = (
        "revenue",
        "revenue_yoy",
        "operating_margin",
        "net_margin",
        "free_cash_flow",
        "diluted_eps",
    )
    for ticker, pm in metrics_by_ticker.items():
        lines.append(f"--- {ticker} ({pm.period_label}) ---")
        for k in key_subset:
            mv = pm.metrics.get(k)
            if mv is not None and mv.value is not None:
                lines.append(f"{ticker.lower()}_{k}: {mv.value} {mv.unit}")

    lines.extend(["", "PASSAGES (cite exact chunk_id values):"])
    for p in passages:
        lines.append(f"[CHUNK: {p.chunk_id}] (ticker={p.ticker}, section={p.section})")
        lines.append(p.content[:900])
        lines.append("")
    return "\n".join(lines)


def generate_comparative_report(
    *,
    question: str,
    metrics_by_ticker: dict[str, PeriodMetrics],
    retrieve_per_ticker: Callable[[str, str], list[RetrievedChunk]],
    llm_client: LLMClient,
    rel_tol: float = 0.005,
) -> dict[str, Any]:
    """Generate a cross-company comparative synthesis validated across all issuers' XBRL values."""
    timings_ms: dict[str, float] = {}
    passages: list[RetrievedChunk] = []
    seen: set[str] = set()

    with timed_stage(timings_ms, "retrieve_multi"):
        for ticker in metrics_by_ticker:
            for hit in retrieve_per_ticker(ticker, question):
                if hit.chunk_id not in seen:
                    seen.add(hit.chunk_id)
                    passages.append(hit)

    with timed_stage(timings_ms, "llm_generate"):
        prompt = _build_comparative_prompt(question, metrics_by_ticker, passages)
        llm_resp = llm_client.generate(SYSTEM_PROMPT, prompt)
        parsed = ReportPayload.model_validate(json.loads(llm_resp.text))

    allowed_values: list[float] = []
    for pm in metrics_by_ticker.values():
        allowed_values.extend(pm.allowed_values())

    with timed_stage(timings_ms, "validate"):
        validation = validate_report(
            parsed,
            allowed_values=allowed_values,
            valid_chunk_ids={p.chunk_id for p in passages},
            rel_tol=rel_tol,
        )

    return {
        "question": question,
        "tickers": list(metrics_by_ticker.keys()),
        "report": parsed.model_dump(),
        "validation": validation.model_dump(),
        "comparison_table": [
            {
                "ticker": tk,
                "period": pm.period_label,
                "revenue": pm.metrics["revenue"].value,
                "revenue_yoy": pm.metrics["revenue_yoy"].value,
                "operating_margin": pm.metrics["operating_margin"].value,
                "net_margin": pm.metrics["net_margin"].value,
                "free_cash_flow": pm.metrics["free_cash_flow"].value,
                "diluted_eps": pm.metrics["diluted_eps"].value,
            }
            for tk, pm in metrics_by_ticker.items()
        ],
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
