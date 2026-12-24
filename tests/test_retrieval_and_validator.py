"""Unit tests for HTML section extraction, chunking, hybrid retrieval, and validator."""

from __future__ import annotations

from datetime import date

from earnings_intel.analysis.schemas import DriverClaim, ReportPayload
from earnings_intel.analysis.validator import validate_report
from earnings_intel.ingest.chunking import chunk_section_blocks
from earnings_intel.ingest.embed import HashStubEmbedder
from earnings_intel.ingest.sections import extract_sections
from earnings_intel.llm.fake import FakeLLM
from earnings_intel.retrieval.fusion import reciprocal_rank_fusion
from earnings_intel.retrieval.rerank import LexicalOverlapReranker
from earnings_intel.retrieval.search import (
    RetrievalConfig,
    RetrievalFilters,
    hybrid_search_memory,
)


def test_section_extraction_and_table_chunking() -> None:
    html = """
    <html><body>
      <h2>Item 2. Management's Discussion and Analysis of Financial Condition</h2>
      <p>Revenue increased 12% year over year driven by cloud infrastructure demand.</p>
      <table><tr><th>Metric</th><th>Q2 2024</th></tr><tr><td>Revenue</td><td>$120B</td></tr></table>
      <h2>Item 1A. Risk Factors</h2>
      <p>Supply chain concentration remains a material operational risk factor.</p>
    </body></html>
    """
    sections = extract_sections(html, "10-Q")
    names = [s.name for s in sections]
    assert "item_2_mda" in names
    assert "item_1a_risk_factors" in names

    chunks = chunk_section_blocks(
        sections[0],
        ticker="ACME",
        cik="0000000001",
        form="10-Q",
        fiscal_year=2024,
        fiscal_period="Q2",
        filed_date=date(2024, 8, 1),
        accession="0001-24-000001",
        source_url="https://sec.gov/example",
    )
    assert any(c.is_table for c in chunks)
    assert all(c.ticker == "ACME" for c in chunks)


def test_rrf_and_period_filter_isolation() -> None:
    fused = reciprocal_rank_fusion([["a", "b", "c"], ["b", "a", "d"]], k=60)
    assert fused[0][0] in {"a", "b"}

    embedder = HashStubEmbedder(dim=64)
    reranker = LexicalOverlapReranker()
    html = (
        "<h2>Item 2. Management's Discussion and Analysis</h2>"
        "<p>Cloud revenue grew strongly.</p>"
    )
    sec = extract_sections(html, "10-Q")[0]
    q2_24 = chunk_section_blocks(
        sec,
        ticker="ACME",
        cik="1",
        form="10-Q",
        fiscal_year=2024,
        fiscal_period="Q2",
        filed_date=date(2024, 8, 1),
        accession="acc-24",
        source_url="https://sec.gov/24",
    )
    q2_23 = chunk_section_blocks(
        sec,
        ticker="ACME",
        cik="1",
        form="10-Q",
        fiscal_year=2023,
        fiscal_period="Q2",
        filed_date=date(2023, 8, 1),
        accession="acc-23",
        source_url="https://sec.gov/23",
    )
    all_chunks = q2_24 + q2_23
    vecs = {
        c.chunk_id: v
        for c, v in zip(all_chunks, embedder.embed([x.content for x in all_chunks]), strict=True)
    }
    hits = hybrid_search_memory(
        all_chunks,
        vecs,
        "cloud revenue",
        RetrievalFilters(ticker="ACME", fiscal_year=2024, fiscal_period="Q2"),
        RetrievalConfig(),
        embedder,
        reranker,
    )
    assert all(h.fiscal_year == 2024 for h in hits)


def test_validator_flags_injected_wrong_number_and_missing_citation() -> None:
    report = ReportPayload(
        headline="Revenue reached $999.0B in Q2.",
        drivers=[
            DriverClaim(
                claim="Operating margin expanded to 25%.",
                metric_refs=["operating_margin"],
                citations=[],
            )
        ],
    )
    res = validate_report(report, allowed_values=[100e9, 0.25], valid_chunk_ids={"c1"})
    codes = {f.code for f in res.findings}
    assert "UNVERIFIED_NUMBER" in codes
    assert "MISSING_CITATION" in codes
    assert report.drivers[0].unverified is True


def test_fake_llm_deterministic() -> None:
    llm = FakeLLM()
    resp = llm.generate("sys", "revenue: 100.0 USD\n[CHUNK: c1]\nCloud revenue grew.")
    assert '"c1"' in resp.text
