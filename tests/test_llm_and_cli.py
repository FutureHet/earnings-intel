"""Unit tests for LLM HTTP providers, logging utilities, and CLI configuration."""

from __future__ import annotations

import json
import logging
from pathlib import Path
from unittest.mock import patch

import httpx
import pytest

from earnings_intel.api.app import _build_llm
from earnings_intel.cli import _load_seed_config
from earnings_intel.cli import main as cli_main
from earnings_intel.config import Settings
from earnings_intel.llm import (
    AnthropicClient,
    FakeLLM,
    OllamaClient,
    OpenAICompatibleClient,
)
from earnings_intel.logging_utils import JsonLogFormatter, configure_logging, timed_stage


def test_openai_compatible_client_parses_chat_completion() -> None:
    captured: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["auth"] = request.headers.get("Authorization")
        captured["body"] = json.loads(request.content.decode("utf-8"))
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": '{"headline":"ok"}'}}],
                "usage": {"prompt_tokens": 200, "completion_tokens": 50},
            },
        )

    client = OpenAICompatibleClient(
        api_key="sk-test",
        model="gpt-4o-mini",
        base_url="https://api.openai.com/v1/",
        transport=httpx.MockTransport(handler),
    )
    resp = client.generate("sys prompt", "user prompt")
    assert captured["url"] == "https://api.openai.com/v1/chat/completions"
    assert captured["auth"] == "Bearer sk-test"
    assert resp.provider == "openai"
    assert resp.text == '{"headline":"ok"}'
    assert resp.input_tokens == 200
    assert resp.output_tokens == 50
    assert resp.estimated_cost_usd > 0.0


def test_openai_and_anthropic_require_api_keys() -> None:
    with pytest.raises(ValueError, match="OPENAI_API_KEY"):
        OpenAICompatibleClient(api_key="")
    with pytest.raises(ValueError, match="ANTHROPIC_API_KEY"):
        AnthropicClient(api_key="")


def test_anthropic_client_parses_messages_response() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["x-api-key"] == "ant-key"
        assert request.headers["anthropic-version"] == "2023-06-01"
        return httpx.Response(
            200,
            json={
                "content": [{"type": "text", "text": '{"headline":"anthropic"}'}],
                "usage": {"input_tokens": 100, "output_tokens": 40},
            },
        )

    client = AnthropicClient(
        api_key="ant-key",
        model="claude-sonnet-4-20250514",
        transport=httpx.MockTransport(handler),
    )
    resp = client.generate("sys", "user")
    assert resp.provider == "anthropic"
    assert resp.text == '{"headline":"anthropic"}'
    assert resp.input_tokens == 100
    assert resp.output_tokens == 40
    assert resp.estimated_cost_usd == round((100 * 3.0 + 40 * 15.0) / 1e6, 6)


def test_ollama_client_parses_local_chat_response() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert str(request.url) == "http://localhost:11434/api/chat"
        return httpx.Response(
            200,
            json={
                "message": {"content": '{"headline":"ollama"}'},
                "prompt_eval_count": 80,
                "eval_count": 30,
            },
        )

    client = OllamaClient(
        model="llama3.1:8b",
        transport=httpx.MockTransport(handler),
    )
    resp = client.generate("sys", "user")
    assert resp.provider == "ollama"
    assert resp.text == '{"headline":"ollama"}'
    assert resp.input_tokens == 80
    assert resp.output_tokens == 30
    assert resp.estimated_cost_usd == 0.0


def test_build_llm_dispatches_all_providers() -> None:
    assert isinstance(_build_llm(Settings(llm_provider="fake")), FakeLLM)
    assert isinstance(
        _build_llm(Settings(llm_provider="anthropic", anthropic_api_key="k")),
        AnthropicClient,
    )
    assert isinstance(
        _build_llm(Settings(llm_provider="openai", openai_api_key="k")),
        OpenAICompatibleClient,
    )
    assert isinstance(_build_llm(Settings(llm_provider="ollama")), OllamaClient)


def test_logging_formatter_and_timed_stage() -> None:
    configure_logging("INFO")
    formatter = JsonLogFormatter()
    record = logging.LogRecord(
        name="earnings_intel.test",
        level=logging.INFO,
        pathname=__file__,
        lineno=10,
        msg="hello %s",
        args=("world",),
        exc_info=None,
    )
    record.extra_fields = {"stage": "unit"}
    parsed = json.loads(formatter.format(record))
    assert parsed["message"] == "hello world"
    assert parsed["stage"] == "unit"

    timings: dict[str, float] = {}
    with timed_stage(timings, "parse"):
        _ = sum(range(50))
    assert "parse" in timings and timings["parse"] >= 0.0


def test_cli_load_seed_config_and_dispatch(tmp_path: Path) -> None:
    cfg = tmp_path / "seed.yaml"
    cfg.write_text(
        "tickers:\n  - symbol: AAPL\n    sector: technology\n"
        "forms: ['10-K']\nmax_filings_per_company: 2\n",
        encoding="utf-8",
    )
    tickers, forms, max_filings = _load_seed_config(cfg)
    assert tickers[0]["symbol"] == "AAPL"
    assert forms == ("10-K",)
    assert max_filings == 2

    with (
        patch("sys.argv", ["earnings-intel", "seed", "--config", str(cfg)]),
        patch("earnings_intel.cli._run_ingest") as mock_ingest,
    ):
        cli_main()
        mock_ingest.assert_called_once_with(cfg)
