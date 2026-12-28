"""Unit tests for Phase 3: 8-K events, narrative diff, restatements, screener, and ingest API."""

from __future__ import annotations

from collections.abc import Generator
from datetime import date
from typing import Any
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

from earnings_intel.analysis.diff import compute_narrative_diff, detect_restatements
from earnings_intel.api.app import create_app
from earnings_intel.config import Settings
from earnings_intel.db.session import get_session
from earnings_intel.ingest.pipeline import IngestReport
from earnings_intel.sources.events import parse_8k_events_from_submissions
from earnings_intel.xbrl.facts import FactRecord


def _build_snapshot_client() -> TestClient:
    app = create_app()
    offline_session = MagicMock()
    offline_session.execute.side_effect = RuntimeError("postgres offline")

    def _override() -> Generator[Any, None, None]:
        yield offline_session

    app.dependency_overrides[get_session] = _override
    return TestClient(app)


def test_parse_8k_events_with_as_of_cutoff() -> None:
    submissions = {
        "filings": {
            "recent": {
                "form": ["8-K", "10-Q", "8-K"],
                "accessionNumber": [
                    "0000320193-26-000090",
                    "0000320193-26-000080",
                    "0000320193-26-000050",
                ],
                "filingDate": ["2026-10-30", "2026-08-01", "2026-05-02"],
                "reportDate": ["2026-10-30", "2026-06-28", "2026-05-02"],
                "primaryDocument": ["aapl-8k-q4.htm", "aapl-10q.htm", "aapl-8k-q2.htm"],
                "items": [["2.02", "9.01"], [], ["5.02"]],
            }
        }
    }
    all_ev = parse_8k_events_from_submissions("AAPL", "320193", submissions)
    assert len(all_ev) == 2
    assert all_ev[0].items == ("2.02", "9.01")
    assert "Earnings Release" in all_ev[0].item_descriptions[0]

    before = parse_8k_events_from_submissions("AAPL", "320193", submissions, as_of=date(2026, 6, 1))
    assert len(before) == 1
    assert before[0].accession == "0000320193-26-000050"


def test_detect_restatements_and_narrative_diff() -> None:
    facts = [
        FactRecord(
            cik="0000000001",
            tag="Revenues",
            unit="USD",
            value=1000.0,
            start=date(2025, 1, 1),
            end=date(2025, 3, 31),
            fy=2025,
            fp="Q1",
            form="10-Q",
            filed=date(2025, 5, 1),
            accession="acc-1",
            frame=None,
        ),
        FactRecord(
            cik="0000000001",
            tag="Revenues",
            unit="USD",
            value=960.0,
            start=date(2025, 1, 1),
            end=date(2025, 3, 31),
            fy=2025,
            fp="Q1",
            form="10-Q/A",
            filed=date(2025, 8, 1),
            accession="acc-2",
            frame=None,
        ),
    ]
    assert detect_restatements("ACME", facts, as_of=date(2025, 6, 1)) == []
    found = detect_restatements("ACME", facts, as_of=date(2025, 9, 1))
    assert len(found) == 1
    assert found[0].abs_delta == -40.0
    assert found[0].pct_delta == -0.04

    diff = compute_narrative_diff(
        ticker="ACME",
        section="item_1a_risk_factors",
        current_period="FY2026-Q3",
        baseline_period="FY2026-FY",
        current_texts=[
            "Global supply chain disruptions may delay hardware shipments across regions. "
            "New export control tariffs could materially reduce semiconductor demand."
        ],
        baseline_texts=[
            "Global supply chain disruptions may delay hardware shipments across regions. "
            "Legacy retail store leases carry fixed minimum rental obligations."
        ],
    )
    assert diff.unchanged_count == 1
    assert len(diff.added_sentences) == 1
    assert "export control tariffs" in diff.added_sentences[0]
    assert len(diff.removed_sentences) == 1
    assert 0.0 < diff.drift_score < 1.0


def test_phase3_api_screener_diff_restatements_and_ingest_guard() -> None:
    client = _build_snapshot_client()

    scr = client.get("/v1/screener", params={"sector": "technology"})
    assert scr.status_code == 200
    assert scr.json()["count"] >= 2
    assert all(r["sector"] == "technology" for r in scr.json()["results"])

    rest = client.get("/v1/restatements", params={"ticker": "AAPL"})
    assert rest.status_code == 200
    assert rest.json()["ticker"] == "AAPL"

    diff = client.get(
        "/v1/diff",
        params={"ticker": "AAPL", "section": "item_1a_risk_factors"},
    )
    assert diff.status_code == 200
    assert diff.json()["diff"] is not None
    assert "drift_score" in diff.json()["diff"]

    events = client.get("/v1/events", params={"ticker": "AAPL", "limit": 5})
    assert events.status_code == 200
    assert events.json()["source"] == "snapshot"
    assert events.json()["count"] >= 1

    # Ingest is disabled by default -> 403
    blocked = client.post("/v1/ingest", json={"ticker": "TSLA", "max_filings": 2})
    assert blocked.status_code == 403

    # When ALLOW_LIVE_INGEST=true -> runs ingest_company
    with (
        patch(
            "earnings_intel.api.app.get_settings",
            return_value=Settings(allow_live_ingest=True),
        ),
        patch(
            "earnings_intel.api.app.ingest_company",
            return_value=IngestReport(
                ticker="TSLA",
                cik="0001318605",
                facts_upserted=42,
                filings_processed=2,
                chunks_inserted=18,
                section_coverage={"acc-1": 1.0},
            ),
        ),
    ):
        enabled_app = create_app()
        fake_sess = MagicMock()
        enabled_app.dependency_overrides[get_session] = lambda: fake_sess
        enabled_client = TestClient(enabled_app)
        ok = enabled_client.post("/v1/ingest", json={"ticker": "TSLA", "max_filings": 2})
        assert ok.status_code == 200
        assert ok.json()["status"] == "ingested"
        assert ok.json()["report"]["ticker"] == "TSLA"
