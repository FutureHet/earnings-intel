"""Deterministic financial metrics computed strictly from XBRL facts."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

import yaml

from earnings_intel.xbrl.facts import FactRecord, deduplicate_restatements
from earnings_intel.xbrl.periods import (
    PeriodKind,
    classify_duration_days,
    previous_quarter,
    prior_year_period,
)


@dataclass(frozen=True)
class MetricMapping:
    """YAML-configured tag fallback specification for a single base metric."""

    name: str
    unit: str
    fact_type: str  # "duration" | "instant"
    flow_kind: str  # "flow" | "ytd_cashflow" | "point"
    tags: tuple[str, ...]


@dataclass(frozen=True)
class MetricValue:
    """Single deterministic metric result carrying full provenance or null + reason."""

    value: float | None
    unit: str
    period: str
    source_tag: str | None = None
    accession: str | None = None
    filed_date: date | None = None
    derived: bool = False
    reason_code: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "value": self.value,
            "unit": self.unit,
            "period": self.period,
            "source_tag": self.source_tag,
            "accession": self.accession,
            "filed_date": self.filed_date.isoformat() if self.filed_date else None,
            "derived": self.derived,
            "reason_code": self.reason_code,
        }


@dataclass
class PeriodMetrics:
    """Complete deterministic metric snapshot for a company fiscal period."""

    ticker: str
    cik: str
    fiscal_year: int
    fiscal_period: str
    as_of: date | None
    metrics: dict[str, MetricValue] = field(default_factory=dict)

    @property
    def period_label(self) -> str:
        return f"FY{self.fiscal_year}-{self.fiscal_period}"

    def allowed_values(self) -> list[float]:
        """Return every numeric value computed for this snapshot (used by validator)."""
        vals: list[float] = []
        for mv in self.metrics.values():
            if mv.value is not None:
                vals.append(mv.value)
        return vals

    def to_dict(self) -> dict[str, Any]:
        return {
            "ticker": self.ticker,
            "cik": self.cik,
            "fiscal_year": self.fiscal_year,
            "fiscal_period": self.fiscal_period,
            "period": self.period_label,
            "as_of": self.as_of.isoformat() if self.as_of else None,
            "metrics": {k: v.to_dict() for k, v in self.metrics.items()},
        }


def load_metric_mappings(path: Path) -> dict[str, MetricMapping]:
    """Load ordered XBRL tag fallback rules from YAML."""
    data = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    out: dict[str, MetricMapping] = {}
    for name, cfg in data.get("metrics", {}).items():
        out[name] = MetricMapping(
            name=name,
            unit=str(cfg["unit"]),
            fact_type=str(cfg["type"]),
            flow_kind=str(cfg.get("flow_kind", "flow")),
            tags=tuple(str(t) for t in cfg["tags"]),
        )
    return out


def _null_metric(unit: str, period: str, reason: str) -> MetricValue:
    return MetricValue(value=None, unit=unit, period=period, reason_code=reason)


def _index_by_tag(facts: list[FactRecord]) -> dict[str, list[FactRecord]]:
    idx: dict[str, list[FactRecord]] = {}
    for f in facts:
        idx.setdefault(f.tag, []).append(f)
    return idx


def _select_fact(
    candidates: list[FactRecord],
    unit: str,
    fy: int,
    fp: str,
    desired_kind: PeriodKind,
) -> FactRecord | None:
    matched = [
        f
        for f in candidates
        if f.unit == unit
        and f.fy == fy
        and (f.fp or "").upper() == fp.upper()
        and classify_duration_days(f.duration_days) == desired_kind
    ]
    if not matched:
        return None
    # Prefer latest end date, then latest filed date, then accession.
    matched.sort(key=lambda f: (f.end, f.filed, f.accession))
    return matched[-1]


def _select_best_by_tags(
    by_tag: dict[str, list[FactRecord]],
    mapping: MetricMapping,
    fy: int,
    fp: str,
    desired_kind: PeriodKind,
) -> FactRecord | None:
    for tag in mapping.tags:
        cands = by_tag.get(tag)
        if not cands:
            continue
        found = _select_fact(cands, mapping.unit, fy, fp, desired_kind)
        if found is not None:
            return found
    return None


def _extract_ytd_for_period(
    by_tag: dict[str, list[FactRecord]],
    mapping: MetricMapping,
    fy: int,
    fp: str,
) -> FactRecord | None:
    kind_map = {
        "Q1": PeriodKind.QUARTER,
        "Q2": PeriodKind.SIX_MONTH,
        "Q3": PeriodKind.NINE_MONTH,
        "FY": PeriodKind.FULL_YEAR,
    }
    desired = kind_map.get(fp)
    if desired is None:
        return None
    return _select_best_by_tags(by_tag, mapping, fy, fp, desired)


def _extract_base_metric(
    by_tag: dict[str, list[FactRecord]],
    mapping: MetricMapping,
    fy: int,
    fp: str,
) -> MetricValue:
    period_label = f"FY{fy}-{fp}"

    if mapping.fact_type == "instant":
        fact = _select_best_by_tags(by_tag, mapping, fy, fp, PeriodKind.INSTANT)
        if fact is None and fp == "Q4":
            fact = _select_best_by_tags(by_tag, mapping, fy, "FY", PeriodKind.INSTANT)
        if fact is None:
            return _null_metric(mapping.unit, period_label, "MISSING_TAG")
        return MetricValue(
            value=fact.value,
            unit=mapping.unit,
            period=period_label,
            source_tag=fact.tag,
            accession=fact.accession,
            filed_date=fact.filed,
        )

    # Full year duration fact
    if fp == "FY":
        fact = _select_best_by_tags(by_tag, mapping, fy, "FY", PeriodKind.FULL_YEAR)
        if fact is None:
            return _null_metric(mapping.unit, period_label, "MISSING_TAG")
        return MetricValue(
            value=fact.value,
            unit=mapping.unit,
            period=period_label,
            source_tag=fact.tag,
            accession=fact.accession,
            filed_date=fact.filed,
        )

    # Discrete quarterly cash flow derivation from YTD facts
    if mapping.flow_kind == "ytd_cashflow":
        direct_q = _select_best_by_tags(by_tag, mapping, fy, fp, PeriodKind.QUARTER)
        if direct_q is not None:
            return MetricValue(
                value=direct_q.value,
                unit=mapping.unit,
                period=period_label,
                source_tag=direct_q.tag,
                accession=direct_q.accession,
                filed_date=direct_q.filed,
            )
        prev_fp = {"Q2": "Q1", "Q3": "Q2", "Q4": "Q3"}.get(fp)
        cur_ytd = _extract_ytd_for_period(by_tag, mapping, fy, "FY" if fp == "Q4" else fp)
        if prev_fp is None:
            if cur_ytd is None:
                return _null_metric(mapping.unit, period_label, "MISSING_TAG")
            return MetricValue(
                value=cur_ytd.value,
                unit=mapping.unit,
                period=period_label,
                source_tag=cur_ytd.tag,
                accession=cur_ytd.accession,
                filed_date=cur_ytd.filed,
            )
        prev_ytd = _extract_ytd_for_period(by_tag, mapping, fy, prev_fp)
        if cur_ytd is None or prev_ytd is None or cur_ytd.tag != prev_ytd.tag:
            return _null_metric(mapping.unit, period_label, "MISSING_YTD_FOR_DERIVATION")
        return MetricValue(
            value=round(cur_ytd.value - prev_ytd.value, 4),
            unit=mapping.unit,
            period=period_label,
            source_tag=cur_ytd.tag,
            accession=cur_ytd.accession,
            filed_date=max(cur_ytd.filed, prev_ytd.filed),
            derived=True,
        )

    # Income-statement duration facts: direct quarter first, else derive Q4 = FY - 9M YTD
    direct = _select_best_by_tags(by_tag, mapping, fy, fp, PeriodKind.QUARTER)
    if direct is not None:
        return MetricValue(
            value=direct.value,
            unit=mapping.unit,
            period=period_label,
            source_tag=direct.tag,
            accession=direct.accession,
            filed_date=direct.filed,
        )

    if fp == "Q4":
        fy_fact = _select_best_by_tags(by_tag, mapping, fy, "FY", PeriodKind.FULL_YEAR)
        nine_m_fact = _select_best_by_tags(by_tag, mapping, fy, "Q3", PeriodKind.NINE_MONTH)
        if fy_fact is not None and nine_m_fact is not None and fy_fact.tag == nine_m_fact.tag:
            return MetricValue(
                value=round(fy_fact.value - nine_m_fact.value, 4),
                unit=mapping.unit,
                period=period_label,
                source_tag=fy_fact.tag,
                accession=fy_fact.accession,
                filed_date=max(fy_fact.filed, nine_m_fact.filed),
                derived=True,
            )
        return _null_metric(mapping.unit, period_label, "CANNOT_DERIVE_Q4")

    return _null_metric(mapping.unit, period_label, "MISSING_TAG")


def _safe_ratio(
    num: MetricValue,
    den: MetricValue,
    period: str,
    unit: str = "ratio",
) -> MetricValue:
    if num.value is None or den.value is None:
        return _null_metric(unit, period, "MISSING_COMPONENT")
    if den.value == 0:
        return _null_metric(unit, period, "ZERO_DENOMINATOR")
    filed = (
        max(d for d in (num.filed_date, den.filed_date) if d is not None)
        if (num.filed_date or den.filed_date)
        else None
    )
    return MetricValue(
        value=round(num.value / den.value, 6),
        unit=unit,
        period=period,
        source_tag=f"{num.source_tag}/{den.source_tag}",
        accession=num.accession,
        filed_date=filed,
        derived=True,
    )


def _safe_growth(cur: MetricValue, prev: MetricValue, period: str) -> MetricValue:
    if cur.value is None or prev.value is None:
        return _null_metric("ratio", period, "MISSING_PRIOR_PERIOD")
    if prev.value == 0:
        return _null_metric("ratio", period, "ZERO_PRIOR_BASE")
    return MetricValue(
        value=round((cur.value - prev.value) / abs(prev.value), 6),
        unit="ratio",
        period=period,
        source_tag=cur.source_tag,
        accession=cur.accession,
        filed_date=cur.filed_date,
        derived=True,
    )


def _compute_base_bundle(
    by_tag: dict[str, list[FactRecord]],
    mappings: dict[str, MetricMapping],
    fy: int,
    fp: str,
) -> dict[str, MetricValue]:
    period_label = f"FY{fy}-{fp}"
    bundle: dict[str, MetricValue] = {}
    for name, mapping in mappings.items():
        bundle[name] = _extract_base_metric(by_tag, mapping, fy, fp)

    # Free cash flow = operating_cash_flow - capex
    ocf = bundle.get("operating_cash_flow", _null_metric("USD", period_label, "MISSING_TAG"))
    capex = bundle.get("capex", _null_metric("USD", period_label, "MISSING_TAG"))
    if ocf.value is not None and capex.value is not None:
        bundle["free_cash_flow"] = MetricValue(
            value=round(ocf.value - abs(capex.value), 4),
            unit="USD",
            period=period_label,
            source_tag=f"{ocf.source_tag}-{capex.source_tag}",
            accession=ocf.accession,
            filed_date=ocf.filed_date,
            derived=True,
        )
    else:
        bundle["free_cash_flow"] = _null_metric("USD", period_label, "MISSING_COMPONENT")

    # Total debt = long_term_debt + short_term_debt (allow either alone if present)
    lt = bundle.get("long_term_debt", _null_metric("USD", period_label, "MISSING_TAG"))
    st = bundle.get("short_term_debt", _null_metric("USD", period_label, "MISSING_TAG"))
    if lt.value is not None or st.value is not None:
        bundle["total_debt"] = MetricValue(
            value=round((lt.value or 0.0) + (st.value or 0.0), 4),
            unit="USD",
            period=period_label,
            source_tag="+".join(t for t in (lt.source_tag, st.source_tag) if t),
            accession=lt.accession or st.accession,
            filed_date=max(d for d in (lt.filed_date, st.filed_date) if d is not None),
            derived=True,
        )
    else:
        bundle["total_debt"] = _null_metric("USD", period_label, "MISSING_TAG")

    # Margins
    rev = bundle.get("revenue", _null_metric("USD", period_label, "MISSING_TAG"))
    bundle["gross_margin"] = _safe_ratio(
        bundle.get("gross_profit", _null_metric("USD", period_label, "MISSING_TAG")),
        rev,
        period_label,
    )
    bundle["operating_margin"] = _safe_ratio(
        bundle.get("operating_income", _null_metric("USD", period_label, "MISSING_TAG")),
        rev,
        period_label,
    )
    bundle["net_margin"] = _safe_ratio(
        bundle.get("net_income", _null_metric("USD", period_label, "MISSING_TAG")),
        rev,
        period_label,
    )
    return bundle


def _compute_ttm(
    by_tag: dict[str, list[FactRecord]],
    mappings: dict[str, MetricMapping],
    metric_name: str,
    fy: int,
    fp: str,
) -> MetricValue:
    period_label = f"FY{fy}-{fp}"
    if fp == "FY":
        return _extract_base_metric(by_tag, mappings[metric_name], fy, "FY")
    cur_fy, cur_fp = fy, fp
    parts: list[MetricValue] = []
    for _ in range(4):
        parts.append(_extract_base_metric(by_tag, mappings[metric_name], cur_fy, cur_fp))
        cur_fy, cur_fp = previous_quarter(cur_fy, cur_fp)
    if any(p.value is None for p in parts):
        return _null_metric(
            mappings[metric_name].unit, period_label, "INSUFFICIENT_QUARTERS_FOR_TTM"
        )
    total = sum(p.value for p in parts if p.value is not None)
    filed = max(p.filed_date for p in parts if p.filed_date is not None)
    return MetricValue(
        value=round(total, 4),
        unit=mappings[metric_name].unit,
        period=f"TTM_ending_{period_label}",
        source_tag=parts[0].source_tag,
        accession=parts[0].accession,
        filed_date=filed,
        derived=True,
    )


def compute_period_metrics(
    ticker: str,
    cik: str,
    facts: list[FactRecord],
    fiscal_year: int,
    fiscal_period: str,
    mappings: dict[str, MetricMapping],
    as_of: date | None = None,
) -> PeriodMetrics:
    """Compute point-in-time deterministic metrics, YoY/QoQ growth, and TTM values."""
    fp = fiscal_period.upper()
    deduped = deduplicate_restatements(facts, as_of=as_of)
    by_tag = _index_by_tag(deduped)

    current = _compute_base_bundle(by_tag, mappings, fiscal_year, fp)
    period_label = f"FY{fiscal_year}-{fp}"

    # YoY growth for every base/derived metric
    py_fy, py_fp = prior_year_period(fiscal_year, fp)
    prior_year = _compute_base_bundle(by_tag, mappings, py_fy, py_fp)
    metrics_out = dict(current)

    growth_targets = (
        "revenue",
        "gross_profit",
        "operating_income",
        "net_income",
        "diluted_eps",
        "operating_cash_flow",
        "capex",
        "free_cash_flow",
        "cash",
        "total_debt",
    )
    for name in growth_targets:
        metrics_out[f"{name}_yoy"] = _safe_growth(current[name], prior_year[name], period_label)

    # QoQ growth for quarterly periods
    if fp != "FY":
        pq_fy, pq_fp = previous_quarter(fiscal_year, fp)
        prior_q = _compute_base_bundle(by_tag, mappings, pq_fy, pq_fp)
        for name in growth_targets:
            metrics_out[f"{name}_qoq"] = _safe_growth(current[name], prior_q[name], period_label)
    else:
        for name in growth_targets:
            metrics_out[f"{name}_qoq"] = _null_metric(
                "ratio", period_label, "NOT_APPLICABLE_FOR_FY"
            )

    # Margin changes in basis points (YoY)
    for m_name in ("gross_margin", "operating_margin", "net_margin"):
        cur_m = current[m_name]
        py_m = prior_year[m_name]
        if cur_m.value is not None and py_m.value is not None:
            metrics_out[f"{m_name}_yoy_bps"] = MetricValue(
                value=round((cur_m.value - py_m.value) * 10000.0, 2),
                unit="bps",
                period=period_label,
                source_tag=cur_m.source_tag,
                accession=cur_m.accession,
                filed_date=cur_m.filed_date,
                derived=True,
            )
        else:
            metrics_out[f"{m_name}_yoy_bps"] = _null_metric(
                "bps", period_label, "MISSING_PRIOR_PERIOD"
            )

    # TTM revenue and net income
    metrics_out["ttm_revenue"] = _compute_ttm(by_tag, mappings, "revenue", fiscal_year, fp)
    metrics_out["ttm_net_income"] = _compute_ttm(by_tag, mappings, "net_income", fiscal_year, fp)

    return PeriodMetrics(
        ticker=ticker.upper(),
        cik=cik.zfill(10),
        fiscal_year=fiscal_year,
        fiscal_period=fp,
        as_of=as_of,
        metrics=metrics_out,
    )
