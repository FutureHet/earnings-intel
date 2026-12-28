"""FastAPI app with request-ID middleware and structured logging."""

from __future__ import annotations

import time
import uuid
from collections.abc import Awaitable, Callable
from datetime import date
from typing import Any

from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from earnings_intel import DISCLAIMER, __version__
from earnings_intel.analysis.report import generate_report
from earnings_intel.config import Settings, get_settings
from earnings_intel.db.models import Company, XbrlFact
from earnings_intel.db.session import get_session
from earnings_intel.ingest.embed import build_embedder
from earnings_intel.llm import (
    AnthropicClient,
    FakeLLM,
    LLMClient,
    OllamaClient,
    OpenAICompatibleClient,
)
from earnings_intel.logging_utils import configure_logging, request_id_var
from earnings_intel.retrieval.rerank import build_reranker
from earnings_intel.retrieval.search import RetrievalConfig, RetrievalFilters, hybrid_search_db
from earnings_intel.xbrl.facts import FactRecord
from earnings_intel.xbrl.metrics import compute_period_metrics, load_metric_mappings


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


def _build_llm(settings: Settings) -> LLMClient:
    if settings.llm_provider == "anthropic":
        return AnthropicClient(
            api_key=settings.anthropic_api_key,
            model=settings.llm_model,
            base_url=settings.anthropic_base_url,
        )
    if settings.llm_provider == "openai":
        return OpenAICompatibleClient(
            api_key=settings.openai_api_key,
            model=settings.openai_model,
            base_url=settings.openai_base_url,
        )
    if settings.llm_provider == "ollama":
        return OllamaClient(
            model=settings.ollama_model,
            base_url=settings.ollama_base_url,
        )
    return FakeLLM()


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


def create_app() -> FastAPI:
    settings = get_settings()
    configure_logging(settings.log_level)

    application = FastAPI(
        title="earnings-intel",
        version=__version__,
        description="Point-in-time SEC filing intelligence. " + DISCLAIMER,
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
        db_ok = True
        try:
            session.execute(text("SELECT 1"))
        except Exception:
            db_ok = False
        return {
            "status": "ok" if db_ok else "degraded",
            "version": __version__,
            "db_ok": db_ok,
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
        cik, facts = _load_facts_from_db(session, ticker)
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
        payload["disclaimer"] = DISCLAIMER
        return payload

    @application.post("/v1/search")
    def search_chunks(
        req: SearchRequest,
        session: Session = Depends(get_session),
    ) -> dict[str, Any]:
        embedder = build_embedder(
            model_name=settings.embedding_model,
            dim=settings.embedding_dim,
            use_stub=settings.use_stub_models,
        )
        reranker = build_reranker(
            model_name=settings.reranker_model,
            use_stub=settings.use_stub_models,
        )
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
        hits = hybrid_search_db(session, req.query, filters, cfg, embedder, reranker)
        return {
            "mode": cfg.mode_name,
            "count": len(hits),
            "results": [h.to_dict() for h in hits],
            "disclaimer": DISCLAIMER,
        }

    @application.post("/v1/reports")
    def create_report(
        req: ReportRequest,
        session: Session = Depends(get_session),
    ) -> dict[str, Any]:
        cik, facts = _load_facts_from_db(session, req.ticker)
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
        embedder = build_embedder(
            model_name=settings.embedding_model,
            dim=settings.embedding_dim,
            use_stub=settings.use_stub_models,
        )
        reranker = build_reranker(
            model_name=settings.reranker_model,
            use_stub=settings.use_stub_models,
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
        llm_client = _build_llm(settings)
        return generate_report(
            metrics=metrics,
            retrieve_fn=lambda q: hybrid_search_db(session, q, filters, cfg, embedder, reranker),
            llm_client=llm_client,
            growth_threshold=settings.notable_growth_pct,
            margin_bps_threshold=settings.notable_margin_bps,
            rel_tol=settings.validator_rel_tolerance,
        )

    return application


app = create_app()
