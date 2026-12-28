"""Deterministic valuation multiples and post-filing price reaction engine."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Any

from earnings_intel.sources.market import PriceBar
from earnings_intel.xbrl.metrics import PeriodMetrics


@dataclass(frozen=True)
class ValuationSnapshot:
    """Point-in-time valuation multiples derived strictly from XBRL + EOD close price."""

    ticker: str
    period: str
    as_of: date | None
    price_date: date | None
    close_price: float | None
    shares_used: float | None
    shares_source: str | None
    market_cap: float | None
    enterprise_value: float | None
    pe_ratio: float | None
    price_to_sales: float | None
    ev_to_revenue: float | None
    ev_to_operating_income: float | None
    fcf_yield: float | None
    filing_reaction: dict[str, Any]
    recent_bars: list[dict[str, Any]]

    def to_dict(self) -> dict[str, Any]:
        return {
            "ticker": self.ticker,
            "period": self.period,
            "as_of": self.as_of.isoformat() if self.as_of else None,
            "price_date": self.price_date.isoformat() if self.price_date else None,
            "close_price": self.close_price,
            "shares_used": self.shares_used,
            "shares_source": self.shares_source,
            "market_cap": self.market_cap,
            "enterprise_value": self.enterprise_value,
            "pe_ratio": self.pe_ratio,
            "price_to_sales": self.price_to_sales,
            "ev_to_revenue": self.ev_to_revenue,
            "ev_to_operating_income": self.ev_to_operating_income,
            "fcf_yield": self.fcf_yield,
            "filing_reaction": self.filing_reaction,
            "recent_bars": self.recent_bars,
        }


def _safe_div(num: float | None, den: float | None, digits: int = 4) -> float | None:
    if num is None or den is None or den == 0:
        return None
    return round(num / den, digits)


def _compute_filing_reaction(
    bars: list[PriceBar],
    filing_date: date | None,
) -> dict[str, Any]:
    if not bars or filing_date is None:
        return {
            "filing_date": None,
            "t0_close": None,
            "t1_ret": None,
            "t5_ret": None,
            "t20_ret": None,
        }
    # Locate first trading bar on or after filing_date
    idx = next((i for i, b in enumerate(bars) if b.trade_date >= filing_date), None)
    if idx is None:
        return {
            "filing_date": filing_date.isoformat(),
            "t0_close": None,
            "t1_ret": None,
            "t5_ret": None,
            "t20_ret": None,
        }
    t0 = bars[idx].close

    def _ret(offset: int) -> float | None:
        if idx + offset < len(bars) and t0 > 0:
            return round((bars[idx + offset].close - t0) / t0, 4)
        return None

    return {
        "filing_date": filing_date.isoformat(),
        "t0_date": bars[idx].trade_date.isoformat(),
        "t0_close": t0,
        "t1_ret": _ret(1),
        "t5_ret": _ret(5),
        "t20_ret": _ret(20),
    }


def compute_valuation(
    metrics: PeriodMetrics,
    bars: list[PriceBar],
    *,
    as_of: date | None = None,
) -> ValuationSnapshot:
    """Compute point-in-time valuation multiples from deterministic XBRL + daily EOD bars."""
    eligible = [b for b in bars if as_of is None or b.trade_date <= as_of]
    eligible.sort(key=lambda b: b.trade_date)
    latest = eligible[-1] if eligible else None

    # Derive implied diluted shares from net_income / diluted_eps when explicit tag is absent
    shares_mv = metrics.metrics.get("shares_outstanding")
    ni_mv = metrics.metrics.get("net_income")
    eps_mv = metrics.metrics.get("diluted_eps")

    shares_used: float | None = None
    shares_source: str | None = None
    if shares_mv is not None and shares_mv.value is not None and shares_mv.value > 0:
        shares_used = shares_mv.value
        shares_source = shares_mv.source_tag or "xbrl_shares_outstanding"
    elif (
        ni_mv is not None
        and ni_mv.value is not None
        and eps_mv is not None
        and eps_mv.value is not None
        and eps_mv.value != 0
        and ni_mv.value / eps_mv.value > 0
    ):
        shares_used = round(ni_mv.value / eps_mv.value, 2)
        shares_source = "derived(net_income/diluted_eps)"

    close = latest.close if latest else None
    market_cap = (
        round(close * shares_used, 2) if (close is not None and shares_used is not None) else None
    )

    debt_val = metrics.metrics.get("total_debt")
    cash_val = metrics.metrics.get("cash")
    enterprise_value: float | None = None
    if market_cap is not None:
        enterprise_value = round(
            market_cap
            + (debt_val.value if debt_val and debt_val.value is not None else 0.0)
            - (cash_val.value if cash_val and cash_val.value is not None else 0.0),
            2,
        )

    rev_mv = metrics.metrics.get("ttm_revenue")
    if rev_mv is None or rev_mv.value is None:
        rev_mv = metrics.metrics.get("revenue")
    ttm_ni_mv = metrics.metrics.get("ttm_net_income")
    if ttm_ni_mv is None or ttm_ni_mv.value is None:
        ttm_ni_mv = ni_mv
    op_mv = metrics.metrics.get("operating_income")
    fcf_mv = metrics.metrics.get("free_cash_flow")

    rev_val = rev_mv.value if rev_mv else None
    ttm_ni_val = ttm_ni_mv.value if ttm_ni_mv else None
    op_val = op_mv.value if op_mv else None
    fcf_val = fcf_mv.value if fcf_mv else None

    filing_dt = (
        rev_mv.filed_date if rev_mv and rev_mv.filed_date else (ni_mv.filed_date if ni_mv else None)
    )
    reaction = _compute_filing_reaction(eligible, filing_dt)

    return ValuationSnapshot(
        ticker=metrics.ticker,
        period=metrics.period_label,
        as_of=as_of,
        price_date=latest.trade_date if latest else None,
        close_price=close,
        shares_used=shares_used,
        shares_source=shares_source,
        market_cap=market_cap,
        enterprise_value=enterprise_value,
        pe_ratio=_safe_div(market_cap, ttm_ni_val, 2) if (ttm_ni_val and ttm_ni_val > 0) else None,
        price_to_sales=_safe_div(market_cap, rev_val, 2),
        ev_to_revenue=_safe_div(enterprise_value, rev_val, 2),
        ev_to_operating_income=_safe_div(enterprise_value, op_val, 2)
        if (op_val and op_val > 0)
        else None,
        fcf_yield=_safe_div(fcf_val, market_cap, 4),
        filing_reaction=reaction,
        recent_bars=[b.to_dict() for b in eligible[-60:]],
    )
