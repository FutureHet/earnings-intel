"""Deterministic XBRL parsing, period math, and financial metrics."""

from earnings_intel.xbrl.facts import FactRecord, deduplicate_restatements, parse_company_facts
from earnings_intel.xbrl.metrics import (
    MetricMapping,
    MetricValue,
    PeriodMetrics,
    compute_period_metrics,
    load_metric_mappings,
)
from earnings_intel.xbrl.periods import (
    PeriodKind,
    classify_duration_days,
    infer_fiscal_period,
    previous_quarter,
    prior_year_period,
)

__all__ = [
    "FactRecord",
    "MetricMapping",
    "MetricValue",
    "PeriodKind",
    "PeriodMetrics",
    "classify_duration_days",
    "compute_period_metrics",
    "deduplicate_restatements",
    "infer_fiscal_period",
    "load_metric_mappings",
    "parse_company_facts",
    "previous_quarter",
    "prior_year_period",
]
