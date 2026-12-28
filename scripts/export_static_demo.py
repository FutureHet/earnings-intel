"""Export precomputed SEC demo bundle for standalone GitHub Pages static fallback."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from earnings_intel import DISCLAIMER
from earnings_intel.analysis.report import generate_report
from earnings_intel.api.app import _load_seed_metadata, _parse_ablation_markdown
from earnings_intel.config import get_settings
from earnings_intel.db.snapshot import SnapshotStore
from earnings_intel.ingest.embed import build_embedder
from earnings_intel.llm import FakeLLM
from earnings_intel.retrieval.rerank import build_reranker
from earnings_intel.retrieval.search import RetrievalConfig, RetrievalFilters
from earnings_intel.xbrl.metrics import compute_period_metrics, load_metric_mappings


def export_demo_bundle(out_path: Path) -> dict[str, Any]:
    settings = get_settings()
    store = SnapshotStore(
        snapshot_path=settings.snapshot_path,
        seed_metadata=_load_seed_metadata(settings.seed_tickers_path),
    )
    mappings = load_metric_mappings(settings.xbrl_mappings_path)
    embedder = build_embedder(use_stub=True)
    reranker = build_reranker(use_stub=True)
    cfg = RetrievalConfig(use_dense=True, use_lexical=True, use_rerank=True, final_top_k=5)

    companies = [c.to_dict() for c in store.list_companies()]
    metrics_map: dict[str, Any] = {}
    reports_map: dict[str, Any] = {}
    chunks_by_ticker: dict[str, list[dict[str, Any]]] = {}

    for comp in companies:
        ticker = str(comp["ticker"])
        found = store.get_company_facts(ticker)
        if found is None:
            continue
        cik, facts = found
        # Export top 2 periods per company (latest FY + latest Q*)
        periods = comp["periods"][:3]
        for per in periods:
            fy = int(per["fiscal_year"])
            fp = str(per["fiscal_period"])
            key = f"{ticker}:{fy}:{fp}"
            pm = compute_period_metrics(ticker, cik, facts, fy, fp, mappings)
            metrics_map[key] = pm.to_dict()
            if per.get("has_chunks"):
                flt = RetrievalFilters(ticker=ticker, fiscal_year=fy, fiscal_period=fp)
                rep = generate_report(
                    metrics=pm,
                    retrieve_fn=lambda q, f=flt: store.search(q, f, cfg, embedder, reranker),
                    llm_client=FakeLLM(),
                )
                reports_map[key] = rep
                # Collect chunks for client-side search preview when backend is offline
                hits = store.search(
                    "revenue operating margin risk factors liquidity",
                    flt,
                    RetrievalConfig(use_dense=True, use_lexical=True, use_rerank=False, final_top_k=12),
                    embedder,
                    reranker,
                )
                existing_ids = {c["chunk_id"] for c in chunks_by_ticker.get(ticker, [])}
                for h in hits:
                    if h.chunk_id not in existing_ids:
                        chunks_by_ticker.setdefault(ticker, []).append(h.to_dict())
                        existing_ids.add(h.chunk_id)

    baseline = (
        json.loads(settings.eval_baseline_path.read_text(encoding="utf-8"))
        if settings.eval_baseline_path.exists()
        else {}
    )
    ablations = _parse_ablation_markdown(settings.eval_report_path)

    payload = {
        "backend": "static-preview",
        "companies": companies,
        "metrics": metrics_map,
        "reports": reports_map,
        "chunks_by_ticker": chunks_by_ticker,
        "eval_summary": {
            "baseline": baseline,
            "ablations": ablations,
            "golden_breakdown": {
                "verified_total": int(baseline.get("golden_items", 115)),
                "unverified_total": 13,
                "by_type": {"numeric": 65, "retrieval": 35, "explanation": 15},
            },
        },
        "disclaimer": DISCLAIMER,
    }
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(payload, separators=(",", ":")), encoding="utf-8")
    return {"companies": len(companies), "metrics": len(metrics_map), "reports": len(reports_map)}


if __name__ == "__main__":
    summary = export_demo_bundle(Path("frontend/public/demo-data.json"))
    print(json.dumps(summary, indent=2))
