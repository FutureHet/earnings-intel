"""Pluggable public market data adapter (Stooq EOD CSV) with disk cache and offline tests."""

from __future__ import annotations

import csv
import io
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any, Protocol

from earnings_intel.sources.edgar import HttpTransport, HttpxTransport, RateLimiter

STOOQ_DAILY_CSV_URL = "https://stooq.com/q/d/l/?s={symbol}.us&i=d"
YAHOO_CHART_JSON_URL = (
    "https://query1.finance.yahoo.com/v8/finance/chart/{symbol}?range=6mo&interval=1d"
)


@dataclass(frozen=True)
class PriceBar:
    """Single end-of-day OHLCV bar for a public equity."""

    trade_date: date
    open: float
    high: float
    low: float
    close: float
    volume: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "date": self.trade_date.isoformat(),
            "open": self.open,
            "high": self.high,
            "low": self.low,
            "close": self.close,
            "volume": self.volume,
        }


class MarketDataAdapter(Protocol):
    """Protocol implemented by pluggable historical price providers."""

    def fetch_daily_bars(
        self,
        ticker: str,
        *,
        as_of: date | None = None,
    ) -> list[PriceBar]:
        """Return ascending daily price bars strictly on or before ``as_of``."""


def parse_stooq_csv(raw_csv: str, *, as_of: date | None = None) -> list[PriceBar]:
    """Parse Stooq daily CSV text into ascending ``PriceBar`` records."""
    bars: list[PriceBar] = []
    reader = csv.DictReader(io.StringIO(raw_csv.strip()))
    for row in reader:
        raw_dt = (row.get("Date") or "").strip()
        raw_close = (row.get("Close") or "").strip()
        if not raw_dt or not raw_close or raw_close.lower() == "null":
            continue
        try:
            dt = date.fromisoformat(raw_dt)
            if as_of is not None and dt > as_of:
                continue
            bars.append(
                PriceBar(
                    trade_date=dt,
                    open=float(row.get("Open") or raw_close),
                    high=float(row.get("High") or raw_close),
                    low=float(row.get("Low") or raw_close),
                    close=float(raw_close),
                    volume=int(float(row.get("Volume") or 0)),
                )
            )
        except ValueError:
            continue
    bars.sort(key=lambda b: b.trade_date)
    return bars


class StooqMarketAdapter:
    """Fetches public daily EOD bars from Stooq CSV with disk caching and rate limiting."""

    def __init__(
        self,
        cache_dir: Path = Path(".cache/market"),
        max_rps: float = 2.0,
        timeout_seconds: float = 15.0,
        transport: HttpTransport | None = None,
    ) -> None:
        self._cache_dir = Path(cache_dir)
        self._cache_dir.mkdir(parents=True, exist_ok=True)
        self._limiter = RateLimiter(max_rps=max_rps)
        self._timeout = timeout_seconds
        self._transport: HttpTransport = transport or HttpxTransport()

    def fetch_daily_bars(
        self,
        ticker: str,
        *,
        as_of: date | None = None,
    ) -> list[PriceBar]:
        symbol = ticker.lower().strip()
        cache_path = self._cache_dir / f"{symbol}.csv"
        if cache_path.exists():
            raw = cache_path.read_text(encoding="utf-8", errors="replace")
        else:
            self._limiter.acquire()
            url = STOOQ_DAILY_CSV_URL.format(symbol=symbol)
            resp = self._transport.get(
                url,
                headers={"User-Agent": "earnings-intel-market-adapter/1.0"},
                timeout=self._timeout,
            )
            resp.raise_for_status()
            raw = resp.text
            cache_path.write_text(raw, encoding="utf-8")
        return parse_stooq_csv(raw, as_of=as_of)


def parse_yahoo_chart_json(
    payload: dict[str, Any],
    *,
    as_of: date | None = None,
) -> list[PriceBar]:
    """Parse Yahoo Finance v8 chart JSON into ascending ``PriceBar`` records."""
    results = payload.get("chart", {}).get("result") or []
    if not results:
        return []
    res0 = results[0]
    timestamps = res0.get("timestamp") or []
    quotes = (res0.get("indicators", {}).get("quote") or [{}])[0]
    opens = quotes.get("open") or []
    highs = quotes.get("high") or []
    lows = quotes.get("low") or []
    closes = quotes.get("close") or []
    volumes = quotes.get("volume") or []

    bars: list[PriceBar] = []
    for idx, ts in enumerate(timestamps):
        if ts is None or idx >= len(closes) or closes[idx] is None:
            continue
        dt = datetime.fromtimestamp(int(ts), tz=UTC).date()
        if as_of is not None and dt > as_of:
            continue
        close_v = round(float(closes[idx]), 4)
        bars.append(
            PriceBar(
                trade_date=dt,
                open=round(float(opens[idx]), 4) if idx < len(opens) and opens[idx] else close_v,
                high=round(float(highs[idx]), 4) if idx < len(highs) and highs[idx] else close_v,
                low=round(float(lows[idx]), 4) if idx < len(lows) and lows[idx] else close_v,
                close=close_v,
                volume=int(volumes[idx]) if idx < len(volumes) and volumes[idx] else 0,
            )
        )
    bars.sort(key=lambda b: b.trade_date)
    return bars


class YahooChartMarketAdapter:
    """Fetches public daily EOD bars from Yahoo Finance v8 chart JSON with disk caching."""

    def __init__(
        self,
        cache_dir: Path = Path(".cache/market_yahoo"),
        max_rps: float = 2.0,
        timeout_seconds: float = 15.0,
        transport: HttpTransport | None = None,
    ) -> None:
        self._cache_dir = Path(cache_dir)
        self._cache_dir.mkdir(parents=True, exist_ok=True)
        self._limiter = RateLimiter(max_rps=max_rps)
        self._timeout = timeout_seconds
        self._transport: HttpTransport = transport or HttpxTransport()

    def fetch_daily_bars(
        self,
        ticker: str,
        *,
        as_of: date | None = None,
    ) -> list[PriceBar]:
        import json

        symbol = ticker.upper().strip()
        cache_path = self._cache_dir / f"{symbol}.json"
        if cache_path.exists():
            data: dict[str, Any] = json.loads(cache_path.read_text(encoding="utf-8"))
        else:
            self._limiter.acquire()
            url = YAHOO_CHART_JSON_URL.format(symbol=symbol)
            resp = self._transport.get(
                url,
                headers={"User-Agent": "Mozilla/5.0 (compatible; earnings-intel/1.0)"},
                timeout=self._timeout,
            )
            resp.raise_for_status()
            data = resp.json()
            cache_path.write_text(json.dumps(data), encoding="utf-8")
        return parse_yahoo_chart_json(data, as_of=as_of)
