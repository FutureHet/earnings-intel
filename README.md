# earnings-intel

Point-in-time SEC filing intelligence combining **deterministic XBRL financial metrics**, **hybrid-retrieval RAG** over 10-K/10-Q filings, a **strict numeric & citation validator**, and a **regression-gated evaluation harness**.

> **Disclaimer:** Informational analysis of public SEC filings only. Not investment advice, financial guidance, or a recommendation to buy, sell, or hold any security.

## Architecture

```mermaid
flowchart LR
    SEC[SEC EDGAR API] -->|5 req/s + disk cache| EDGAR[EdgarAdapter]
    EDGAR -->|companyfacts JSON| XBRL[XBRL Normalizer & Metrics]
    EDGAR -->|10-K / 10-Q HTML| INGEST[Section Extractor & Chunker]
    XBRL --> PG[(Postgres 16 + pgvector)]
    INGEST -->|bge-small-en-v1.5 + tsvector| PG
    PG -->|Dense + Lexical + RRF + bge-reranker-base| RET[Hybrid Retriever]
    XBRL --> REP[Report Engine]
    RET --> REP
    REP -->|Metrics + Passages| LLM[LLMClient: Fake / Ollama / Anthropic]
    LLM --> VAL[Numeric & Citation Validator]
    VAL --> API[FastAPI /v1/reports]
```

## Quickstart

```bash
cp .env.example .env
# Edit SEC_USER_AGENT="Your Name your.email@domain.com" in .env

docker compose up -d
make seed      # Downloads & ingests 10 default tickers from config/seed_tickers.yaml
make serve     # Starts FastAPI on http://localhost:8000
```

## API Endpoints

- `GET /healthz` — Service and database health check.
- `GET /v1/metrics?ticker=AAPL&fiscal_year=2024&fiscal_period=Q4` — Deterministic XBRL metrics with provenance (`source_tag`, `accession`, `filed_date`, `derived`, `reason_code`).
- `POST /v1/search` — Hybrid retrieval debugging with per-stage toggles (`use_dense`, `use_lexical`, `use_rerank`) and `as_of` point-in-time filtering.
- `POST /v1/reports` — Structured JSON report (`headline`, `drivers`, `risks`, `caveats`) plus `validation` findings, stage `timings_ms`, and token/cost metadata.

### Example `POST /v1/reports` Request

```json
{
  "ticker": "AAPL",
  "fiscal_year": 2024,
  "fiscal_period": "Q4",
  "as_of": "2024-11-15"
}
```

### Example Response Shape (Schema Illustration)

```json
{
  "ticker": "AAPL",
  "period": "FY2024-Q4",
  "validation": { "is_valid": true, "findings": [], "checked_numbers": 2, "flagged_numbers": 0 },
  "report": {
    "headline": "Grounded SEC filing summary generated from verified metrics and passages.",
    "drivers": [{ "claim": "...", "metric_refs": ["revenue_yoy"], "citations": ["<accession>:item_7_mda:0:<hash>"], "unverified": false }],
    "risks": [{ "claim": "...", "citations": ["<accession>:item_1a_risk_factors:0:<hash>"], "unverified": false }],
    "caveats": ["Synthesized strictly from supplied XBRL metrics and retrieved filing excerpts."]
  },
  "metadata": { "provider": "fake", "timings_ms": { "select_changes": 0.1, "retrieve": 4.2, "llm_generate": 0.3, "validate": 0.2 } },
  "disclaimer": "Informational analysis of public SEC filings only. Not investment advice, financial guidance, or a recommendation to buy, sell, or hold any security."
}
```

## Evaluation & Ablations

Run the evaluation suite and generate `eval/report.md`:

```bash
make eval
```

See [eval/report.md](eval/report.md) for current ablation status (awaits live SEC ingestion and `human_verified: true` golden items; no synthetic scores are fabricated).

## Limitations (Phase 1)

- Public SEC EDGAR data only (no market prices, earnings transcripts, or frontend).
- Custom company XBRL extension tags not listed in `config/xbrl_mappings.yaml` return `null` with `reason_code: "MISSING_TAG"`.

## License

MIT — see [LICENSE](LICENSE).
