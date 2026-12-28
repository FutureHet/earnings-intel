"""Run evaluation over human-verified golden items with optional CI regression gate."""

from __future__ import annotations

import argparse
import json
import sys
from datetime import date
from pathlib import Path
from typing import Any

from earnings_intel.analysis.report import generate_report
from earnings_intel.analysis.schemas import DriverClaim, ReportPayload, RiskClaim
from earnings_intel.config import get_settings
from earnings_intel.ingest.chunking import ChunkRecord
from earnings_intel.ingest.embed import Embedder, build_embedder
from earnings_intel.llm import FakeLLM, LLMClient
from earnings_intel.retrieval.rerank import Reranker, build_reranker
from earnings_intel.retrieval.search import RetrievalConfig, RetrievalFilters, hybrid_search_memory
from earnings_intel.xbrl.facts import FactRecord
from earnings_intel.xbrl.metrics import compute_period_metrics, load_metric_mappings
from eval.metrics import (
    citation_precision_recall,
    llm_judge_claim_faithfulness,
    mean_reciprocal_rank,
    numeric_accuracy,
    recall_at_k,
    rule_based_claim_faithfulness,
    safe_drop,
    validator_catch_rate,
)

DEFAULT_SNAPSHOT_PATH = Path("eval/fixtures/sec_eval_snapshot.json")


def load_golden_items(golden_dir: Path, verified_only: bool = True) -> list[dict[str, Any]]:
    """Load golden JSONL entries, filtering to ``human_verified: true`` by default."""
    items: list[dict[str, Any]] = []
    for path in sorted(golden_dir.glob("*.jsonl")):
        for line in path.read_text(encoding="utf-8").splitlines():
            stripped = line.strip()
            if not stripped:
                continue
            obj: dict[str, Any] = json.loads(stripped)
            if verified_only and not obj.get("human_verified", False):
                continue
            items.append(obj)
    return items


def load_eval_snapshot(
    snapshot_path: Path = DEFAULT_SNAPSHOT_PATH,
) -> tuple[dict[str, tuple[str, list[FactRecord]]], list[ChunkRecord]]:
    """Load recorded real SEC XBRL facts and filing chunks for offline CI evaluation."""
    if not snapshot_path.exists():
        return ({}, [])
    raw = json.loads(snapshot_path.read_text(encoding="utf-8"))
    facts_by_ticker: dict[str, tuple[str, list[FactRecord]]] = {}
    for ticker, entry in raw.get("companies", {}).items():
        cik = str(entry["cik"])
        records = [
            FactRecord(
                cik=str(f["cik"]),
                tag=str(f["tag"]),
                unit=str(f["unit"]),
                value=float(f["value"]),
                start=date.fromisoformat(f["start"]) if f.get("start") else None,
                end=date.fromisoformat(str(f["end"])),
                fy=int(f["fy"]) if f.get("fy") is not None else None,
                fp=str(f["fp"]) if f.get("fp") is not None else None,
                form=str(f["form"]),
                filed=date.fromisoformat(str(f["filed"])),
                accession=str(f["accession"]),
                frame=str(f["frame"]) if f.get("frame") else None,
            )
            for f in entry.get("facts", [])
        ]
        facts_by_ticker[ticker.upper()] = (cik, records)

    chunks = [
        ChunkRecord(
            chunk_id=str(c["chunk_id"]),
            ticker=str(c["ticker"]).upper(),
            cik=str(c["cik"]),
            form=str(c["form"]),
            fiscal_year=int(c["fiscal_year"]),
            fiscal_period=str(c["fiscal_period"]),
            section=str(c["section"]),
            filed_date=date.fromisoformat(str(c["filed_date"])),
            accession=str(c["accession"]),
            source_url=str(c["source_url"]),
            is_table=bool(c.get("is_table", False)),
            chunk_index=int(c["chunk_index"]),
            token_count=int(c["token_count"]),
            content=str(c["content"]),
        )
        for c in raw.get("chunks", [])
    ]
    return (facts_by_ticker, chunks)


def run_synthetic_validator_probe() -> float:
    """Verify the numeric validator catches 10 adversarial hallucination cases."""
    cases: list[tuple[ReportPayload, list[float], set[str]]] = [
        (
            ReportPayload(
                headline="Synthetic revenue reached $999.9B during the quarter.",
                drivers=[DriverClaim(claim="Margins grew 45.0%.", citations=["c1"])],
            ),
            [100_000_000_000.0, 0.25],
            {"c1"},
        ),
        (
            ReportPayload(headline="Net income totaled $18.4B versus $12.0B."),
            [15_000_000_000.0, 12_000_000_000.0],
            {"c1"},
        ),
        (
            ReportPayload(
                headline="Summary",
                drivers=[DriverClaim(claim="Diluted EPS rose to 7.85.", citations=["c1"])],
            ),
            [6.12],
            {"c1"},
        ),
        (
            ReportPayload(
                headline="Summary",
                drivers=[DriverClaim(claim="Operating margin hit 33.4%.", citations=["c1"])],
            ),
            [0.281],
            {"c1"},
        ),
        (
            ReportPayload(
                headline="Summary",
                risks=[RiskClaim(claim="Debt expanded to $82.5B.", citations=["c1"])],
            ),
            [65_000_000_000.0],
            {"c1"},
        ),
        (
            ReportPayload(headline="Free cash flow was $41.2M for the fiscal period."),
            [29_500_000.0],
            {"c1"},
        ),
        (
            ReportPayload(
                headline="Summary",
                drivers=[DriverClaim(claim="Revenue increased 24.5% YoY.", citations=["c1"])],
            ),
            [0.142],
            {"c1"},
        ),
        (
            ReportPayload(
                headline="Summary",
                caveats=["Cash reserves stood at $53.0B at period end."],
            ),
            [44_100_000_000.0],
            {"c1"},
        ),
        (
            ReportPayload(
                headline="Gross profit reached 142500000000 USD.",
            ),
            [118_000_000_000.0],
            {"c1"},
        ),
        (
            ReportPayload(
                headline="Summary",
                drivers=[DriverClaim(claim="Capex climbed 62% sequentially.", citations=["c1"])],
            ),
            [0.18],
            {"c1"},
        ),
    ]
    return validator_catch_rate(
        corrupted_reports=[c[0] for c in cases],
        allowed_value_lists=[c[1] for c in cases],
        valid_chunk_id_sets=[c[2] for c in cases],
    )


def evaluate_suite(
    golden_dir: Path,
    *,
    verified_only: bool = True,
    retrieval_cfg: RetrievalConfig | None = None,
    corpus: list[ChunkRecord] | None = None,
    facts_by_ticker: dict[str, tuple[str, list[FactRecord]]] | None = None,
    snapshot_path: Path = DEFAULT_SNAPSHOT_PATH,
    use_stub_models: bool | None = None,
    use_llm_judge: bool = False,
    llm_client: LLMClient | None = None,
    embedder: Embedder | None = None,
    reranker: Reranker | None = None,
) -> dict[str, Any]:
    """Compute headline evaluation metrics across golden items."""
    settings = get_settings()
    stub_flag = settings.use_stub_models if use_stub_models is None else use_stub_models
    items = load_golden_items(golden_dir, verified_only=verified_only)
    cfg = retrieval_cfg or RetrievalConfig()
    catch_rate = run_synthetic_validator_probe()

    if facts_by_ticker is None or corpus is None:
        snap_facts, snap_chunks = load_eval_snapshot(snapshot_path)
        if facts_by_ticker is None:
            facts_by_ticker = snap_facts
        if corpus is None:
            corpus = snap_chunks

    mappings = load_metric_mappings(settings.xbrl_mappings_path)

    numeric_items = [i for i in items if i.get("type") == "numeric"]
    retrieval_items = [i for i in items if i.get("type") == "retrieval"]
    explanation_items = [i for i in items if i.get("type") == "explanation"]

    # 1. Numeric accuracy computed dynamically via compute_period_metrics (or predicted_value)
    num_acc: float | None = None
    if numeric_items:
        preds: list[float | None] = []
        targets: list[float] = []
        for item in numeric_items:
            targets.append(float(item["expected_value"]))
            if "predicted_value" in item and item["predicted_value"] is not None:
                preds.append(float(item["predicted_value"]))
                continue
            ticker = str(item["ticker"]).upper()
            if facts_by_ticker and ticker in facts_by_ticker:
                cik, t_facts = facts_by_ticker[ticker]
                as_of_dt = date.fromisoformat(item["as_of"]) if item.get("as_of") else None
                pm = compute_period_metrics(
                    ticker=ticker,
                    cik=cik,
                    facts=t_facts,
                    fiscal_year=int(item["fiscal_year"]),
                    fiscal_period=str(item["fiscal_period"]),
                    mappings=mappings,
                    as_of=as_of_dt,
                )
                mv = pm.metrics.get(str(item["metric"]))
                preds.append(mv.value if mv is not None else None)
            else:
                preds.append(None)
        num_acc = numeric_accuracy(preds, targets, rel_tol=settings.validator_rel_tolerance)

    # Build shared corpus embeddings once for retrieval + explanation evaluations
    active_embedder = embedder or build_embedder(
        model_name=settings.embedding_model,
        dim=settings.embedding_dim,
        use_stub=stub_flag,
    )
    active_reranker = reranker or build_reranker(
        model_name=settings.reranker_model,
        use_stub=stub_flag,
    )
    embeddings: dict[str, list[float]] = {}
    chunk_by_id: dict[str, ChunkRecord] = {}
    if corpus and (retrieval_items or explanation_items):
        vecs = active_embedder.embed([c.content for c in corpus])
        embeddings = {c.chunk_id: v for c, v in zip(corpus, vecs, strict=True)}
        chunk_by_id = {c.chunk_id: c for c in corpus}

    # 2. Retrieval Recall@k and MRR
    rec_k: float | None = None
    mrr_val: float | None = None
    if retrieval_items and corpus:
        retrieved_lists: list[list[str]] = []
        relevant_sets: list[set[str]] = []
        for item in retrieval_items:
            as_of_dt = date.fromisoformat(item["as_of"]) if item.get("as_of") else None
            hits = hybrid_search_memory(
                corpus,
                embeddings,
                str(item["question"]),
                RetrievalFilters(
                    ticker=str(item["ticker"]),
                    fiscal_year=int(item["fiscal_year"]) if item.get("fiscal_year") else None,
                    fiscal_period=str(item["fiscal_period"]) if item.get("fiscal_period") else None,
                    as_of=as_of_dt,
                ),
                cfg,
                active_embedder,
                active_reranker,
            )
            retrieved_lists.append([h.chunk_id for h in hits])
            relevant_sets.append(set(item.get("expected_chunk_ids", [])))
        rec_k = recall_at_k(retrieved_lists, relevant_sets, k=cfg.final_top_k)
        mrr_val = mean_reciprocal_rank(retrieved_lists, relevant_sets)

    # 3. Explanation citation precision/recall and claim faithfulness
    cit_prec: float | None = None
    cit_rec: float | None = None
    faithfulness: float | None = None
    if explanation_items and corpus:
        client = llm_client or FakeLLM()
        cited_sets: list[set[str]] = []
        required_sets: list[set[str]] = []
        faithful_flags: list[bool] = []

        for item in explanation_items:
            ticker = str(item["ticker"]).upper()
            fy = int(item["fiscal_year"])
            fp = str(item["fiscal_period"]).upper()
            as_of_dt = date.fromisoformat(item["as_of"]) if item.get("as_of") else None

            if facts_by_ticker and ticker in facts_by_ticker:
                cik, t_facts = facts_by_ticker[ticker]
                pm = compute_period_metrics(ticker, cik, t_facts, fy, fp, mappings, as_of=as_of_dt)
            else:
                pm = compute_period_metrics(ticker, "0000000000", [], fy, fp, mappings)

            q_text = str(item["question"])
            filters = RetrievalFilters(
                ticker=ticker,
                fiscal_year=fy,
                fiscal_period=fp,
                as_of=as_of_dt,
            )
            rep_out = generate_report(
                metrics=pm,
                retrieve_fn=lambda _q, q_override=q_text, flt=filters: hybrid_search_memory(
                    corpus,
                    embeddings,
                    q_override,
                    flt,
                    cfg,
                    active_embedder,
                    active_reranker,
                ),
                llm_client=client,
            )
            rep_body = rep_out["report"]
            all_cited: set[str] = set()
            all_claims: list[tuple[str, list[str]]] = []
            for drv in rep_body.get("drivers", []):
                cids = [str(c) for c in drv.get("citations", [])]
                all_cited.update(cids)
                all_claims.append((str(drv.get("claim", "")), cids))
            for rsk in rep_body.get("risks", []):
                cids = [str(c) for c in rsk.get("citations", [])]
                all_cited.update(cids)
                all_claims.append((str(rsk.get("claim", "")), cids))

            req_ids = set(item.get("expected_chunk_ids", []))
            if req_ids:
                cited_sets.append(all_cited)
                required_sets.append(req_ids)

            for claim_txt, cids in all_claims:
                ev_texts = [chunk_by_id[c].content for c in cids if c in chunk_by_id]
                ok = bool(ev_texts) and rule_based_claim_faithfulness(
                    claim_txt,
                    ev_texts,
                    min_token_overlap=0.25,
                )
                if ok and use_llm_judge:
                    ok = llm_judge_claim_faithfulness(claim_txt, ev_texts, client)
                faithful_flags.append(ok)

        if required_sets:
            cit_prec, cit_rec = citation_precision_recall(cited_sets, required_sets)
        if faithful_flags:
            faithfulness = round(sum(1 for f in faithful_flags if f) / len(faithful_flags), 4)

    model_backend = (
        "stub (HashStubEmbedder + LexicalOverlapReranker)"
        if stub_flag
        else f"{settings.embedding_model} + {settings.reranker_model}"
    )
    return {
        "mode": cfg.mode_name,
        "model_backend": model_backend,
        "verified_only": verified_only,
        "items_evaluated": len(items),
        "counts": {
            "numeric": len(numeric_items),
            "retrieval": len(retrieval_items),
            "explanation": len(explanation_items),
        },
        "numeric_accuracy": num_acc,
        "recall_at_k": rec_k,
        "mrr": mrr_val,
        "citation_precision": cit_prec,
        "citation_recall": cit_rec,
        "claim_faithfulness": faithfulness,
        "validator_catch_rate": catch_rate,
    }


def check_regression_gate(results: dict[str, Any], baseline_path: Path) -> list[str]:
    """Return regression error strings when headline metrics drop past configured limits."""
    baseline = json.loads(baseline_path.read_text(encoding="utf-8"))
    max_drop = float(baseline.get("max_allowed_drop", 0.02))
    failures: list[str] = []

    for metric_key, base_val in baseline.get("metrics", {}).items():
        if base_val is None:
            continue
        cur_val = results.get(metric_key)
        if cur_val is None:
            failures.append(f"{metric_key}: missing result (baseline={base_val})")
            continue
        drop = safe_drop(float(cur_val), float(base_val))
        if drop > max_drop:
            failures.append(
                f"{metric_key}: regressed from {base_val} to {cur_val} (drop={drop} > {max_drop})"
            )
    return failures


def main() -> None:
    parser = argparse.ArgumentParser(description="Run earnings-intel evaluation harness")
    parser.add_argument("--golden-dir", type=Path, default=Path("eval/golden"))
    parser.add_argument("--snapshot", type=Path, default=DEFAULT_SNAPSHOT_PATH)
    parser.add_argument("--baseline", type=Path, default=Path("eval/baseline.json"))
    parser.add_argument("--gate", action="store_true")
    parser.add_argument("--include-unverified", action="store_true")
    parser.add_argument("--llm-judge", action="store_true")
    args = parser.parse_args()

    results = evaluate_suite(
        args.golden_dir,
        verified_only=not args.include_unverified,
        snapshot_path=args.snapshot,
        use_llm_judge=args.llm_judge,
    )
    print(json.dumps(results, indent=2))

    if args.gate and args.baseline.exists():
        failures = check_regression_gate(results, args.baseline)
        if failures:
            print("EVAL GATE FAILED:", file=sys.stderr)
            for msg in failures:
                print(f"  - {msg}", file=sys.stderr)
            sys.exit(1)


if __name__ == "__main__":
    main()
