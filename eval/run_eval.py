"""Run evaluation over human-verified golden items with optional CI regression gate."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from earnings_intel.analysis.schemas import DriverClaim, ReportPayload
from earnings_intel.ingest.chunking import ChunkRecord
from earnings_intel.ingest.embed import build_embedder
from earnings_intel.retrieval.rerank import build_reranker
from earnings_intel.retrieval.search import RetrievalConfig, RetrievalFilters, hybrid_search_memory
from eval.metrics import (
    mean_reciprocal_rank,
    numeric_accuracy,
    recall_at_k,
    safe_drop,
    validator_catch_rate,
)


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


def run_synthetic_validator_probe() -> float:
    """Verify the numeric validator catches injected wrong figures deterministically."""
    rep = ReportPayload(
        headline="Synthetic revenue reached $999.9B during the quarter.",
        drivers=[
            DriverClaim(
                claim="Margins expanded by 45.0% year over year.",
                metric_refs=["gross_margin"],
                citations=["c1"],
            )
        ],
    )
    return validator_catch_rate(
        corrupted_reports=[rep],
        allowed_value_lists=[[100_000_000_000.0, 0.25]],
        valid_chunk_id_sets=[{"c1"}],
    )


def evaluate_suite(
    golden_dir: Path,
    *,
    verified_only: bool = True,
    retrieval_cfg: RetrievalConfig | None = None,
    corpus: list[ChunkRecord] | None = None,
) -> dict[str, Any]:
    """Compute headline evaluation metrics across golden items."""
    items = load_golden_items(golden_dir, verified_only=verified_only)
    cfg = retrieval_cfg or RetrievalConfig()
    catch_rate = run_synthetic_validator_probe()

    numeric_items = [i for i in items if i.get("type") == "numeric"]
    retrieval_items = [i for i in items if i.get("type") == "retrieval"]

    num_acc = (
        numeric_accuracy(
            [i.get("predicted_value") for i in numeric_items],
            [float(i["expected_value"]) for i in numeric_items],
        )
        if numeric_items
        else None
    )

    rec_k: float | None = None
    mrr_val: float | None = None
    if retrieval_items and corpus:
        embedder = build_embedder(use_stub=True)
        reranker = build_reranker(use_stub=True)
        embeddings = {
            c.chunk_id: vec
            for c, vec in zip(corpus, embedder.embed([x.content for x in corpus]), strict=True)
        }
        retrieved_lists: list[list[str]] = []
        relevant_sets: list[set[str]] = []
        for item in retrieval_items:
            hits = hybrid_search_memory(
                corpus,
                embeddings,
                item["question"],
                RetrievalFilters(
                    ticker=item["ticker"],
                    fiscal_year=item.get("fiscal_year"),
                    fiscal_period=item.get("fiscal_period"),
                ),
                cfg,
                embedder,
                reranker,
            )
            retrieved_lists.append([h.chunk_id for h in hits])
            relevant_sets.append(set(item.get("expected_chunk_ids", [])))
        rec_k = recall_at_k(retrieved_lists, relevant_sets, k=cfg.final_top_k)
        mrr_val = mean_reciprocal_rank(retrieved_lists, relevant_sets)

    return {
        "mode": cfg.mode_name,
        "verified_only": verified_only,
        "items_evaluated": len(items),
        "numeric_accuracy": num_acc,
        "recall_at_k": rec_k,
        "mrr": mrr_val,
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
    parser.add_argument("--baseline", type=Path, default=Path("eval/baseline.json"))
    parser.add_argument("--gate", action="store_true")
    parser.add_argument("--include-unverified", action="store_true")
    args = parser.parse_args()

    results = evaluate_suite(args.golden_dir, verified_only=not args.include_unverified)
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
