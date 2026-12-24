"""Unit tests for EDGAR adapter (offline via recorded/synthetic HTTP transport)."""

from __future__ import annotations

import json
from pathlib import Path

import httpx

from earnings_intel.sources.edgar import EdgarAdapter, pad_cik


class _MockTransport:
    def __init__(self, routes: dict[str, bytes]) -> None:
        self._routes = routes
        self.calls: list[str] = []

    def get(self, url: str, headers: dict[str, str], timeout: float) -> httpx.Response:
        self.calls.append(url)
        body = self._routes.get(url)
        if body is None:
            return httpx.Response(404, request=httpx.Request("GET", url))
        return httpx.Response(200, content=body, request=httpx.Request("GET", url))


def test_pad_cik() -> None:
    assert pad_cik(320193) == "0000320193"
    assert pad_cik("0000789019") == "0000789019"


def test_edgar_adapter_retries_on_429(tmp_path: Path) -> None:
    attempts = 0

    class _FlakyTransport:
        def get(self, url: str, headers: dict[str, str], timeout: float) -> httpx.Response:
            nonlocal attempts
            attempts += 1
            if attempts == 1:
                return httpx.Response(429, request=httpx.Request("GET", url))
            body = json.dumps(
                {"0": {"cik_str": 320193, "ticker": "AAPL", "title": "Apple Inc."}}
            ).encode()
            return httpx.Response(200, content=body, request=httpx.Request("GET", url))

    adapter = EdgarAdapter(
        user_agent="test-suite test@example.com",
        cache_dir=tmp_path,
        max_rps=10.0,
        max_retries=2,
        transport=_FlakyTransport(),
    )
    assert adapter.resolve_cik("AAPL") == "0000320193"
    assert attempts == 2


def test_edgar_adapter_offline_and_cached(tmp_path: Path) -> None:
    tickers_payload = {"0": {"cik_str": 320193, "ticker": "AAPL", "title": "Apple Inc."}}
    submissions_payload = {
        "filings": {
            "recent": {
                "form": ["8-K", "10-Q", "10-K"],
                "accessionNumber": [
                    "0000320193-24-000001",
                    "0000320193-24-000002",
                    "0000320193-24-000003",
                ],
                "filingDate": ["2024-01-15", "2024-05-03", "2024-11-01"],
                "reportDate": ["2024-01-15", "2024-03-30", "2024-09-28"],
                "primaryDocument": ["f8k.htm", "aapl-20240330.htm", "aapl-20240928.htm"],
            }
        }
    }
    transport = _MockTransport(
        {
            "https://www.sec.gov/files/company_tickers.json": json.dumps(tickers_payload).encode(),
            "https://data.sec.gov/submissions/CIK0000320193.json": json.dumps(
                submissions_payload
            ).encode(),
        }
    )
    adapter = EdgarAdapter(
        user_agent="test-suite test@example.com",
        cache_dir=tmp_path,
        max_rps=10.0,
        transport=transport,
    )
    assert adapter.resolve_cik("aapl") == "0000320193"
    filings = adapter.list_filings("AAPL", forms=("10-K", "10-Q"), limit=5)
    assert [f.form for f in filings] == ["10-Q", "10-K"]
    assert filings[0].accession == "0000320193-24-000002"

    # Second call hits disk cache, no new HTTP calls
    calls_before = len(transport.calls)
    _ = adapter.list_filings("AAPL", forms=("10-K", "10-Q"), limit=5)
    assert len(transport.calls) == calls_before
