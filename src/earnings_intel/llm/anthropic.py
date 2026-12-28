"""Anthropic Messages API HTTP client (no heavy vendor SDK required)."""

from __future__ import annotations

import httpx

from earnings_intel.llm.base import LLMResponse

# Approximate per-1M token pricing metadata (informational only).
_DEFAULT_INPUT_COST_PER_M = 3.0
_DEFAULT_OUTPUT_COST_PER_M = 15.0


class AnthropicClient:
    """Calls Anthropic's /v1/messages endpoint over httpx."""

    def __init__(
        self,
        api_key: str,
        model: str = "claude-sonnet-4-20250514",
        base_url: str = "https://api.anthropic.com",
        timeout_seconds: float = 60.0,
        max_tokens: int = 1200,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        if not api_key:
            raise ValueError("ANTHROPIC_API_KEY is required when LLM_PROVIDER=anthropic")
        self._api_key = api_key
        self._model = model
        self._base_url = base_url.rstrip("/")
        self._timeout = timeout_seconds
        self._max_tokens = max_tokens
        self._transport = transport

    def generate(self, system_prompt: str, user_prompt: str) -> LLMResponse:
        url = f"{self._base_url}/v1/messages"
        headers = {
            "x-api-key": self._api_key,
            "anthropic-version": "2023-06-01",
            "content-type": "application/json",
        }
        body = {
            "model": self._model,
            "max_tokens": self._max_tokens,
            "temperature": 0.0,
            "system": system_prompt,
            "messages": [{"role": "user", "content": user_prompt}],
        }
        with httpx.Client(timeout=self._timeout, transport=self._transport) as client:
            resp = client.post(url, headers=headers, json=body)
            resp.raise_for_status()
            data = resp.json()

        parts = [b.get("text", "") for b in data.get("content", []) if b.get("type") == "text"]
        usage = data.get("usage", {})
        in_tok = int(usage.get("input_tokens", 0))
        out_tok = int(usage.get("output_tokens", 0))
        cost = (in_tok * _DEFAULT_INPUT_COST_PER_M + out_tok * _DEFAULT_OUTPUT_COST_PER_M) / 1e6
        return LLMResponse(
            text="".join(parts),
            model=self._model,
            provider="anthropic",
            input_tokens=in_tok,
            output_tokens=out_tok,
            estimated_cost_usd=round(cost, 6),
        )
