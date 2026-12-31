"""Unit tests for Phase 4 (market data & valuation) and Phase 5 (Form 4, comparative Q&A, SSE)."""

from __future__ import annotations

from collections.abc import Generator
from datetime import date
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import httpx
from fastapi.testclient import TestClient

from earnings_intel.analysis.valuation import compute_valuation
from earnings_intel.api.app import create_app
from earnings_intel.db.session import get_session
from earnings_intel.sources.insiders import parse_form4_from_submissions
from earnings_intel.sources.market import (
    PriceBar,
    StooqMarketAdapter,
    YahooChartMarketAdapter,
    parse_stooq_csv,
    parse_yahoo_chart_json,
)
from earnings_intel.xbrl.metrics import MetricValue, PeriodMetrics


def _build_snapshot_client() -> TestClient:
    app = create_app()
    offline_session = MagicMock()
    offline_session.execute.side_effect = RuntimeError("postgres offline")

    def _override() -> Generator[Any, None, None]:
        yield offline_session

    app.dependency_overrides[get_session] = _override
    return TestClient(app)


def test_stooq_parser_adapter_and_valuation_multiples(tmp_path: Path) -> None:
    sample_csv = (
        "Date,Open,High,Low,Close,Volume\n"
        "2026-11-02,220.0,225.0,219.0,224.0,1000000\n"
        "2026-11-03,225.0,232.0,224.0,230.0,1200000\n"
        "2026-11-04,230.0,236.0,229.0,235.0,1100000\n"
        "2026-11-09,236.0,242.0,235.0,241.5,950000\n"
    )
    bars = parse_stooq_csv(sample_csv, as_of=date(2026, 11, 4))
    assert len(bars) == 3
    assert bars[-1].close == 235.0

    class _FakeTransport:
        def __init__(self) -> None:
            self.calls = 0

        def get(self, url: str, headers: dict[str, str], timeout: float) -> httpx.Response:
            self.calls += 1
            return httpx.Response(200, text=sample_csv, request=httpx.Request("GET", url))

    tr = _FakeTransport()
    adapter = StooqMarketAdapter(cache_dir=tmp_path, max_rps=100.0, transport=tr)
    first = adapter.fetch_daily_bars("AAPL")
    second = adapter.fetch_daily_bars("AAPL")
    assert len(first) == 4 and len(second) == 4
    assert tr.calls == 1  # Disk cache hit on second call

    pm = PeriodMetrics(
        ticker="AAPL",
        cik="0000320193",
        fiscal_year=2026,
        fiscal_period="FY",
        as_of=date(2026, 11, 10),
        metrics={
            "revenue": MetricValue(
                400_000_000_000.0, "USD", "FY2026-FY", filed_date=date(2026, 11, 3)
            ),
            "operating_income": MetricValue(120_000_000_000.0, "USD", "FY2026-FY"),
            "net_income": MetricValue(100_000_000_000.0, "USD", "FY2026-FY"),
            "diluted_eps": MetricValue(10.0, "USD/shares", "FY2026-FY"),
            "free_cash_flow": MetricValue(95_000_000_000.0, "USD", "FY2026-FY"),
            "cash": MetricValue(50_000_000_000.0, "USD", "FY2026-FY"),
            "total_debt": MetricValue(100_000_000_000.0, "USD", "FY2026-FY"),
        },
    )
    val = compute_valuation(
        pm,
        [
            PriceBar(date(2026, 11, 2), 220, 225, 219, 224, 100),
            PriceBar(date(2026, 11, 3), 225, 232, 224, 230, 100),
            PriceBar(date(2026, 11, 4), 230, 236, 229, 235, 100),
        ],
    )
    assert val.shares_used == 10_000_000_000.0
    assert val.market_cap == 2_350_000_000_000.0
    assert val.enterprise_value == 2_400_000_000_000.0
    assert val.pe_ratio == 23.5
    assert val.ev_to_revenue == 6.0
    assert val.filing_reaction["t0_close"] == 230.0
    assert val.filing_reaction["t1_ret"] == round((235.0 - 230.0) / 230.0, 4)


def test_yahoo_chart_parser_and_cached_adapter(tmp_path: Path) -> None:
    payload: dict[str, Any] = {
        "chart": {
            "result": [
                {
                    "timestamp": [1793577600, 1793664000, 1793750400],
                    "indicators": {
                        "quote": [
                            {
                                "open": [220.0, 224.0, None],
                                "high": [225.0, 229.0, None],
                                "low": [219.0, 223.0, None],
                                "close": [224.5, 228.0, None],
                                "volume": [1000, 1500, None],
                            }
                        ]
                    },
                }
            ]
        }
    }
    bars = parse_yahoo_chart_json(payload)
    assert len(bars) == 2
    assert bars[0].close == 224.5
    assert bars[1].close == 228.0
    assert parse_yahoo_chart_json({"chart": {"result": []}}) == []

    # Respect as_of cutoff
    cutoff_bars = parse_yahoo_chart_json(payload, as_of=bars[0].trade_date)
    assert len(cutoff_bars) == 1

    class _FakeYahooTransport:
        def __init__(self) -> None:
            self.calls = 0

        def get(self, url: str, headers: dict[str, str], timeout: float) -> httpx.Response:
            self.calls += 1
            return httpx.Response(200, json=payload, request=httpx.Request("GET", url))

    tr = _FakeYahooTransport()
    adapter = YahooChartMarketAdapter(cache_dir=tmp_path, max_rps=100.0, transport=tr)
    first = adapter.fetch_daily_bars("AAPL")
    second = adapter.fetch_daily_bars("AAPL")
    assert len(first) == 2 and len(second) == 2
    assert tr.calls == 1


def test_parse_form4_insiders_with_as_of() -> None:
    subs = {
        "filings": {
            "recent": {
                "form": ["4", "8-K", "4/A"],
                "accessionNumber": [
                    "0000320193-26-000101",
                    "0000320193-26-000100",
                    "0000320193-26-000090",
                ],
                "filingDate": ["2026-11-15", "2026-11-01", "2026-10-10"],
                "reportDate": ["2026-11-13", "2026-11-01", "2026-10-08"],
                "primaryDocument": ["xslF345X05/form4.xml", "8k.htm", "form4a.xml"],
            }
        }
    }
    all_f4 = parse_form4_from_submissions("AAPL", "320193", subs)
    assert len(all_f4) == 2
    assert all_f4[0].primary_document == "form4.xml"
    earlier = parse_form4_from_submissions("AAPL", "320193", subs, as_of=date(2026, 11, 1))
    assert len(earlier) == 1


def test_phase4_and_5_api_endpoints() -> None:
    client = _build_snapshot_client()

    val = client.get(
        "/v1/valuation",
        params={"ticker": "AAPL", "fiscal_year": 2026, "fiscal_period": "FY"},
    )
    assert val.status_code == 200
    v_json = val.json()
    assert v_json["price_source"] == "snapshot"
    assert v_json["close_price"] is not None
    assert v_json["market_cap"] is not None
    assert v_json["pe_ratio"] is not None

    ins = client.get("/v1/insiders", params={"ticker": "AAPL", "limit": 5})
    assert ins.status_code == 200
    assert ins.json()["source"] == "snapshot"
    assert ins.json()["count"] == 5

    qa = client.post(
        "/v1/compare/qa",
        json={
            "tickers": ["AAPL", "MSFT", "META"],
            "question": "Compare AI investments, data center costs, and revenue growth.",
        },
    )
    assert qa.status_code == 200
    body = qa.json()
    assert body["tickers"] == ["AAPL", "MSFT", "META"]
    assert len(body["comparison_table"]) == 3
    assert body["validation"]["is_valid"] is True

    sse = client.post(
        "/v1/reports/stream",
        json={"ticker": "AAPL", "fiscal_year": 2026, "fiscal_period": "FY"},
    )
    assert sse.status_code == 200
    assert "text/event-stream" in sse.headers["content-type"]
    assert "event: stage" in sse.text
    assert "event: report" in sse.text
    assert "event: done" in sse.text
