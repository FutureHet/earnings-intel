"""Unit tests for report generation, ablation toggles, as_of leakage, and eval CI gate."""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

from earnings_intel.analysis.report import generate_report
from earnings_intel.ingest.chunking import make_chunk_id
from earnings_intel.llm.fake import FakeLLM
from earnings_intel.retrieval.search import RetrievalConfig, RetrievedChunk
from earnings_intel.xbrl.metrics import MetricValue, PeriodMetrics
from eval.metrics import (
    citation_precision_recall,
    llm_judge_claim_faithfulness,
    mean_reciprocal_rank,
    numeric_accuracy,
    recall_at_k,
    rule_based_claim_faithfulness,
)
from eval.run_eval import check_regression_gate, evaluate_suite, load_golden_items


def _sample_metrics() -> PeriodMetrics:
    return PeriodMetrics(
        ticker="ACME",
        cik="0000000001",
        fiscal_year=2024,
        fiscal_period="Q2",
        as_of=date(2024, 8, 15),
        metrics={
            "revenue": MetricValue(
                value=120.0,
                unit="USD",
                period="FY2024-Q2",
                source_tag="Revenues",
                accession="acc-24",
                filed_date=date(2024, 8, 1),
            ),
            "revenue_yoy": MetricValue(
                value=0.15,
                unit="ratio",
                period="FY2024-Q2",
                source_tag="Revenues",
                accession="acc-24",
                filed_date=date(2024, 8, 1),
                derived=True,
            ),
        },
    )


def _sample_chunk() -> RetrievedChunk:
    return RetrievedChunk(
        chunk_id="acc-24:item_2_mda:0:abc123",
        ticker="ACME",
        cik="0000000001",
        form="10-Q",
        fiscal_year=2024,
        fiscal_period="Q2",
        section="item_2_mda",
        filed_date=date(2024, 8, 1),
        accession="acc-24",
        source_url="https://sec.gov/example",
        is_table=False,
        content="Revenue grew 15% year over year driven by cloud infrastructure demand.",
        score=0.92,
        stage="hybrid+rerank",
    )


def test_chunk_id_deterministic_for_idempotency() -> None:
    c1 = make_chunk_id("acc-1", "item_2_mda", 0, "Sample content")
    c2 = make_chunk_id("acc-1", "item_2_mda", 0, "Sample content")
    assert c1 == c2


def test_generate_report_grounded_and_flags_bad_number() -> None:
    metrics = _sample_metrics()
    chunk = _sample_chunk()

    good = generate_report(metrics, lambda _q: [chunk], FakeLLM())
    assert good["validation"]["is_valid"] is True
    assert "timings_ms" in good["metadata"]
    assert "not investment advice" in good["disclaimer"].lower()

    bad_payload = json.dumps(
        {
            "headline": "Revenue hit 999.0 USD.",
            "drivers": [
                {"claim": "Fake growth of 88%.", "metric_refs": ["revenue_yoy"], "citations": []}
            ],
            "risks": [],
            "caveats": [],
        }
    )
    bad = generate_report(metrics, lambda _q: [chunk], FakeLLM(override_response=bad_payload))
    assert bad["validation"]["is_valid"] is False
    codes = {f["code"] for f in bad["validation"]["findings"]}
    assert "UNVERIFIED_NUMBER" in codes
    assert "MISSING_CITATION" in codes


def test_ablation_mode_names() -> None:
    assert (
        RetrievalConfig(use_dense=True, use_lexical=False, use_rerank=False).mode_name
        == "dense-only"
    )
    assert (
        RetrievalConfig(use_dense=False, use_lexical=True, use_rerank=False).mode_name
        == "lexical-only"
    )
    assert RetrievalConfig(use_dense=True, use_lexical=True, use_rerank=False).mode_name == "hybrid"
    assert (
        RetrievalConfig(use_dense=True, use_lexical=True, use_rerank=True).mode_name
        == "hybrid+rerank"
    )


def test_eval_metrics_and_regression_gate(tmp_path: Path) -> None:
    assert numeric_accuracy([100.0, 100.4], [100.0, 100.0], rel_tol=0.005) == 1.0
    assert recall_at_k([["a", "b"], ["c", "d"]], [{"b"}, {"z"}], k=2) == 0.5
    assert mean_reciprocal_rank([["x", "a"], ["a"]], [{"a"}, {"a"}]) == 0.75
    prec, rec = citation_precision_recall([{"c1", "c2"}], [{"c1"}])
    assert prec == 0.5 and rec == 1.0
    assert (
        rule_based_claim_faithfulness("cloud revenue grew strongly", ["cloud revenue grew 15%"])
        is True
    )

    # Golden loader ignores human_verified: false items by default
    gfile = tmp_path / "sample.jsonl"
    gfile.write_text(
        json.dumps({"id": "1", "human_verified": False})
        + "\n"
        + json.dumps({"id": "2", "human_verified": True}),
        encoding="utf-8",
    )
    assert len(load_golden_items(tmp_path, verified_only=True)) == 1
    assert len(load_golden_items(tmp_path, verified_only=False)) == 2

    baseline = tmp_path / "baseline.json"
    baseline.write_text(
        json.dumps({"max_allowed_drop": 0.02, "metrics": {"validator_catch_rate": 1.0}}),
        encoding="utf-8",
    )
    assert check_regression_gate({"validator_catch_rate": 1.0}, baseline) == []
    failures = check_regression_gate({"validator_catch_rate": 0.90}, baseline)
    assert len(failures) == 1 and "regressed" in failures[0]


def test_llm_judge_and_recorded_sec_golden_suite() -> None:
    judge_true = FakeLLM(override_response='{"faithful": true}')
    judge_false = FakeLLM(override_response='{"faithful": false}')
    assert llm_judge_claim_faithfulness("Revenue grew", ["Revenue grew 15%"], judge_true) is True
    assert llm_judge_claim_faithfulness("Revenue grew", ["Unrelated text"], judge_false) is False
    assert llm_judge_claim_faithfulness("Revenue grew", [], judge_true) is False

    golden_dir = Path("eval/golden")
    baseline_path = Path("eval/baseline.json")
    results = evaluate_suite(golden_dir, verified_only=True, use_stub_models=True)
    assert results["items_evaluated"] >= 100
    assert results["numeric_accuracy"] == 1.0
    assert results["validator_catch_rate"] == 1.0
    assert check_regression_gate(results, baseline_path) == []
