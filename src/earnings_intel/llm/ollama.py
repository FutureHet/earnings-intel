"""Local Ollama HTTP client for zero-cost inference."""

from __future__ import annotations

import httpx

from earnings_intel.llm.base import LLMResponse


class OllamaClient:
    """Calls a local Ollama server's /api/chat endpoint."""

    def __init__(
        self,
        model: str = "llama3.1:8b",
        base_url: str = "http://localhost:11434",
        timeout_seconds: float = 120.0,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self._model = model
        self._base_url = base_url.rstrip("/")
        self._timeout = timeout_seconds
        self._transport = transport

    def generate(self, system_prompt: str, user_prompt: str) -> LLMResponse:
        url = f"{self._base_url}/api/chat"
        body = {
            "model": self._model,
            "stream": False,
            "format": "json",
            "options": {"temperature": 0.0},
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        }
        with httpx.Client(timeout=self._timeout, transport=self._transport) as client:
            resp = client.post(url, json=body)
            resp.raise_for_status()
            data = resp.json()

        text = str(data.get("message", {}).get("content", ""))
        in_tok = int(data.get("prompt_eval_count", 0))
        out_tok = int(data.get("eval_count", 0))
        return LLMResponse(
            text=text,
            model=self._model,
            provider="ollama",
            input_tokens=in_tok,
            output_tokens=out_tok,
            estimated_cost_usd=0.0,
        )
