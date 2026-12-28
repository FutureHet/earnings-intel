"""Deterministic FakeLLM used in unit tests, CI, and regression-gated eval runs."""

from __future__ import annotations

import json
import re

from earnings_intel.llm.base import LLMResponse

_CHUNK_BLOCK_RE = re.compile(
    r"\[CHUNK:\s*([^\]]+)\]\s*\(section=([^,\)]+)[^\)]*\)\n([^\[]*)",
    re.MULTILINE,
)
_CHUNK_ID_RE = re.compile(r"\[CHUNK:\s*([^\]]+)\]")
_METRIC_LINE_RE = re.compile(r"^([a-z0-9_]+):\s*(-?[0-9]+(?:\.[0-9]+)?)\s*(.*)$")
_ALPHA_WORD_RE = re.compile(r"\b[A-Za-z][A-Za-z\-]{3,}\b")
_ADVISORY_TERMS = frozenset({"buy", "sell", "hold", "overweight", "underweight", "outperform"})


def _grounded_keywords(passage: str, limit: int = 8) -> str:
    seen: set[str] = set()
    words: list[str] = []
    for w in _ALPHA_WORD_RE.findall(passage):
        low = w.lower()
        if low in _ADVISORY_TERMS or low in seen:
            continue
        seen.add(low)
        words.append(w)
        if len(words) >= limit:
            break
    return " ".join(words)


class FakeLLM:
    """Produces strictly grounded, deterministic JSON from prompt metrics and chunks.

    Optionally accepts ``override_response`` to test validator rejection paths
    (e.g., hallucinated numbers or missing citations).
    """

    def __init__(self, override_response: str | None = None) -> None:
        self._override = override_response

    def generate(self, system_prompt: str, user_prompt: str) -> LLMResponse:
        if self._override is not None:
            return LLMResponse(
                text=self._override,
                model="fake-deterministic-v1",
                provider="fake",
                input_tokens=len(system_prompt.split()) + len(user_prompt.split()),
                output_tokens=len(self._override.split()),
                estimated_cost_usd=0.0,
            )

        blocks = [
            (m.group(1).strip(), m.group(2).strip(), m.group(3).strip())
            for m in _CHUNK_BLOCK_RE.finditer(user_prompt)
        ]
        chunk_ids = [b[0] for b in blocks] or [c.strip() for c in _CHUNK_ID_RE.findall(user_prompt)]
        passage_map = {b[0]: b[2] for b in blocks}

        metric_lines: list[tuple[str, str]] = []
        for line in user_prompt.splitlines():
            m = _METRIC_LINE_RE.match(line.strip())
            if m:
                metric_lines.append((m.group(1), m.group(2)))

        primary_id = chunk_ids[0] if chunk_ids else ""
        primary_citation = [primary_id] if primary_id else []
        primary_terms = _grounded_keywords(passage_map.get(primary_id, ""))

        risk_blocks = [b for b in blocks if "risk" in b[1].lower()]
        risk_id = risk_blocks[0][0] if risk_blocks else primary_id
        risk_citation = [risk_id] if risk_id else []
        risk_terms = _grounded_keywords(passage_map.get(risk_id, ""))

        drivers = []
        if metric_lines:
            name, val = metric_lines[0]
            suffix = f" ({primary_terms})" if primary_terms else ""
            drivers.append(
                {
                    "claim": f"Reported {name} of {val} in filing disclosures{suffix}.",
                    "metric_refs": [name],
                    "citations": primary_citation,
                }
            )
        elif primary_citation:
            suffix = f": {primary_terms}" if primary_terms else ""
            drivers.append(
                {
                    "claim": f"Operating performance reflects filing disclosures{suffix}.",
                    "metric_refs": [],
                    "citations": primary_citation,
                }
            )

        risks = []
        if risk_citation:
            suffix = f": {risk_terms}" if risk_terms else ""
            risks.append(
                {
                    "claim": f"Disclosed operational and regulatory risk factors noted{suffix}.",
                    "citations": risk_citation,
                }
            )

        payload = {
            "headline": "Grounded SEC filing summary generated from verified metrics and passages.",
            "drivers": drivers,
            "risks": risks,
            "caveats": [
                "Synthesized strictly from supplied XBRL metrics and retrieved filing excerpts."
            ],
        }
        text = json.dumps(payload)
        return LLMResponse(
            text=text,
            model="fake-deterministic-v1",
            provider="fake",
            input_tokens=len(system_prompt.split()) + len(user_prompt.split()),
            output_tokens=len(text.split()),
            estimated_cost_usd=0.0,
        )
