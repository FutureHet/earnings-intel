"""Deterministic FakeLLM used in unit tests, CI, and regression-gated eval runs."""

from __future__ import annotations

import json
import re

from earnings_intel.llm.base import LLMResponse

_CHUNK_ID_RE = re.compile(r"\[CHUNK:\s*([^\]]+)\]")
_METRIC_LINE_RE = re.compile(r"^([a-z0-9_]+):\s*(-?[0-9]+(?:\.[0-9]+)?)\s*(.*)$")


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

        chunk_ids = _CHUNK_ID_RE.findall(user_prompt)
        metric_lines: list[tuple[str, str]] = []
        for line in user_prompt.splitlines():
            m = _METRIC_LINE_RE.match(line.strip())
            if m:
                metric_lines.append((m.group(1), m.group(2)))

        primary_citation = [chunk_ids[0].strip()] if chunk_ids else []
        risk_citation = [chunk_ids[-1].strip()] if chunk_ids else []

        drivers = []
        if metric_lines:
            name, val = metric_lines[0]
            drivers.append(
                {
                    "claim": f"Reported {name} of {val} supported by filing disclosures.",
                    "metric_refs": [name],
                    "citations": primary_citation,
                }
            )
        elif primary_citation:
            drivers.append(
                {
                    "claim": "Operating performance drivers reflect disclosed filing commentary.",
                    "metric_refs": [],
                    "citations": primary_citation,
                }
            )

        risks = []
        if risk_citation:
            risks.append(
                {
                    "claim": (
                        "Key disclosed operational and macro risks remain noted in the filing."
                    ),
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
