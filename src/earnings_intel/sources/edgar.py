"""SEC EDGAR source adapter with fair-access throttling, disk cache, and retries."""

from __future__ import annotations

import json
import logging
import threading
import time
from datetime import date
from pathlib import Path
from typing import Any, Protocol

import httpx

from earnings_intel.sources.base import FilingRecord

logger = logging.getLogger(__name__)

SEC_TICKERS_URL = "https://www.sec.gov/files/company_tickers.json"
SEC_SUBMISSIONS_URL = "https://data.sec.gov/submissions/CIK{cik}.json"
SEC_COMPANY_FACTS_URL = "https://data.sec.gov/api/xbrl/companyfacts/CIK{cik}.json"
SEC_ARCHIVES_DOC_URL = (
    "https://www.sec.gov/Archives/edgar/data/{cik_int}/{accession_nodash}/{primary_doc}"
)


class HttpTransport(Protocol):
    """Minimal HTTP transport protocol so unit tests run offline with recorded fixtures."""

    def get(self, url: str, headers: dict[str, str], timeout: float) -> httpx.Response:
        """Execute a GET request and return an httpx.Response."""


class HttpxTransport:
    """Default synchronous HTTP transport backed by httpx.Client."""

    def __init__(self) -> None:
        self._client = httpx.Client(follow_redirects=True)

    def get(self, url: str, headers: dict[str, str], timeout: float) -> httpx.Response:
        return self._client.get(url, headers=headers, timeout=timeout)

    def close(self) -> None:
        self._client.close()


class RateLimiter:
    """Thread-safe minimum-interval rate limiter enforcing SEC fair-access caps."""

    def __init__(self, max_rps: float = 5.0) -> None:
        if max_rps <= 0:
            raise ValueError("max_rps must be positive")
        self._min_interval = 1.0 / max_rps
        self._lock = threading.Lock()
        self._last_call = 0.0

    def acquire(self) -> None:
        with self._lock:
            now = time.monotonic()
            wait_s = self._min_interval - (now - self._last_call)
            if wait_s > 0:
                time.sleep(wait_s)
            self._last_call = time.monotonic()


def pad_cik(cik: str | int) -> str:
    """Normalize any CIK representation to a zero-padded 10-digit string."""
    digits = "".join(ch for ch in str(cik) if ch.isdigit())
    if not digits:
        raise ValueError(f"Invalid CIK value: {cik!r}")
    return digits.zfill(10)


class EdgarAdapter:
    """SEC EDGAR implementation of SourceAdapter."""

    def __init__(
        self,
        user_agent: str,
        cache_dir: Path,
        max_rps: float = 5.0,
        timeout_seconds: float = 30.0,
        max_retries: int = 4,
        transport: HttpTransport | None = None,
    ) -> None:
        if not user_agent or "@" not in user_agent:
            logger.warning(
                "SEC_USER_AGENT should follow 'Name email@domain.com' for SEC fair-access compliance"
            )
        self._user_agent = user_agent
        self._cache_dir = Path(cache_dir)
        self._cache_dir.mkdir(parents=True, exist_ok=True)
        self._timeout = timeout_seconds
        self._max_retries = max_retries
        self._limiter = RateLimiter(max_rps=max_rps)
        self._transport: HttpTransport = transport or HttpxTransport()
        self._ticker_map: dict[str, str] | None = None

    def _headers(self) -> dict[str, str]:
        return {
            "User-Agent": self._user_agent,
            "Accept-Encoding": "gzip, deflate",
        }

    def _fetch_bytes(self, url: str, cache_path: Path) -> bytes:
        if cache_path.exists():
            return cache_path.read_bytes()

        last_exc: Exception | None = None
        for attempt in range(self._max_retries + 1):
            self._limiter.acquire()
            try:
                resp = self._transport.get(url, headers=self._headers(), timeout=self._timeout)
                if resp.status_code in {429, 500, 502, 503, 504}:
                    raise httpx.HTTPStatusError(
                        f"Retryable status {resp.status_code} for {url}",
                        request=resp.request,
                        response=resp,
                    )
                resp.raise_for_status()
                cache_path.parent.mkdir(parents=True, exist_ok=True)
                cache_path.write_bytes(resp.content)
                return resp.content
            except (httpx.TransportError, httpx.HTTPStatusError) as exc:
                last_exc = exc
                if attempt >= self._max_retries:
                    break
                backoff = min(2**attempt * 0.5, 8.0)
                logger.warning(
                    "EDGAR request failed (attempt %d/%d), retrying in %.1fs: %s",
                    attempt + 1,
                    self._max_retries + 1,
                    backoff,
                    exc,
                )
                time.sleep(backoff)

        assert last_exc is not None
        raise last_exc

    def _load_ticker_map(self) -> dict[str, str]:
        if self._ticker_map is not None:
            return self._ticker_map
        cache_path = self._cache_dir / "company_tickers.json"
        raw = json.loads(self._fetch_bytes(SEC_TICKERS_URL, cache_path).decode("utf-8"))
        mapping: dict[str, str] = {}
        entries = raw.values() if isinstance(raw, dict) else raw
        for item in entries:
            ticker = str(item["ticker"]).upper()
            mapping[ticker] = pad_cik(item["cik_str"])
        self._ticker_map = mapping
        return mapping

    def resolve_cik(self, ticker: str) -> str:
        symbol = ticker.upper().strip()
        mapping = self._load_ticker_map()
        if symbol not in mapping:
            raise KeyError(f"Ticker {symbol!r} not found in SEC company_tickers.json")
        return mapping[symbol]

    def fetch_submissions(self, cik: str) -> dict[str, Any]:
        padded = pad_cik(cik)
        cache_path = self._cache_dir / "submissions" / f"CIK{padded}.json"
        url = SEC_SUBMISSIONS_URL.format(cik=padded)
        payload: dict[str, Any] = json.loads(self._fetch_bytes(url, cache_path).decode("utf-8"))
        return payload

    def list_filings(
        self,
        ticker: str,
        forms: tuple[str, ...] = ("10-K", "10-Q"),
        limit: int = 12,
    ) -> list[FilingRecord]:
        symbol = ticker.upper().strip()
        cik = self.resolve_cik(symbol)
        cik_int = str(int(cik))
        submissions = self.fetch_submissions(cik)
        recent = submissions.get("filings", {}).get("recent", {})

        form_list = recent.get("form", [])
        acc_list = recent.get("accessionNumber", [])
        filed_list = recent.get("filingDate", [])
        report_list = recent.get("reportDate", [])
        doc_list = recent.get("primaryDocument", [])

        allowed = {f.upper() for f in forms}
        records: list[FilingRecord] = []
        for idx, form in enumerate(form_list):
            if str(form).upper() not in allowed:
                continue
            accession = str(acc_list[idx])
            primary_doc = str(doc_list[idx])
            acc_nodash = accession.replace("-", "")
            report_raw = str(report_list[idx]) if idx < len(report_list) else ""
            report_dt = date.fromisoformat(report_raw) if report_raw else None
            records.append(
                FilingRecord(
                    ticker=symbol,
                    cik=cik,
                    form=str(form).upper(),
                    accession=accession,
                    filing_date=date.fromisoformat(str(filed_list[idx])),
                    report_date=report_dt,
                    primary_document=primary_doc,
                    source_url=SEC_ARCHIVES_DOC_URL.format(
                        cik_int=cik_int,
                        accession_nodash=acc_nodash,
                        primary_doc=primary_doc,
                    ),
                )
            )
            if len(records) >= limit:
                break
        return records

    def fetch_filing_html(self, filing: FilingRecord) -> str:
        cache_path = self._cache_dir / "filings" / f"{filing.accession}.html"
        return self._fetch_bytes(filing.source_url, cache_path).decode("utf-8", errors="replace")

    def fetch_company_facts(self, cik: str) -> dict[str, Any]:
        padded = pad_cik(cik)
        cache_path = self._cache_dir / "companyfacts" / f"CIK{padded}.json"
        url = SEC_COMPANY_FACTS_URL.format(cik=padded)
        payload: dict[str, Any] = json.loads(self._fetch_bytes(url, cache_path).decode("utf-8"))
        return payload
