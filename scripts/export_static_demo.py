"""Export precomputed SEC demo bundle (Phase 2 + Phase 3) for GitHub Pages static fallback."""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path
from typing import Any

from earnings_intel import DISCLAIMER
from earnings_intel.analysis.diff import compute_narrative_diff, detect_restatements
from earnings_intel.analysis.report import generate_report
from earnings_intel.analysis.valuation import compute_valuation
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
    events_by_ticker: dict[str, list[dict[str, Any]]] = {}
    insiders_by_ticker: dict[str, list[dict[str, Any]]] = {}
    valuation_by_ticker: dict[str, dict[str, Any]] = {}
    restatements_by_ticker: dict[str, list[dict[str, Any]]] = {}
    diffs_by_ticker: dict[str, dict[str, Any]] = {}
    screener_rows: list[dict[str, Any]] = []

    for comp in companies:
        ticker = str(comp["ticker"])
        found = store.get_company_facts(ticker)
        if found is None:
            continue
        cik, facts = found
        events_by_ticker[ticker] = store.get_events(ticker, limit=8)
        insiders_by_ticker[ticker] = store.get_insiders(ticker, limit=10)
        restatements_by_ticker[ticker] = [r.to_dict() for r in detect_restatements(ticker, facts)]

        # Narrative diff for Risk Factors (latest two filings)
        rf_chunks = store.get_chunks(ticker, section="item_1a_risk_factors")
        by_period: dict[tuple[date, int, str], list[str]] = {}
        for ch in rf_chunks:
            if not ch.is_table:
                by_period.setdefault((ch.filed_date, ch.fiscal_year, ch.fiscal_period), []).append(
                    ch.content
                )
        ordered = sorted(by_period.items(), key=lambda x: x[0], reverse=True)
        if len(ordered) >= 2:
            (cur_k, cur_t), (base_k, base_t) = ordered[0], ordered[1]
            diffs_by_ticker[ticker] = compute_narrative_diff(
                ticker=ticker,
                section="item_1a_risk_factors",
                current_period=f"FY{cur_k[1]}-{cur_k[2]}",
                baseline_period=f"FY{base_k[1]}-{base_k[2]}",
                current_texts=cur_t,
                baseline_texts=base_t,
            ).to_dict()

        periods = comp["periods"][:3]
        fy_periods = [p for p in comp["periods"] if p["fiscal_period"] == "FY"]
        scr_target = fy_periods[0] if fy_periods else (periods[0] if periods else None)
        if scr_target is not None:
            spm = compute_period_metrics(
                ticker,
                cik,
                facts,
                int(scr_target["fiscal_year"]),
                str(scr_target["fiscal_period"]),
                mappings,
            )
            screener_rows.append(
                {
                    "ticker": ticker,
                    "cik": cik,
                    "sector": comp.get("sector"),
                    "period": spm.period_label,
                    "revenue": spm.metrics["revenue"].value,
                    "revenue_yoy": spm.metrics["revenue_yoy"].value,
                    "operating_margin": spm.metrics["operating_margin"].value,
                    "net_margin": spm.metrics["net_margin"].value,
                    "free_cash_flow": spm.metrics["free_cash_flow"].value,
                    "diluted_eps": spm.metrics["diluted_eps"].value,
                }
            )
            bars = store.get_price_bars(ticker)
            val = compute_valuation(spm, bars).to_dict()
            val["price_source"] = "snapshot"
            valuation_by_ticker[ticker] = val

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
                hits = store.search(
                    "revenue operating margin risk factors liquidity",
                    flt,
                    RetrievalConfig(
                        use_dense=True, use_lexical=True, use_rerank=False, final_top_k=12
                    ),
                    embedder,
                    reranker,
                )
                existing_ids = {c["chunk_id"] for c in chunks_by_ticker.get(ticker, [])}
                for h in hits:
                    if h.chunk_id not in existing_ids:
                        chunks_by_ticker.setdefault(ticker, []).append(h.to_dict())
                        existing_ids.add(h.chunk_id)

    screener_rows.sort(key=lambda r: float(r["revenue"] or 0.0), reverse=True)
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
        "events_by_ticker": events_by_ticker,
        "insiders_by_ticker": insiders_by_ticker,
        "valuation_by_ticker": valuation_by_ticker,
        "restatements_by_ticker": restatements_by_ticker,
        "diffs_by_ticker": diffs_by_ticker,
        "screener": screener_rows,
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
    return {
        "companies": len(companies),
        "screener": len(screener_rows),
        "diffs": len(diffs_by_ticker),
        "events": sum(len(v) for v in events_by_ticker.values()),
    }


if __name__ == "__main__":
    summary = export_demo_bundle(Path("frontend/public/demo-data.json"))
    print(json.dumps(summary, indent=2))
