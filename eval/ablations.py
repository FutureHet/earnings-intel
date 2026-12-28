"""Run retrieval ablations (dense, lexical, hybrid, hybrid+rerank) -> eval/report.md."""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import Any

from earnings_intel.config import get_settings
from earnings_intel.ingest.embed import build_embedder
from earnings_intel.retrieval.rerank import build_reranker
from earnings_intel.retrieval.search import RetrievalConfig
from eval.run_eval import DEFAULT_SNAPSHOT_PATH, evaluate_suite, load_eval_snapshot

ABLATION_CONFIGS: list[RetrievalConfig] = [
    RetrievalConfig(use_dense=True, use_lexical=False, use_rerank=False),
    RetrievalConfig(use_dense=False, use_lexical=True, use_rerank=False),
    RetrievalConfig(use_dense=True, use_lexical=True, use_rerank=False),
    RetrievalConfig(use_dense=True, use_lexical=True, use_rerank=True),
]


def _fmt(val: Any) -> str:
    return "pending" if val is None else f"{float(val):.4f}"


def render_report_md(rows: list[dict[str, Any]]) -> str:
    backend = rows[0].get("model_backend", "unknown") if rows else "unknown"
    counts = rows[0].get("counts", {}) if rows else {}
    lines = [
        "# Evaluation & Retrieval Ablation Report",
        "",
        f"- **Model Backend:** `{backend}`",
        f"- **Verified Golden Items Evaluated:** `{rows[0]['items_evaluated'] if rows else 0}` "
        f"(numeric: `{counts.get('numeric', 0)}`, "
        f"retrieval: `{counts.get('retrieval', 0)}`, "
        f"explanation: `{counts.get('explanation', 0)}`)",
        "- **Ground Truth Source:** Official SEC EDGAR XBRL `companyfacts` and 10-K/10-Q filings "
        "(`human_verified: true` items only).",
        "",
        "| Mode | Verified Items | Numeric Acc | Recall@8 | MRR | Citation Prec | Citation Rec | "
        "Faithfulness | Validator Catch |",
        "| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |",
    ]
    for r in rows:
        lines.append(
            f"| `{r['mode']}` | {r['items_evaluated']} | "
            f"{_fmt(r.get('numeric_accuracy'))} | "
            f"{_fmt(r.get('recall_at_k'))} | "
            f"{_fmt(r.get('mrr'))} | "
            f"{_fmt(r.get('citation_precision'))} | "
            f"{_fmt(r.get('citation_recall'))} | "
            f"{_fmt(r.get('claim_faithfulness'))} | "
            f"{_fmt(r.get('validator_catch_rate'))} |"
        )
    lines.append("")
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--golden-dir", type=Path, default=Path("eval/golden"))
    parser.add_argument("--snapshot", type=Path, default=DEFAULT_SNAPSHOT_PATH)
    parser.add_argument("--out", type=Path, default=Path("eval/report.md"))
    args = parser.parse_args()

    settings = get_settings()
    facts_by_ticker, corpus = load_eval_snapshot(args.snapshot)
    embedder = build_embedder(
        model_name=settings.embedding_model,
        dim=settings.embedding_dim,
        use_stub=settings.use_stub_models,
    )
    reranker = build_reranker(
        model_name=settings.reranker_model,
        use_stub=settings.use_stub_models,
    )
    rows = [
        evaluate_suite(
            args.golden_dir,
            retrieval_cfg=cfg,
            corpus=corpus,
            facts_by_ticker=facts_by_ticker,
            embedder=embedder,
            reranker=reranker,
        )
        for cfg in ABLATION_CONFIGS
    ]
    args.out.write_text(render_report_md(rows), encoding="utf-8")
    print(f"Wrote ablation report to {args.out}")


if __name__ == "__main__":
    main()
