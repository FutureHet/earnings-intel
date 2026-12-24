"""Prompt templates enforcing grounded, non-advisory SEC commentary."""

from __future__ import annotations

from earnings_intel.retrieval.search import RetrievedChunk
from earnings_intel.xbrl.metrics import PeriodMetrics

SYSTEM_PROMPT = """You are a factual financial-filing analyst summarizing SEC filings.
STRICT RULES:
1. NEVER compute, invent, estimate, or alter any financial number. Only repeat numbers
   present verbatim in the provided METRICS block.
2. Every driver claim and risk claim MUST cite at least one valid [CHUNK: ...] ID from
   the provided PASSAGES block.
3. Do NOT include investment advice or any buy/sell/hold/target-price recommendation.
4. Output ONLY valid JSON matching this schema:
{
  "headline": "string",
  "drivers": [{"claim": "string", "metric_refs": ["metric_name"], "citations": ["chunk_id"]}],
  "risks": [{"claim": "string", "citations": ["chunk_id"]}],
  "caveats": ["string"]
}"""


def build_report_user_prompt(
    metrics: PeriodMetrics,
    notable_keys: list[str],
    passages: list[RetrievedChunk],
) -> str:
    """Format verified metrics and retrieved passages into the LLM user prompt."""
    lines: list[str] = [
        f"COMPANY: {metrics.ticker} (CIK {metrics.cik})",
        f"PERIOD: {metrics.period_label}",
        "",
        "METRICS (exact computed values from SEC XBRL - do not invent new numbers):",
    ]
    ordered_keys = notable_keys + [k for k in metrics.metrics if k not in notable_keys]
    for key in ordered_keys:
        mv = metrics.metrics[key]
        if mv.value is None:
            lines.append(f"{key}: null (reason={mv.reason_code})")
        else:
            lines.append(f"{key}: {mv.value} {mv.unit} [tag={mv.source_tag}]")

    lines.extend(["", "PASSAGES (cite exact chunk_id values):"])
    for p in passages:
        lines.append(f"[CHUNK: {p.chunk_id}] (section={p.section}, filed={p.filed_date})")
        lines.append(p.content[:1200])
        lines.append("")
    return "\n".join(lines)
