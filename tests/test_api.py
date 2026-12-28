"""FastAPI endpoint tests, HTML parser parity tests, and ingestion pipeline unit tests."""

from __future__ import annotations

from collections.abc import Generator
from datetime import date
from typing import Any
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

from earnings_intel.api.app import create_app
from earnings_intel.db.models import Company, Filing, XbrlFact
from earnings_intel.db.session import get_session
from earnings_intel.ingest.embed import build_embedder
from earnings_intel.ingest.filings import parse_html_blocks
from earnings_intel.ingest.pipeline import _infer_filing_period, ingest_company
from earnings_intel.ingest.sections import expected_sections_for_form, extract_sections
from earnings_intel.retrieval.search import RetrievedChunk
from earnings_intel.sources.base import FilingRecord


def _mock_company_and_facts() -> tuple[Company, list[XbrlFact]]:
    company = Company(id=1, ticker="AAPL", cik="0000320193", sector="technology")
    facts = [
        XbrlFact(
            cik="0000320193",
            ticker="AAPL",
            tag="Revenues",
            unit="USD",
            value=94_930_000_000.0,
            start_date=date(2024, 6, 30),
            end_date=date(2024, 9, 28),
            fy=2024,
            fp="Q4",
            form="10-K",
            filed_date=date(2024, 11, 1),
            accession="0000320193-24-000123",
            frame="CY2024Q3",
        ),
        XbrlFact(
            cik="0000320193",
            ticker="AAPL",
            tag="Revenues",
            unit="USD",
            value=89_498_000_000.0,
            start_date=date(2023, 7, 2),
            end_date=date(2023, 9, 30),
            fy=2023,
            fp="Q4",
            form="10-K",
            filed_date=date(2023, 11, 3),
            accession="0000320193-23-000106",
            frame="CY2023Q3",
        ),
    ]
    return company, facts


def _build_client_with_session(fake_session: Any) -> TestClient:
    app = create_app()

    def _override_session() -> Generator[Any, None, None]:
        yield fake_session

    app.dependency_overrides[get_session] = _override_session
    return TestClient(app)


def test_healthz_healthy_and_degraded_with_request_id() -> None:
    ok_session = MagicMock()
    client = _build_client_with_session(ok_session)
    resp = client.get("/healthz", headers={"X-Request-ID": "req-abc-123"})
    assert resp.status_code == 200
    assert resp.headers["X-Request-ID"] == "req-abc-123"
    assert "X-Elapsed-Ms" in resp.headers
    body = resp.json()
    assert body["status"] == "ok"
    assert body["db_ok"] is True
    assert "not investment advice" in body["disclaimer"].lower()

    bad_session = MagicMock()
    bad_session.execute.side_effect = RuntimeError("db offline")
    bad_client = _build_client_with_session(bad_session)
    bad_resp = bad_client.get("/healthz")
    assert bad_resp.status_code == 200
    assert bad_resp.json()["status"] == "degraded"
    assert bad_resp.json()["db_ok"] is False


def test_metrics_endpoint_success_404_and_validation() -> None:
    company, facts = _mock_company_and_facts()
    session = MagicMock()
    session.scalar.return_value = company
    scalars_res = MagicMock()
    scalars_res.all.return_value = facts
    session.scalars.return_value = scalars_res

    client = _build_client_with_session(session)
    resp = client.get(
        "/v1/metrics",
        params={"ticker": "aapl", "fiscal_year": 2024, "fiscal_period": "Q4"},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["ticker"] == "AAPL"
    assert data["metrics"]["revenue"]["value"] == 94_930_000_000.0
    assert data["metrics"]["revenue_yoy"]["value"] is not None

    # Unknown ticker -> 404
    session.scalar.return_value = None
    missing = client.get(
        "/v1/metrics",
        params={"ticker": "ZZZZ", "fiscal_year": 2024, "fiscal_period": "Q4"},
    )
    assert missing.status_code == 404

    # Invalid fiscal_period -> 422
    invalid = client.get(
        "/v1/metrics",
        params={"ticker": "AAPL", "fiscal_year": 2024, "fiscal_period": "Q9"},
    )
    assert invalid.status_code == 422


def test_search_and_reports_endpoints() -> None:
    company, facts = _mock_company_and_facts()
    session = MagicMock()
    session.scalar.return_value = company
    scalars_res = MagicMock()
    scalars_res.all.return_value = facts
    session.scalars.return_value = scalars_res

    hit = RetrievedChunk(
        chunk_id="0000320193-24-000123:item_7_mda:0:deadbeef1234",
        ticker="AAPL",
        cik="0000320193",
        form="10-K",
        fiscal_year=2024,
        fiscal_period="Q4",
        section="item_7_mda",
        filed_date=date(2024, 11, 1),
        accession="0000320193-24-000123",
        source_url="https://www.sec.gov/Archives/edgar/data/320193/example.htm",
        is_table=False,
        content="Services and iPhone revenue drove fourth-quarter net sales growth.",
        score=0.95,
        stage="hybrid+rerank",
    )

    client = _build_client_with_session(session)
    with patch("earnings_intel.api.app.hybrid_search_db", return_value=[hit]):
        s_resp = client.post(
            "/v1/search",
            json={
                "query": "what drove fourth quarter revenue",
                "ticker": "AAPL",
                "fiscal_year": 2024,
                "fiscal_period": "Q4",
                "use_dense": True,
                "use_lexical": False,
                "use_rerank": False,
            },
        )
        assert s_resp.status_code == 200
        s_json = s_resp.json()
        assert s_json["mode"] == "dense-only"
        assert s_json["count"] == 1
        assert s_json["results"][0]["chunk_id"] == hit.chunk_id

        r_resp = client.post(
            "/v1/reports",
            json={"ticker": "AAPL", "fiscal_year": 2024, "fiscal_period": "Q4"},
        )
        assert r_resp.status_code == 200
        r_json = r_resp.json()
        assert r_json["ticker"] == "AAPL"
        assert r_json["validation"]["is_valid"] is True
        assert "timings_ms" in r_json["metadata"]
        assert "not investment advice" in r_json["disclaimer"].lower()


def test_selectolax_and_bs4_html_parser_parity_and_section_fallback() -> None:
    sample_html = """
    <html><body>
      <script>console.log("strip me with plenty of characters");</script>
      <style>.hidden { display: none; font-size: 14px; }</style>
      <div class="wrapper">
        <h2>Part I - Financial Discussion Overview</h2>
        <p>Operating margin improved across enterprise cloud subscriptions during the year.</p>
        <table>
          <tr><th>Segment</th><th>FY2024</th><th>FY2023</th></tr>
          <tr><td>Cloud Services</td><td>$12,400</td><td>$10,100</td></tr>
        </table>
      </div>
    </body></html>
    """
    assert parse_html_blocks("   ") == []
    lex_blocks = parse_html_blocks(sample_html, backend="lexbor")
    bs4_blocks = parse_html_blocks(sample_html, backend="bs4")
    assert lex_blocks == bs4_blocks
    assert any(b.is_table and "Cloud Services | $12,400 | $10,100" in b.text for b in lex_blocks)
    assert all("console.log" not in b.text for b in lex_blocks)

    # Unmatched headings fall back gracefully to full_document
    sections = extract_sections(sample_html, "10-K")
    assert len(sections) == 1
    assert sections[0].name == "full_document"
    assert sections[0].char_count > 50
    assert expected_sections_for_form("8-K") == []


def test_pipeline_period_inference_and_idempotent_ingest() -> None:
    ten_k = FilingRecord(
        ticker="MSFT",
        cik="0000789019",
        form="10-K",
        accession="0000789019-24-000001",
        filing_date=date(2024, 7, 30),
        report_date=date(2024, 6, 30),
        primary_document="msft-20240630.htm",
        source_url="https://www.sec.gov/Archives/edgar/data/789019/msft.htm",
    )
    ten_q = FilingRecord(
        ticker="MSFT",
        cik="0000789019",
        form="10-Q",
        accession="0000789019-24-000002",
        filing_date=date(2024, 10, 30),
        report_date=date(2024, 9, 30),
        primary_document="msft-20240930.htm",
        source_url="https://www.sec.gov/Archives/edgar/data/789019/msftq1.htm",
    )
    assert _infer_filing_period(ten_k) == (2024, "FY")
    assert _infer_filing_period(ten_q) == (2024, "Q3")

    fake_adapter = MagicMock()
    fake_adapter.resolve_cik.return_value = "0000789019"
    fake_adapter.fetch_company_facts.return_value = {
        "cik": 789019,
        "facts": {
            "us-gaap": {
                "Revenues": {
                    "units": {
                        "USD": [
                            {
                                "start": "2023-07-01",
                                "end": "2024-06-30",
                                "val": 245_122_000_000,
                                "fy": 2024,
                                "fp": "FY",
                                "form": "10-K",
                                "filed": "2024-07-30",
                                "accn": "0000789019-24-000001",
                            }
                        ]
                    }
                }
            }
        },
    }
    fake_adapter.list_filings.return_value = [ten_k]
    fake_adapter.fetch_filing_html.return_value = (
        "<h2>Item 7. Management's Discussion and Analysis</h2>"
        "<p>Microsoft Cloud revenue surpassed expectations across Azure workloads.</p>"
        "<h2>Item 1A. Risk Factors</h2>"
        "<p>Data center supply chain constraints could affect capacity expansion.</p>"
    )

    # First run: company and filing do not yet exist in DB
    session1 = MagicMock()
    session1.scalar.side_effect = [None, None]
    embedder = build_embedder(dim=384, use_stub=True)
    report1 = ingest_company(session1, fake_adapter, embedder, "MSFT", max_filings=1)
    assert report1.ticker == "MSFT"
    assert report1.filings_processed == 1
    assert report1.section_coverage["0000789019-24-000001"] > 0.0

    # Second run: company and filing already exist -> idempotent no-op for HTML fetch
    fake_adapter.fetch_filing_html.reset_mock()
    session2 = MagicMock()
    session2.scalar.side_effect = [
        Company(id=1, ticker="MSFT", cik="0000789019"),
        Filing(id=10, company_id=1, accession="0000789019-24-000001"),
    ]
    report2 = ingest_company(session2, fake_adapter, embedder, "MSFT", max_filings=1)
    fake_adapter.fetch_filing_html.assert_not_called()
    assert report2.section_coverage["0000789019-24-000001"] == 1.0
