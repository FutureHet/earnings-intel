"""FastAPI app with request-ID middleware, dual-mode DB/snapshot backend, and Phase 2 APIs."""

from __future__ import annotations

import json
import time
import uuid
from collections import Counter
from collections.abc import Awaitable, Callable, Iterator
from datetime import date
from pathlib import Path
from typing import Any, Literal

import yaml
from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from earnings_intel import DISCLAIMER, __version__
from earnings_intel.analysis.comparative import generate_comparative_report
from earnings_intel.analysis.diff import compute_narrative_diff, detect_restatements
from earnings_intel.analysis.report import generate_report
from earnings_intel.analysis.schemas import ReportPayload
from earnings_intel.analysis.validator import validate_report
from earnings_intel.analysis.valuation import compute_valuation
from earnings_intel.config import Settings, get_settings
from earnings_intel.db.models import Company, FilingChunk, XbrlFact
from earnings_intel.db.session import get_session
from earnings_intel.db.snapshot import CompanySummary, SnapshotStore
from earnings_intel.ingest.embed import build_embedder
from earnings_intel.ingest.pipeline import ingest_company
from earnings_intel.llm import (
    AnthropicClient,
    FakeLLM,
    LLMClient,
    OllamaClient,
    OpenAICompatibleClient,
)
from earnings_intel.logging_utils import configure_logging, request_id_var
from earnings_intel.retrieval.rerank import build_reranker
from earnings_intel.retrieval.search import (
    RetrievalConfig,
    RetrievalFilters,
    RetrievedChunk,
    hybrid_search_db,
)
from earnings_intel.sources.edgar import EdgarAdapter
from earnings_intel.sources.events import EdgarEventsAdapter
from earnings_intel.sources.insiders import EdgarInsidersAdapter
from earnings_intel.sources.market import YahooChartMarketAdapter
from earnings_intel.xbrl.facts import FactRecord
from earnings_intel.xbrl.metrics import PeriodMetrics, compute_period_metrics, load_metric_mappings


class SearchRequest(BaseModel):
    query: str = Field(min_length=1)
    ticker: str = Field(min_length=1, max_length=16)
    fiscal_year: int | None = None
    fiscal_period: str | None = None
    as_of: date | None = None
    allow_comparison_periods: bool = False
    use_dense: bool | None = None
    use_lexical: bool | None = None
    use_rerank: bool | None = None
    top_k: int | None = Field(default=None, ge=1, le=50)


class ReportRequest(BaseModel):
    ticker: str = Field(min_length=1, max_length=16)
    fiscal_year: int
    fiscal_period: str = Field(pattern="^(Q1|Q2|Q3|Q4|FY|q1|q2|q3|q4|fy)$")
    as_of: date | None = None
    llm_provider: Literal["fake", "anthropic", "openai", "ollama"] | None = None


class ValidateRequest(BaseModel):
    report: ReportPayload
    allowed_values: list[float] = Field(default_factory=list)
    valid_chunk_ids: list[str] = Field(default_factory=list)
    rel_tol: float = Field(default=0.005, ge=0.0, le=0.1)


class IngestRequest(BaseModel):
    ticker: str = Field(min_length=1, max_length=16)
    max_filings: int = Field(default=4, ge=1, le=20)
    sector: str | None = None


class ComparativeQARequest(BaseModel):
    tickers: list[str] = Field(min_length=2, max_length=5)
    question: str = Field(min_length=3)
    as_of: date | None = None
    llm_provider: Literal["fake", "anthropic", "openai", "ollama"] | None = None


def _build_llm(settings: Settings, provider_override: str | None = None) -> LLMClient:
    provider = provider_override or settings.llm_provider
    if provider == "anthropic":
        return AnthropicClient(
            api_key=settings.anthropic_api_key,
            model=settings.llm_model,
            base_url=settings.anthropic_base_url,
        )
    if provider == "openai":
        return OpenAICompatibleClient(
            api_key=settings.openai_api_key,
            model=settings.openai_model,
            base_url=settings.openai_base_url,
        )
    if provider == "ollama":
        return OllamaClient(
            model=settings.ollama_model,
            base_url=settings.ollama_base_url,
        )
    return FakeLLM()


def _load_seed_metadata(path: Path) -> dict[str, dict[str, Any]]:
    if not path.exists():
        return {}
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    return {
        str(entry["symbol"]).upper(): dict(entry)
        for entry in raw.get("tickers", [])
        if isinstance(entry, dict) and entry.get("symbol")
    }


def _db_is_available(session: Session) -> bool:
    try:
        session.execute(text("SELECT 1"))
        return True
    except Exception:
        return False


def _use_snapshot_backend(settings: Settings, session: Session, snapshot: SnapshotStore) -> bool:
    if settings.data_backend == "snapshot":
        return True
    if settings.data_backend == "postgres":
        return False
    # Auto mode: prefer Postgres when online; fall back seamlessly to recorded SEC snapshot.
    if _db_is_available(session):
        return False
    return snapshot.is_loaded


def _load_facts_from_db(session: Session, ticker: str) -> tuple[str, list[FactRecord]]:
    company = session.scalar(select(Company).where(Company.ticker == ticker.upper()))
    if company is None:
        raise HTTPException(status_code=404, detail=f"Ticker {ticker.upper()} not ingested")
    rows = session.scalars(select(XbrlFact).where(XbrlFact.cik == company.cik)).all()
    facts = [
        FactRecord(
            cik=r.cik,
            tag=r.tag,
            unit=r.unit,
            value=r.value,
            start=r.start_date,
            end=r.end_date,
            fy=r.fy,
            fp=r.fp,
            form=r.form,
            filed=r.filed_date,
            accession=r.accession,
            frame=r.frame,
        )
        for r in rows
    ]
    return company.cik, facts


def _load_facts(
    settings: Settings,
    session: Session,
    snapshot: SnapshotStore,
    ticker: str,
) -> tuple[str, list[FactRecord], str]:
    if _use_snapshot_backend(settings, session, snapshot):
        found = snapshot.get_company_facts(ticker)
        if found is None:
            raise HTTPException(
                status_code=404,
                detail=f"Ticker {ticker.upper()} not found in snapshot",
            )
        return found[0], found[1], "snapshot"
    cik, facts = _load_facts_from_db(session, ticker)
    return cik, facts, "postgres"


def _list_companies_from_db(session: Session) -> list[CompanySummary]:
    companies = session.scalars(select(Company).order_by(Company.ticker)).all()
    summaries: list[CompanySummary] = []
    for comp in companies:
        fact_count = int(
            session.scalar(select(func.count(XbrlFact.id)).where(XbrlFact.cik == comp.cik)) or 0
        )
        chunk_count = int(
            session.scalar(
                select(func.count(FilingChunk.id)).where(FilingChunk.ticker == comp.ticker)
            )
            or 0
        )
        raw_periods = session.execute(
            select(XbrlFact.fy, XbrlFact.fp)
            .where(XbrlFact.cik == comp.cik, XbrlFact.fy.is_not(None))
            .distinct()
        ).all()
        chunk_periods = {
            (int(r[0]), str(r[1]))
            for r in session.execute(
                select(FilingChunk.fiscal_year, FilingChunk.fiscal_period)
                .where(FilingChunk.ticker == comp.ticker)
                .distinct()
            ).all()
        }
        valid_periods = [
            (int(fy), str(fp))
            for fy, fp in raw_periods
            if fy is not None and str(fp) in {"Q1", "Q2", "Q3", "Q4", "FY"}
        ]
        valid_periods.sort(
            key=lambda p: (p[0], 5 if p[1] == "FY" else int(p[1][1])),
            reverse=True,
        )
        summaries.append(
            CompanySummary(
                ticker=comp.ticker,
                cik=comp.cik,
                sector=comp.sector,
                fiscal_year_end_month=comp.fiscal_year_end_month,
                periods=[
                    {
                        "fiscal_year": fy,
                        "fiscal_period": fp,
                        "has_chunks": (fy, fp) in chunk_periods,
                    }
                    for fy, fp in valid_periods[:10]
                ],
                fact_count=fact_count,
                chunk_count=chunk_count,
            )
        )
    return summaries


def _parse_ablation_markdown(report_path: Path) -> list[dict[str, Any]]:
    if not report_path.exists():
        return []
    rows: list[dict[str, Any]] = []
    for line in report_path.read_text(encoding="utf-8").splitlines():
        if not line.startswith("| `"):
            continue
        cells = [c.strip().strip("`") for c in line.strip("|").split("|")]
        if len(cells) < 9:
            continue
        rows.append(
            {
                "mode": cells[0],
                "items_evaluated": int(cells[1]),
                "numeric_accuracy": None if cells[2] == "pending" else float(cells[2]),
                "recall_at_k": None if cells[3] == "pending" else float(cells[3]),
                "mrr": None if cells[4] == "pending" else float(cells[4]),
                "citation_precision": None if cells[5] == "pending" else float(cells[5]),
                "citation_recall": None if cells[6] == "pending" else float(cells[6]),
                "claim_faithfulness": None if cells[7] == "pending" else float(cells[7]),
                "validator_catch_rate": None if cells[8] == "pending" else float(cells[8]),
            }
        )
    return rows


def create_app() -> FastAPI:
    settings = get_settings()
    configure_logging(settings.log_level)
    snapshot = SnapshotStore(
        snapshot_path=settings.snapshot_path,
        seed_metadata=_load_seed_metadata(settings.seed_tickers_path),
    )

    application = FastAPI(
        title="earnings-intel",
        version=__version__,
        description="Point-in-time SEC filing intelligence. " + DISCLAIMER,
    )

    origins = [o.strip() for o in settings.cors_origins.split(",") if o.strip()]
    application.add_middleware(
        CORSMiddleware,
        allow_origins=origins or ["*"],
        allow_credentials=False,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @application.middleware("http")
    async def add_request_id(
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        req_id = request.headers.get("X-Request-ID") or str(uuid.uuid4())
        token = request_id_var.set(req_id)
        start = time.perf_counter()
        try:
            response = await call_next(request)
        finally:
            request_id_var.reset(token)
        response.headers["X-Request-ID"] = req_id
        response.headers["X-Elapsed-Ms"] = f"{(time.perf_counter() - start) * 1000.0:.2f}"
        return response

    @application.get("/healthz")
    def healthz(session: Session = Depends(get_session)) -> dict[str, Any]:
        db_ok = _db_is_available(session)
        active_backend = (
            "snapshot"
            if settings.data_backend == "snapshot" or (not db_ok and snapshot.is_loaded)
            else "postgres"
        )
        return {
            "status": "ok" if db_ok else "degraded",
            "version": __version__,
            "db_ok": db_ok,
            "snapshot_ready": snapshot.is_loaded,
            "active_backend": active_backend,
            "disclaimer": DISCLAIMER,
        }

    @application.get("/v1/companies")
    def list_companies(session: Session = Depends(get_session)) -> dict[str, Any]:
        if _use_snapshot_backend(settings, session, snapshot):
            items = snapshot.list_companies()
            backend = "snapshot"
        else:
            items = _list_companies_from_db(session)
            backend = "postgres"
            if not items and settings.data_backend == "auto" and snapshot.is_loaded:
                items = snapshot.list_companies()
                backend = "snapshot"
        return {
            "backend": backend,
            "count": len(items),
            "companies": [c.to_dict() for c in items],
            "disclaimer": DISCLAIMER,
        }

    @application.get("/v1/metrics")
    def get_metrics(
        ticker: str = Query(..., min_length=1, max_length=16),
        fiscal_year: int = Query(...),
        fiscal_period: str = Query(..., pattern="^(Q1|Q2|Q3|Q4|FY|q1|q2|q3|q4|fy)$"),
        as_of: date | None = Query(default=None),
        session: Session = Depends(get_session),
    ) -> dict[str, Any]:
        cik, facts, backend = _load_facts(settings, session, snapshot, ticker)
        mappings = load_metric_mappings(settings.xbrl_mappings_path)
        result = compute_period_metrics(
            ticker=ticker.upper(),
            cik=cik,
            facts=facts,
            fiscal_year=fiscal_year,
            fiscal_period=fiscal_period.upper(),
            mappings=mappings,
            as_of=as_of,
        )
        payload = result.to_dict()
        payload["backend"] = backend
        payload["disclaimer"] = DISCLAIMER
        return payload

    @application.get("/v1/compare")
    def compare_periods(
        ticker: str = Query(..., min_length=1, max_length=16),
        fiscal_year: int = Query(...),
        fiscal_period: str = Query(..., pattern="^(Q1|Q2|Q3|Q4|FY|q1|q2|q3|q4|fy)$"),
        compare_fiscal_year: int = Query(...),
        compare_fiscal_period: str = Query(..., pattern="^(Q1|Q2|Q3|Q4|FY|q1|q2|q3|q4|fy)$"),
        as_of: date | None = Query(default=None),
        compare_as_of: date | None = Query(default=None),
        session: Session = Depends(get_session),
    ) -> dict[str, Any]:
        cik, facts, backend = _load_facts(settings, session, snapshot, ticker)
        mappings = load_metric_mappings(settings.xbrl_mappings_path)
        cur = compute_period_metrics(
            ticker=ticker.upper(),
            cik=cik,
            facts=facts,
            fiscal_year=fiscal_year,
            fiscal_period=fiscal_period.upper(),
            mappings=mappings,
            as_of=as_of,
        )
        base = compute_period_metrics(
            ticker=ticker.upper(),
            cik=cik,
            facts=facts,
            fiscal_year=compare_fiscal_year,
            fiscal_period=compare_fiscal_period.upper(),
            mappings=mappings,
            as_of=compare_as_of,
        )
        deltas: dict[str, dict[str, Any]] = {}
        for key, cur_mv in cur.metrics.items():
            if key.endswith(("_yoy", "_qoq", "_bps")):
                continue
            base_mv = base.metrics.get(key)
            abs_diff: float | None = None
            pct_diff: float | None = None
            if cur_mv.value is not None and base_mv is not None and base_mv.value is not None:
                abs_diff = round(cur_mv.value - base_mv.value, 6)
                if base_mv.value != 0:
                    pct_diff = round((cur_mv.value - base_mv.value) / abs(base_mv.value), 6)
            deltas[key] = {
                "unit": cur_mv.unit,
                "current": cur_mv.value,
                "baseline": base_mv.value if base_mv else None,
                "abs_change": abs_diff,
                "pct_change": pct_diff,
                "restated": (
                    fiscal_year == compare_fiscal_year
                    and fiscal_period.upper() == compare_fiscal_period.upper()
                    and abs_diff not in (None, 0.0)
                ),
            }
        return {
            "ticker": ticker.upper(),
            "cik": cik,
            "backend": backend,
            "current": cur.to_dict(),
            "baseline": base.to_dict(),
            "deltas": deltas,
            "disclaimer": DISCLAIMER,
        }

    def _run_search(
        session: Session,
        query: str,
        filters: RetrievalFilters,
        cfg: RetrievalConfig,
    ) -> tuple[list[RetrievedChunk], str]:
        embedder = build_embedder(
            model_name=settings.embedding_model,
            dim=settings.embedding_dim,
            use_stub=settings.use_stub_models,
        )
        reranker = build_reranker(
            model_name=settings.reranker_model,
            use_stub=settings.use_stub_models,
        )
        if _use_snapshot_backend(settings, session, snapshot):
            return snapshot.search(query, filters, cfg, embedder, reranker), "snapshot"
        return hybrid_search_db(session, query, filters, cfg, embedder, reranker), "postgres"

    @application.post("/v1/search")
    def search_chunks(
        req: SearchRequest,
        session: Session = Depends(get_session),
    ) -> dict[str, Any]:
        cfg = RetrievalConfig(
            use_dense=settings.retrieval_use_dense if req.use_dense is None else req.use_dense,
            use_lexical=(
                settings.retrieval_use_lexical if req.use_lexical is None else req.use_lexical
            ),
            use_rerank=settings.retrieval_use_rerank if req.use_rerank is None else req.use_rerank,
            rrf_k=settings.retrieval_rrf_k,
            candidates_per_stage=settings.retrieval_candidates_per_stage,
            rerank_top_k=settings.retrieval_rerank_top_k,
            final_top_k=req.top_k or settings.retrieval_final_top_k,
        )
        filters = RetrievalFilters(
            ticker=req.ticker.upper(),
            fiscal_year=req.fiscal_year,
            fiscal_period=req.fiscal_period.upper() if req.fiscal_period else None,
            as_of=req.as_of,
            allow_comparison_periods=req.allow_comparison_periods,
        )
        hits, backend = _run_search(session, req.query, filters, cfg)
        return {
            "backend": backend,
            "mode": cfg.mode_name,
            "count": len(hits),
            "results": [h.to_dict() for h in hits],
            "disclaimer": DISCLAIMER,
        }

    @application.post("/v1/search/ablate")
    def ablate_search(
        req: SearchRequest,
        session: Session = Depends(get_session),
    ) -> dict[str, Any]:
        filters = RetrievalFilters(
            ticker=req.ticker.upper(),
            fiscal_year=req.fiscal_year,
            fiscal_period=req.fiscal_period.upper() if req.fiscal_period else None,
            as_of=req.as_of,
            allow_comparison_periods=req.allow_comparison_periods,
        )
        top_k = req.top_k or min(5, settings.retrieval_final_top_k)
        configs = [
            RetrievalConfig(use_dense=True, use_lexical=False, use_rerank=False, final_top_k=top_k),
            RetrievalConfig(use_dense=False, use_lexical=True, use_rerank=False, final_top_k=top_k),
            RetrievalConfig(use_dense=True, use_lexical=True, use_rerank=False, final_top_k=top_k),
            RetrievalConfig(use_dense=True, use_lexical=True, use_rerank=True, final_top_k=top_k),
        ]
        modes_out: dict[str, list[dict[str, Any]]] = {}
        backend = "postgres"
        for cfg in configs:
            hits, backend = _run_search(session, req.query, filters, cfg)
            modes_out[cfg.mode_name] = [h.to_dict() for h in hits]
        return {
            "backend": backend,
            "query": req.query,
            "ticker": req.ticker.upper(),
            "modes": modes_out,
            "disclaimer": DISCLAIMER,
        }

    @application.post("/v1/reports")
    def create_report(
        req: ReportRequest,
        session: Session = Depends(get_session),
    ) -> dict[str, Any]:
        cik, facts, backend = _load_facts(settings, session, snapshot, req.ticker)
        mappings = load_metric_mappings(settings.xbrl_mappings_path)
        metrics = compute_period_metrics(
            ticker=req.ticker.upper(),
            cik=cik,
            facts=facts,
            fiscal_year=req.fiscal_year,
            fiscal_period=req.fiscal_period.upper(),
            mappings=mappings,
            as_of=req.as_of,
        )
        cfg = RetrievalConfig(
            use_dense=settings.retrieval_use_dense,
            use_lexical=settings.retrieval_use_lexical,
            use_rerank=settings.retrieval_use_rerank,
            rrf_k=settings.retrieval_rrf_k,
            candidates_per_stage=settings.retrieval_candidates_per_stage,
            rerank_top_k=settings.retrieval_rerank_top_k,
            final_top_k=settings.retrieval_final_top_k,
        )
        filters = RetrievalFilters(
            ticker=req.ticker.upper(),
            fiscal_year=req.fiscal_year,
            fiscal_period=req.fiscal_period.upper(),
            as_of=req.as_of,
        )
        llm_client = _build_llm(settings, provider_override=req.llm_provider)
        out = generate_report(
            metrics=metrics,
            retrieve_fn=lambda q: _run_search(session, q, filters, cfg)[0],
            llm_client=llm_client,
            growth_threshold=settings.notable_growth_pct,
            margin_bps_threshold=settings.notable_margin_bps,
            rel_tol=settings.validator_rel_tolerance,
        )
        out["backend"] = backend
        return out

    @application.post("/v1/validate")
    def validate_payload(req: ValidateRequest) -> dict[str, Any]:
        result = validate_report(
            req.report,
            allowed_values=req.allowed_values,
            valid_chunk_ids=set(req.valid_chunk_ids),
            rel_tol=req.rel_tol,
        )
        return {
            "validation": result.model_dump(),
            "report": req.report.model_dump(),
            "disclaimer": DISCLAIMER,
        }

    @application.get("/v1/eval/summary")
    def get_eval_summary() -> dict[str, Any]:
        baseline: dict[str, Any] = {}
        if settings.eval_baseline_path.exists():
            baseline = json.loads(settings.eval_baseline_path.read_text(encoding="utf-8"))
        ablations = _parse_ablation_markdown(settings.eval_report_path)

        by_type: Counter[str] = Counter()
        by_ticker: Counter[str] = Counter()
        verified_count = 0
        unverified_count = 0
        if settings.eval_golden_dir.exists():
            for path in sorted(settings.eval_golden_dir.glob("*.jsonl")):
                for line in path.read_text(encoding="utf-8").splitlines():
                    stripped = line.strip()
                    if not stripped:
                        continue
                    row = json.loads(stripped)
                    if row.get("human_verified", False):
                        verified_count += 1
                        by_type[str(row.get("type", "unknown"))] += 1
                        by_ticker[str(row.get("ticker", "unknown"))] += 1
                    else:
                        unverified_count += 1

        return {
            "baseline": baseline,
            "ablations": ablations,
            "golden_breakdown": {
                "verified_total": verified_count,
                "unverified_total": unverified_count,
                "by_type": dict(by_type),
                "by_ticker": dict(by_ticker),
            },
            "disclaimer": DISCLAIMER,
        }

    @application.get("/v1/events")
    def get_corporate_events(
        ticker: str = Query(..., min_length=1, max_length=16),
        as_of: date | None = Query(default=None),
        limit: int = Query(default=10, ge=1, le=30),
    ) -> dict[str, Any]:
        cached_events = snapshot.get_events(ticker, as_of=as_of, limit=limit)
        if cached_events:
            return {
                "ticker": ticker.upper(),
                "source": "snapshot",
                "count": len(cached_events),
                "events": cached_events,
                "disclaimer": DISCLAIMER,
            }
        adapter = EdgarAdapter(
            user_agent=settings.sec_user_agent,
            cache_dir=settings.sec_cache_dir,
            max_rps=settings.sec_max_rps,
            timeout_seconds=settings.sec_timeout_seconds,
            max_retries=settings.sec_max_retries,
        )
        try:
            events = EdgarEventsAdapter(adapter).list_events(ticker, as_of=as_of, limit=limit)
        except Exception as exc:
            raise HTTPException(
                status_code=503,
                detail=f"Unable to fetch 8-K events for {ticker.upper()}: {exc}",
            ) from exc
        return {
            "ticker": ticker.upper(),
            "source": "edgar",
            "count": len(events),
            "events": [e.to_dict() for e in events],
            "disclaimer": DISCLAIMER,
        }

    @application.get("/v1/restatements")
    def get_restatements(
        ticker: str = Query(..., min_length=1, max_length=16),
        as_of: date | None = Query(default=None),
        session: Session = Depends(get_session),
    ) -> dict[str, Any]:
        cik, facts, backend = _load_facts(settings, session, snapshot, ticker)
        findings = detect_restatements(ticker, facts, as_of=as_of)
        return {
            "ticker": ticker.upper(),
            "cik": cik,
            "backend": backend,
            "count": len(findings),
            "restatements": [f.to_dict() for f in findings],
            "disclaimer": DISCLAIMER,
        }

    @application.get("/v1/diff")
    def get_narrative_diff(
        ticker: str = Query(..., min_length=1, max_length=16),
        section: str = Query(default="item_1a_risk_factors"),
        as_of: date | None = Query(default=None),
        session: Session = Depends(get_session),
    ) -> dict[str, Any]:
        if _use_snapshot_backend(settings, session, snapshot):
            raw_chunks = snapshot.get_chunks(ticker, section=section, as_of=as_of)
            chunk_tuples = [
                (c.filed_date, c.fiscal_year, c.fiscal_period, c.is_table, c.content)
                for c in raw_chunks
            ]
            backend = "snapshot"
        else:
            stmt = select(FilingChunk).where(
                FilingChunk.ticker == ticker.upper(),
                FilingChunk.section == section,
            )
            if as_of is not None:
                stmt = stmt.where(FilingChunk.filed_date <= as_of)
            rows = session.scalars(stmt).all()
            chunk_tuples = [
                (r.filed_date, r.fiscal_year, r.fiscal_period, r.is_table, r.content) for r in rows
            ]
            backend = "postgres"

        by_period: dict[tuple[date, int, str], list[str]] = {}
        for filed_dt, fy, fp, is_tbl, content in chunk_tuples:
            if is_tbl:
                continue
            by_period.setdefault((filed_dt, fy, fp), []).append(content)
        ordered = sorted(by_period.items(), key=lambda item: item[0], reverse=True)
        if len(ordered) < 2:
            return {
                "ticker": ticker.upper(),
                "section": section,
                "backend": backend,
                "available_periods": [f"FY{k[1]}-{k[2]}" for k, _ in ordered],
                "diff": None,
                "note": "At least two filings with matching sections are required for diffing.",
                "disclaimer": DISCLAIMER,
            }
        (cur_key, cur_texts), (base_key, base_texts) = ordered[0], ordered[1]
        diff = compute_narrative_diff(
            ticker=ticker,
            section=section,
            current_period=f"FY{cur_key[1]}-{cur_key[2]}",
            baseline_period=f"FY{base_key[1]}-{base_key[2]}",
            current_texts=cur_texts,
            baseline_texts=base_texts,
        )
        return {
            "ticker": ticker.upper(),
            "section": section,
            "backend": backend,
            "diff": diff.to_dict(),
            "disclaimer": DISCLAIMER,
        }

    @application.get("/v1/screener")
    def screen_companies(
        sector: str | None = Query(default=None),
        min_revenue_yoy: float | None = Query(default=None),
        min_operating_margin: float | None = Query(default=None),
        as_of: date | None = Query(default=None),
        session: Session = Depends(get_session),
    ) -> dict[str, Any]:
        use_snap = _use_snapshot_backend(settings, session, snapshot)
        companies = snapshot.list_companies() if use_snap else _list_companies_from_db(session)
        backend = "snapshot" if use_snap else "postgres"
        mappings = load_metric_mappings(settings.xbrl_mappings_path)

        rows_out: list[dict[str, Any]] = []
        for comp in companies:
            if sector and (comp.sector or "").lower() != sector.lower():
                continue
            fy_periods = [p for p in comp.periods if p["fiscal_period"] == "FY"]
            target = fy_periods[0] if fy_periods else (comp.periods[0] if comp.periods else None)
            if target is None:
                continue
            cik, facts, _ = _load_facts(settings, session, snapshot, comp.ticker)
            pm = compute_period_metrics(
                ticker=comp.ticker,
                cik=cik,
                facts=facts,
                fiscal_year=int(target["fiscal_year"]),
                fiscal_period=str(target["fiscal_period"]),
                mappings=mappings,
                as_of=as_of,
            )
            rev_yoy = pm.metrics["revenue_yoy"].value
            op_margin = pm.metrics["operating_margin"].value
            if min_revenue_yoy is not None and (rev_yoy is None or rev_yoy < min_revenue_yoy):
                continue
            if min_operating_margin is not None and (
                op_margin is None or op_margin < min_operating_margin
            ):
                continue
            rows_out.append(
                {
                    "ticker": comp.ticker,
                    "cik": comp.cik,
                    "sector": comp.sector,
                    "period": pm.period_label,
                    "revenue": pm.metrics["revenue"].value,
                    "revenue_yoy": rev_yoy,
                    "operating_margin": op_margin,
                    "net_margin": pm.metrics["net_margin"].value,
                    "free_cash_flow": pm.metrics["free_cash_flow"].value,
                    "diluted_eps": pm.metrics["diluted_eps"].value,
                }
            )
        rows_out.sort(key=lambda r: float(r["revenue"] or 0.0), reverse=True)
        return {
            "backend": backend,
            "count": len(rows_out),
            "results": rows_out,
            "disclaimer": DISCLAIMER,
        }

    @application.post("/v1/ingest")
    def trigger_live_ingest(
        req: IngestRequest,
        session: Session = Depends(get_session),
    ) -> dict[str, Any]:
        if not settings.allow_live_ingest:
            raise HTTPException(
                status_code=403,
                detail="Live ingestion is disabled (set ALLOW_LIVE_INGEST=true to enable).",
            )
        adapter = EdgarAdapter(
            user_agent=settings.sec_user_agent,
            cache_dir=settings.sec_cache_dir,
            max_rps=settings.sec_max_rps,
            timeout_seconds=settings.sec_timeout_seconds,
            max_retries=settings.sec_max_retries,
        )
        embedder = build_embedder(
            model_name=settings.embedding_model,
            dim=settings.embedding_dim,
            use_stub=settings.use_stub_models,
        )
        report = ingest_company(
            session=session,
            adapter=adapter,
            embedder=embedder,
            ticker=req.ticker,
            max_filings=req.max_filings,
            sector=req.sector,
        )
        return {"status": "ingested", "report": report.__dict__, "disclaimer": DISCLAIMER}

    @application.get("/v1/valuation")
    def get_valuation(
        ticker: str = Query(..., min_length=1, max_length=16),
        fiscal_year: int = Query(...),
        fiscal_period: str = Query(..., pattern="^(Q1|Q2|Q3|Q4|FY|q1|q2|q3|q4|fy)$"),
        as_of: date | None = Query(default=None),
        session: Session = Depends(get_session),
    ) -> dict[str, Any]:
        cik, facts, backend = _load_facts(settings, session, snapshot, ticker)
        mappings = load_metric_mappings(settings.xbrl_mappings_path)
        pm = compute_period_metrics(
            ticker=ticker.upper(),
            cik=cik,
            facts=facts,
            fiscal_year=fiscal_year,
            fiscal_period=fiscal_period.upper(),
            mappings=mappings,
            as_of=as_of,
        )
        bars = snapshot.get_price_bars(ticker, as_of=as_of)
        price_source = "snapshot"
        if not bars:
            try:
                bars = YahooChartMarketAdapter().fetch_daily_bars(ticker, as_of=as_of)
                price_source = "yahoo_chart"
            except Exception:
                bars = []
                price_source = "unavailable"
        val = compute_valuation(pm, bars, as_of=as_of).to_dict()
        val["backend"] = backend
        val["price_source"] = price_source
        val["disclaimer"] = DISCLAIMER
        return val

    @application.get("/v1/insiders")
    def get_insider_filings(
        ticker: str = Query(..., min_length=1, max_length=16),
        as_of: date | None = Query(default=None),
        limit: int = Query(default=10, ge=1, le=30),
    ) -> dict[str, Any]:
        cached = snapshot.get_insiders(ticker, as_of=as_of, limit=limit)
        if cached:
            return {
                "ticker": ticker.upper(),
                "source": "snapshot",
                "count": len(cached),
                "filings": cached,
                "disclaimer": DISCLAIMER,
            }
        adapter = EdgarAdapter(
            user_agent=settings.sec_user_agent,
            cache_dir=settings.sec_cache_dir,
            max_rps=settings.sec_max_rps,
            timeout_seconds=settings.sec_timeout_seconds,
            max_retries=settings.sec_max_retries,
        )
        try:
            filings = EdgarInsidersAdapter(adapter).list_insider_filings(
                ticker, as_of=as_of, limit=limit
            )
        except Exception as exc:
            raise HTTPException(
                status_code=503,
                detail=f"Unable to fetch Form 4 filings for {ticker.upper()}: {exc}",
            ) from exc
        return {
            "ticker": ticker.upper(),
            "source": "edgar",
            "count": len(filings),
            "filings": [f.to_dict() for f in filings],
            "disclaimer": DISCLAIMER,
        }

    @application.post("/v1/compare/qa")
    def comparative_qa(
        req: ComparativeQARequest,
        session: Session = Depends(get_session),
    ) -> dict[str, Any]:
        mappings = load_metric_mappings(settings.xbrl_mappings_path)
        use_snap = _use_snapshot_backend(settings, session, snapshot)
        companies_index = {
            c.ticker: c
            for c in (snapshot.list_companies() if use_snap else _list_companies_from_db(session))
        }
        metrics_by_ticker: dict[str, PeriodMetrics] = {}
        period_by_ticker: dict[str, tuple[int, str]] = {}

        for raw_tk in req.tickers:
            tk = raw_tk.upper().strip()
            cik, facts, _ = _load_facts(settings, session, snapshot, tk)
            comp = companies_index.get(tk)
            fy_list = [p for p in (comp.periods if comp else []) if p["fiscal_period"] == "FY"]
            target: dict[str, Any] = (
                fy_list[0]
                if fy_list
                else (
                    comp.periods[0]
                    if comp and comp.periods
                    else {"fiscal_year": 2025, "fiscal_period": "FY"}
                )
            )
            fy, fp = int(target["fiscal_year"]), str(target["fiscal_period"])
            period_by_ticker[tk] = (fy, fp)
            metrics_by_ticker[tk] = compute_period_metrics(
                ticker=tk,
                cik=cik,
                facts=facts,
                fiscal_year=fy,
                fiscal_period=fp,
                mappings=mappings,
                as_of=req.as_of,
            )

        cfg = RetrievalConfig(
            use_dense=settings.retrieval_use_dense,
            use_lexical=settings.retrieval_use_lexical,
            use_rerank=settings.retrieval_use_rerank,
            final_top_k=3,
        )

        def _retrieve_for(tk: str, q: str) -> list[RetrievedChunk]:
            fy, fp = period_by_ticker[tk]
            flt = RetrievalFilters(
                ticker=tk,
                fiscal_year=fy,
                fiscal_period=fp,
                as_of=req.as_of,
            )
            hits, _ = _run_search(session, q, flt, cfg)
            return hits

        llm_client = _build_llm(settings, provider_override=req.llm_provider)
        return generate_comparative_report(
            question=req.question,
            metrics_by_ticker=metrics_by_ticker,
            retrieve_per_ticker=_retrieve_for,
            llm_client=llm_client,
            rel_tol=settings.validator_rel_tolerance,
        )

    @application.post("/v1/reports/stream")
    def stream_report(
        req: ReportRequest,
        session: Session = Depends(get_session),
    ) -> StreamingResponse:
        cik, facts, backend = _load_facts(settings, session, snapshot, req.ticker)
        mappings = load_metric_mappings(settings.xbrl_mappings_path)

        def _event_stream() -> Iterator[str]:
            yield (
                "event: stage\ndata: "
                + json.dumps({"stage": "metrics", "status": "running", "backend": backend})
                + "\n\n"
            )
            pm = compute_period_metrics(
                ticker=req.ticker.upper(),
                cik=cik,
                facts=facts,
                fiscal_year=req.fiscal_year,
                fiscal_period=req.fiscal_period.upper(),
                mappings=mappings,
                as_of=req.as_of,
            )
            yield (
                "event: stage\ndata: "
                + json.dumps({"stage": "retrieve", "status": "running", "period": pm.period_label})
                + "\n\n"
            )
            cfg = RetrievalConfig(
                use_dense=settings.retrieval_use_dense,
                use_lexical=settings.retrieval_use_lexical,
                use_rerank=settings.retrieval_use_rerank,
                final_top_k=settings.retrieval_final_top_k,
            )
            flt = RetrievalFilters(
                ticker=req.ticker.upper(),
                fiscal_year=req.fiscal_year,
                fiscal_period=req.fiscal_period.upper(),
                as_of=req.as_of,
            )
            llm_client = _build_llm(settings, provider_override=req.llm_provider)
            out = generate_report(
                metrics=pm,
                retrieve_fn=lambda q: _run_search(session, q, flt, cfg)[0],
                llm_client=llm_client,
                growth_threshold=settings.notable_growth_pct,
                margin_bps_threshold=settings.notable_margin_bps,
                rel_tol=settings.validator_rel_tolerance,
            )
            out["backend"] = backend
            yield "event: report\ndata: " + json.dumps(out) + "\n\n"
            yield "event: done\ndata: " + json.dumps({"status": "complete"}) + "\n\n"

        return StreamingResponse(_event_stream(), media_type="text/event-stream")

    # Serve built React SPA when frontend/dist exists (single-container full-stack hosting)
    dist_dir = settings.frontend_dist_dir
    assets_dir = dist_dir / "assets"
    index_html = dist_dir / "index.html"
    if assets_dir.exists():
        application.mount("/assets", StaticFiles(directory=assets_dir), name="assets")
    if index_html.exists():

        @application.get("/", include_in_schema=False)
        def serve_spa_root() -> FileResponse:
            return FileResponse(index_html)

        @application.get("/{full_path:path}", include_in_schema=False)
        def serve_spa_fallback(full_path: str) -> FileResponse:
            if full_path.startswith(("v1/", "healthz", "docs", "openapi.json", "redoc")):
                raise HTTPException(status_code=404, detail="Not found")
            candidate = dist_dir / full_path
            if candidate.is_file():
                return FileResponse(candidate)
            return FileResponse(index_html)

    return application


app = create_app()
