"""Unit tests for XBRL normalization, restatements, derivations, and 5 synthetic companies."""

from __future__ import annotations

from datetime import date
from pathlib import Path

from earnings_intel.xbrl.facts import FactRecord, deduplicate_restatements, parse_company_facts
from earnings_intel.xbrl.metrics import compute_period_metrics, load_metric_mappings


def _make_fact(
    cik: str,
    tag: str,
    val: float,
    start: date | None,
    end: date,
    fy: int,
    fp: str,
    filed: date,
    acc: str = "0001-24-000001",
    unit: str = "USD",
) -> FactRecord:
    return FactRecord(
        cik=cik,
        tag=tag,
        unit=unit,
        value=val,
        start=start,
        end=end,
        fy=fy,
        fp=fp,
        form="10-K" if fp == "FY" else "10-Q",
        filed=filed,
        accession=acc,
        frame=None,
    )


def test_restatement_deduplication_point_in_time() -> None:
    facts = [
        _make_fact(
            "0000000001",
            "Revenues",
            100.0,
            date(2024, 1, 1),
            date(2024, 3, 31),
            2024,
            "Q1",
            date(2024, 5, 1),
            "0001-24-000001",
        ),
        _make_fact(
            "0000000001",
            "Revenues",
            95.0,
            date(2024, 1, 1),
            date(2024, 3, 31),
            2024,
            "Q1",
            date(2024, 8, 1),
            "0001-24-000002",
        ),
    ]
    before = deduplicate_restatements(facts, as_of=date(2024, 6, 1))
    assert len(before) == 1 and before[0].value == 100.0

    after = deduplicate_restatements(facts, as_of=date(2024, 9, 1))
    assert len(after) == 1 and after[0].value == 95.0


def test_five_company_synthetic_coverage_q4_cashflow_ttm_and_yoy() -> None:
    """Covers 5 distinct synthetic issuers: Dec tech, Sep FY, Jun FY, Jan retail YTD CF, Bank."""
    mappings = load_metric_mappings(Path("config/xbrl_mappings.yaml"))

    # 1. Non-December FY (Sep end, Q4 derived as FY - 9M YTD)
    sep_facts = [
        _make_fact(
            "0000000101",
            "RevenueFromContractWithCustomerExcludingAssessedTax",
            390.0,
            date(2023, 10, 1),
            date(2024, 9, 28),
            2024,
            "FY",
            date(2024, 11, 1),
        ),
        _make_fact(
            "0000000101",
            "RevenueFromContractWithCustomerExcludingAssessedTax",
            290.0,
            date(2023, 10, 1),
            date(2024, 6, 29),
            2024,
            "Q3",
            date(2024, 8, 2),
        ),
    ]
    sep_res = compute_period_metrics("SYNA", "0000000101", sep_facts, 2024, "Q4", mappings)
    assert sep_res.metrics["revenue"].value == 100.0
    assert sep_res.metrics["revenue"].derived is True

    # 2. Jun FY with TTM revenue, margins, and YoY growth
    jun_facts = [
        _make_fact(
            "0000000102",
            "Revenues",
            50.0,
            date(2023, 7, 1),
            date(2023, 9, 30),
            2024,
            "Q1",
            date(2023, 10, 25),
        ),
        _make_fact(
            "0000000102",
            "Revenues",
            55.0,
            date(2023, 10, 1),
            date(2023, 12, 31),
            2024,
            "Q2",
            date(2024, 1, 25),
        ),
        _make_fact(
            "0000000102",
            "Revenues",
            60.0,
            date(2024, 1, 1),
            date(2024, 3, 31),
            2024,
            "Q3",
            date(2024, 4, 25),
        ),
        _make_fact(
            "0000000102",
            "Revenues",
            65.0,
            date(2024, 4, 1),
            date(2024, 6, 30),
            2024,
            "Q4",
            date(2024, 7, 25),
        ),
        _make_fact(
            "0000000102",
            "GrossProfit",
            39.0,
            date(2024, 4, 1),
            date(2024, 6, 30),
            2024,
            "Q4",
            date(2024, 7, 25),
        ),
        _make_fact(
            "0000000102",
            "Revenues",
            50.0,
            date(2023, 4, 1),
            date(2023, 6, 30),
            2023,
            "Q4",
            date(2023, 7, 25),
        ),
    ]
    jun_res = compute_period_metrics("SYNB", "0000000102", jun_facts, 2024, "Q4", mappings)
    assert jun_res.metrics["ttm_revenue"].value == 230.0
    assert jun_res.metrics["gross_margin"].value == 0.6
    assert jun_res.metrics["revenue_yoy"].value == 0.3

    # 3. Jan FY retail deriving discrete Q2 cash flow from 6M YTD - Q1
    jan_facts = [
        _make_fact(
            "0000000103",
            "NetCashProvidedByUsedInOperatingActivities",
            40.0,
            date(2024, 2, 1),
            date(2024, 4, 30),
            2025,
            "Q1",
            date(2024, 6, 1),
        ),
        _make_fact(
            "0000000103",
            "NetCashProvidedByUsedInOperatingActivities",
            105.0,
            date(2024, 2, 1),
            date(2024, 7, 31),
            2025,
            "Q2",
            date(2024, 9, 1),
        ),
        _make_fact(
            "0000000103",
            "PaymentsToAcquirePropertyPlantAndEquipment",
            10.0,
            date(2024, 2, 1),
            date(2024, 4, 30),
            2025,
            "Q1",
            date(2024, 6, 1),
        ),
        _make_fact(
            "0000000103",
            "PaymentsToAcquirePropertyPlantAndEquipment",
            25.0,
            date(2024, 2, 1),
            date(2024, 7, 31),
            2025,
            "Q2",
            date(2024, 9, 1),
        ),
    ]
    jan_res = compute_period_metrics("SYNC", "0000000103", jan_facts, 2025, "Q2", mappings)
    assert jan_res.metrics["operating_cash_flow"].value == 65.0
    assert jan_res.metrics["capex"].value == 15.0
    assert jan_res.metrics["free_cash_flow"].value == 50.0
    assert jan_res.metrics["operating_cash_flow"].derived is True

    # 4. Dec FY company with restatement + total debt (instant facts)
    dec_facts = [
        _make_fact(
            "0000000104",
            "Revenues",
            120.0,
            date(2024, 1, 1),
            date(2024, 3, 31),
            2024,
            "Q1",
            date(2024, 5, 1),
            "acc-1",
        ),
        _make_fact(
            "0000000104",
            "Revenues",
            118.0,
            date(2024, 1, 1),
            date(2024, 3, 31),
            2024,
            "Q1",
            date(2024, 7, 1),
            "acc-2",
        ),
        _make_fact(
            "0000000104",
            "LongTermDebt",
            80.0,
            None,
            date(2024, 3, 31),
            2024,
            "Q1",
            date(2024, 5, 1),
            "acc-1",
        ),
        _make_fact(
            "0000000104",
            "ShortTermBorrowings",
            20.0,
            None,
            date(2024, 3, 31),
            2024,
            "Q1",
            date(2024, 5, 1),
            "acc-1",
        ),
    ]
    dec_before = compute_period_metrics(
        "SYND", "0000000104", dec_facts, 2024, "Q1", mappings, as_of=date(2024, 6, 1)
    )
    dec_after = compute_period_metrics(
        "SYND", "0000000104", dec_facts, 2024, "Q1", mappings, as_of=date(2024, 8, 1)
    )
    assert dec_before.metrics["revenue"].value == 120.0
    assert dec_after.metrics["revenue"].value == 118.0
    assert dec_after.metrics["total_debt"].value == 100.0

    # 5. Bank issuer with missing gross_profit -> null + reason_code
    bank_facts = [
        _make_fact(
            "0000000105",
            "InterestAndDividendIncomeOperating",
            50.0,
            date(2024, 1, 1),
            date(2024, 3, 31),
            2024,
            "Q1",
            date(2024, 5, 1),
        )
    ]
    bank_res = compute_period_metrics("SYNE", "0000000105", bank_facts, 2024, "Q1", mappings)
    assert bank_res.metrics["revenue"].value == 50.0
    assert bank_res.metrics["gross_profit"].value is None
    assert bank_res.metrics["gross_profit"].reason_code == "MISSING_TAG"


def test_parse_company_facts_filters_forms() -> None:
    payload = {
        "cik": 12345,
        "facts": {
            "us-gaap": {
                "Revenues": {
                    "units": {
                        "USD": [
                            {
                                "val": 10.0,
                                "start": "2024-01-01",
                                "end": "2024-03-31",
                                "fy": 2024,
                                "fp": "Q1",
                                "form": "10-Q",
                                "filed": "2024-05-01",
                                "accn": "0001-24-000001",
                            },
                            {
                                "val": 99.0,
                                "end": "2024-03-31",
                                "form": "8-K",
                                "filed": "2024-04-15",
                                "accn": "0001-24-000000",
                            },
                        ]
                    }
                }
            }
        },
    }
    parsed = parse_company_facts(payload)
    assert len(parsed) == 1
    assert parsed[0].value == 10.0
