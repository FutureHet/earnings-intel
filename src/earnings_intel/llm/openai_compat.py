"""OpenAI-compatible Chat Completions HTTP client (OpenAI, vLLM, Together, Groq, LiteLLM)."""

from __future__ import annotations

from typing import Any

import httpx

from earnings_intel.llm.base import LLMResponse

_DEFAULT_INPUT_COST_PER_M = 0.15
_DEFAULT_OUTPUT_COST_PER_M = 0.60


class OpenAICompatibleClient:
    """Calls an OpenAI-compatible /chat/completions endpoint over httpx."""

    def __init__(
        self,
        api_key: str,
        model: str = "gpt-4o-mini",
        base_url: str = "https://api.openai.com/v1",
        timeout_seconds: float = 60.0,
        max_tokens: int = 1200,
        input_cost_per_m: float = _DEFAULT_INPUT_COST_PER_M,
        output_cost_per_m: float = _DEFAULT_OUTPUT_COST_PER_M,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        if not api_key:
            raise ValueError("OPENAI_API_KEY is required when LLM_PROVIDER=openai")
        self._api_key = api_key
        self._model = model
        self._base_url = base_url.rstrip("/")
        self._timeout = timeout_seconds
        self._max_tokens = max_tokens
        self._in_cost = input_cost_per_m
        self._out_cost = output_cost_per_m
        self._transport = transport

    def generate(self, system_prompt: str, user_prompt: str) -> LLMResponse:
        url = f"{self._base_url}/chat/completions"
        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "Content-Type": "application/json",
        }
        body: dict[str, Any] = {
            "model": self._model,
            "max_tokens": self._max_tokens,
            "temperature": 0.0,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        }
        with httpx.Client(timeout=self._timeout, transport=self._transport) as client:
            resp = client.post(url, headers=headers, json=body)
            resp.raise_for_status()
            data: dict[str, Any] = resp.json()

        choices = data.get("choices", [])
        text = ""
        if choices and isinstance(choices[0], dict):
            msg = choices[0].get("message", {})
            if isinstance(msg, dict):
                text = str(msg.get("content") or "")

        usage = data.get("usage", {})
        in_tok = int(usage.get("prompt_tokens", 0)) if isinstance(usage, dict) else 0
        out_tok = int(usage.get("completion_tokens", 0)) if isinstance(usage, dict) else 0
        cost = (in_tok * self._in_cost + out_tok * self._out_cost) / 1e6
        return LLMResponse(
            text=text,
            model=self._model,
            provider="openai",
            input_tokens=in_tok,
            output_tokens=out_tok,
            estimated_cost_usd=round(cost, 6),
        )
