"""Tests for Phase 2 dual-mode SnapshotStore and interactive API endpoints."""

from __future__ import annotations

from collections.abc import Generator
from typing import Any
from unittest.mock import MagicMock

from fastapi.testclient import TestClient

from earnings_intel.api.app import create_app
from earnings_intel.db.session import get_session


def _build_snapshot_fallback_client() -> TestClient:
    """Create a TestClient whose Postgres session raises so auto-mode uses SnapshotStore."""
    app = create_app()
    offline_session = MagicMock()
    offline_session.execute.side_effect = RuntimeError("postgres not running")

    def _override_session() -> Generator[Any, None, None]:
        yield offline_session

    app.dependency_overrides[get_session] = _override_session
    return TestClient(app)


def test_companies_and_snapshot_fallback_endpoints() -> None:
    client = _build_snapshot_fallback_client()

    health = client.get("/healthz")
    assert health.status_code == 200
    assert health.json()["snapshot_ready"] is True
    assert health.json()["active_backend"] == "snapshot"

    comps = client.get("/v1/companies")
    assert comps.status_code == 200
    body = comps.json()
    assert body["backend"] == "snapshot"
    assert body["count"] == 10
    tickers = {c["ticker"] for c in body["companies"]}
    assert {"AAPL", "MSFT", "NVDA", "JPM"}.issubset(tickers)

    metrics = client.get(
        "/v1/metrics",
        params={"ticker": "AAPL", "fiscal_year": 2026, "fiscal_period": "FY"},
    )
    assert metrics.status_code == 200
    assert metrics.json()["backend"] == "snapshot"
    assert metrics.json()["metrics"]["revenue"]["value"] == 478_834_000_000.0


def test_compare_periods_endpoint() -> None:
    client = _build_snapshot_fallback_client()
    resp = client.get(
        "/v1/compare",
        params={
            "ticker": "AAPL",
            "fiscal_year": 2026,
            "fiscal_period": "FY",
            "compare_fiscal_year": 2025,
            "compare_fiscal_period": "FY",
        },
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["backend"] == "snapshot"
    assert data["deltas"]["revenue"]["current"] == 478_834_000_000.0
    assert data["deltas"]["revenue"]["baseline"] is not None
    assert data["deltas"]["revenue"]["abs_change"] is not None


def test_ablate_search_and_report_on_snapshot() -> None:
    client = _build_snapshot_fallback_client()
    ablate = client.post(
        "/v1/search/ablate",
        json={
            "query": "Americas net sales iPhone Services Mac",
            "ticker": "AAPL",
            "fiscal_year": 2026,
            "fiscal_period": "FY",
            "top_k": 3,
        },
    )
    assert ablate.status_code == 200
    modes = ablate.json()["modes"]
    assert set(modes.keys()) == {"dense-only", "lexical-only", "hybrid", "hybrid+rerank"}
    assert len(modes["hybrid+rerank"]) >= 1

    rep = client.post(
        "/v1/reports",
        json={"ticker": "AAPL", "fiscal_year": 2026, "fiscal_period": "FY"},
    )
    assert rep.status_code == 200
    assert rep.json()["backend"] == "snapshot"
    assert rep.json()["validation"]["is_valid"] is True


def test_live_validator_sandbox_and_eval_summary_endpoints() -> None:
    client = _build_snapshot_fallback_client()

    val_resp = client.post(
        "/v1/validate",
        json={
            "report": {
                "headline": "Revenue hit $999.9B; Strong Buy recommended.",
                "drivers": [
                    {
                        "claim": "Revenue increased 85% YoY.",
                        "metric_refs": ["revenue_yoy"],
                        "citations": [],
                    }
                ],
                "risks": [],
                "caveats": [],
            },
            "allowed_values": [478_834_000_000.0, 0.15],
            "valid_chunk_ids": ["chunk-1"],
        },
    )
    assert val_resp.status_code == 200
    findings = val_resp.json()["validation"]["findings"]
    codes = {f["code"] for f in findings}
    assert "UNVERIFIED_NUMBER" in codes
    assert "MISSING_CITATION" in codes
    assert "ADVISORY_LANGUAGE" in codes

    eval_resp = client.get("/v1/eval/summary")
    assert eval_resp.status_code == 200
    ev = eval_resp.json()
    assert ev["golden_breakdown"]["verified_total"] >= 100
    assert len(ev["ablations"]) == 4
