# earnings-intel

[![CI](https://github.com/FutureHet/earnings-intel/actions/workflows/ci.yml/badge.svg)](https://github.com/FutureHet/earnings-intel/actions/workflows/ci.yml)
[![Eval Regression Gate](https://github.com/FutureHet/earnings-intel/actions/workflows/eval.yml/badge.svg)](https://github.com/FutureHet/earnings-intel/actions/workflows/eval.yml)
[![Pages UI](https://github.com/FutureHet/earnings-intel/actions/workflows/pages.yml/badge.svg)](https://futurehet.github.io/earnings-intel/)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-3776AB.svg)](pyproject.toml)

Point-in-time SEC filing intelligence combining **deterministic XBRL financial metrics**, **hybrid-retrieval RAG** over 10-K/10-Q filings, a **strict numeric & citation validator**, a **regression-gated evaluation harness** (115 verified golden items across 10 issuers), and a **React + TypeScript full-stack web UI**.

- **Interactive Demo UI:** https://futurehet.github.io/earnings-intel/
- **Free Hosting Guide (GitHub Pages + Render + Neon/Supabase `pgvector`):** [docs/deployment.md](docs/deployment.md)

> **Disclaimer:** Informational analysis of public SEC filings only. Not investment advice, financial guidance, or a recommendation to buy, sell, or hold any security.

---

## Problem Statement

LLMs frequently hallucinate financial figures, conflate YTD cash flows with discrete quarters, or leak restated/future numbers into historical analyses. `earnings-intel` enforces a strict two-path architecture:

1. **Structured Path (Deterministic XBRL):** Computes financial metrics, margins, discrete `Q4 = FY - 9M YTD` derivations, YTD cash-flow deltas, YoY/QoQ growth, and TTM figures directly from SEC EDGAR `companyfacts` (`us-gaap`) with ordered YAML tag fallbacks and point-in-time (`filed_date <= as_of`) restatement deduplication.
2. **Unstructured Path (Hybrid RAG + Guardrail Validator):** Extracts `Item 1A`, `Item 7`, `Item 7A` (10-K) and `Part I Item 2`, `Part II Item 1A` (10-Q) from SEC iXBRL HTML (`selectolax.lexbor`), retrieves period-filtered evidence via **Dense + Lexical + Reciprocal Rank Fusion + Reranking**, and runs a deterministic **Validator** that rejects any unverified number, missing citation, or buy/sell/hold advisory language in LLM commentary.

## Architecture

```mermaid
flowchart LR
    SEC["SEC EDGAR API"] -->|"<=5 req/s + disk cache"| EDGAR["EdgarAdapter"]
    EDGAR -->|"companyfacts JSON"| XBRL["XBRL Normalizer & Metrics"]
    EDGAR -->|"10-K / 10-Q iXBRL HTML"| INGEST["Section Extractor & Chunker"]
    XBRL --> PG[("Postgres 16 + pgvector")]
    INGEST -->|"bge-small-en-v1.5 + tsvector"| PG
    PG -->|"Dense + Lexical + RRF + Reranker"| RET["Hybrid Retriever"]
    XBRL --> REP["Report Engine"]
    RET --> REP
    REP -->|"Verified Metrics + Passages"| LLM["LLMClient: Fake / Ollama / OpenAI / Anthropic"]
    LLM --> VAL["Numeric & Citation Validator"]
    VAL --> API["FastAPI /v1/reports"]
```

---

## Quickstart

### Option A: Local Test & Evaluation Suite (Offline, Zero Docker Required)

```bash
git clone https://github.com/FutureHet/earnings-intel.git
cd earnings-intel

uv sync --python 3.11 --extra dev
make lint    # ruff check + ruff format --check + mypy --strict
make test    # offline unit & FastAPI endpoint suite (~89% coverage)
make eval    # runs 115-item verified SEC eval gate + generates eval/report.md
```

### Option B: Full Stack (`Postgres 16 + pgvector` + Live SEC Ingestion)

```bash
cp .env.example .env
# Set SEC_USER_AGENT="Your Name your.email@domain.com" in .env
# Optional: set LLM_PROVIDER=openai|anthropic|ollama and API key

docker compose up -d
make seed      # Downloads & ingests 10 default tickers from config/seed_tickers.yaml
make serve     # Starts FastAPI on http://localhost:8000 (OpenAPI docs at /docs)
```

---

## API Endpoints

- `GET /healthz` — Service, Postgres, and dual-mode `SnapshotStore` health check (`X-Request-ID` & `X-Elapsed-Ms` headers).
- `GET /v1/companies` — Available SEC issuers, sectors, periods, and fact/chunk counts (`postgres` or `snapshot` backend).
- `GET /v1/metrics?ticker=AAPL&fiscal_year=2026&fiscal_period=FY&as_of=2026-11-15` — Deterministic XBRL metrics with full provenance (`source_tag`, `accession`, `filed_date`, `derived`, `reason_code`).
- `GET /v1/compare` — Multi-period or point-in-time (`as_of`) comparison returning per-metric deltas and restatement detection.
- `POST /v1/search` & `POST /v1/search/ablate` — Hybrid retrieval debugging and 4-way side-by-side ablation (`dense-only`, `lexical-only`, `hybrid`, `hybrid+rerank`).
- `POST /v1/reports` — Structured JSON report (`headline`, `drivers`, `risks`, `caveats`) plus `validation` findings, per-stage `timings_ms`, and token/cost accounting.
- `POST /v1/validate` — Live deterministic numeric, citation, and non-advisory validator sandbox.
- `GET /v1/eval/summary` — Live baseline, 4-way ablation table, and 115-item golden breakdown.
- `GET /v1/events?ticker=AAPL` — Point-in-time SEC `8-K` corporate events (Item 2.02 Earnings Releases, Item 5.02 Leadership Changes, Reg FD).
- `GET /v1/diff?ticker=AAPL&section=item_1a_risk_factors` — Deterministic sentence-level narrative drift between filings.
- `GET /v1/restatements?ticker=AAPL` — XBRL restatement audit tracking value revisions across accessions.
- `GET /v1/screener` — Filterable multi-company financial screener across tracked SEC issuers.
- `GET /v1/valuation?ticker=AAPL&fiscal_year=2026&fiscal_period=FY` — Deterministic Valuation Multiples (`Market Cap`, `EV`, `P/E`, `EV/Rev`, `FCF Yield`) + Post-Filing Price Reactions (`T+1`, `T+5`, `T+20`).
- `GET /v1/insiders?ticker=AAPL` — Point-in-time SEC `Form 4` insider ownership filings.
- `POST /v1/compare/qa` — Cross-company comparative Q&A with multi-issuer XBRL & citation validation.
- `POST /v1/reports/stream` — Server-Sent Events (SSE) streaming report pipeline.
- `POST /v1/ingest` — On-demand live SEC ticker ingestion (guarded by `ALLOW_LIVE_INGEST=true`).

## Local Full-Stack Dev (Zero Docker Required)

```bash
# Terminal 1: FastAPI backend (auto-loads 10-company SEC snapshot if Postgres is offline)
make serve

# Terminal 2: React + TypeScript Vite frontend (proxies /v1/* -> localhost:8000)
make dev-frontend
```

### Example `POST /v1/reports` Request & Response

```bash
curl -s -X POST http://localhost:8000/v1/reports \
  -H "Content-Type: application/json" \
  -d '{"ticker": "AAPL", "fiscal_year": 2026, "fiscal_period": "FY", "as_of": "2026-11-15"}'
```

```json
{
  "ticker": "AAPL",
  "cik": "0000320193",
  "period": "FY2026-FY",
  "as_of": "2026-11-15",
  "notable_metrics": ["revenue_yoy", "net_income_yoy"],
  "validation": {
    "is_valid": true,
    "findings": [],
    "checked_numbers": 1,
    "flagged_numbers": 0
  },
  "report": {
    "headline": "Grounded SEC filing summary generated from verified metrics and passages.",
    "drivers": [
      {
        "claim": "Reported revenue_yoy of 0.1508 in filing disclosures (Americas sales increased iPhone Services Mac).",
        "metric_refs": ["revenue_yoy"],
        "citations": ["0000320193-26-000026:item_7_mda:6:087b01106789"],
        "unverified": false
      }
    ],
    "risks": [
      {
        "claim": "Disclosed operational and regulatory risk factors noted: security device artificial intelligence phishing deepfake.",
        "citations": ["0000320193-26-000026:item_1a_risk_factors:18:e2c8e1a727e2"],
        "unverified": false
      }
    ],
    "caveats": [
      "Synthesized strictly from supplied XBRL metrics and retrieved filing excerpts."
    ]
  },
  "metadata": {
    "provider": "fake",
    "model": "fake-deterministic-v1",
    "input_tokens": 642,
    "output_tokens": 58,
    "estimated_cost_usd": 0.0,
    "timings_ms": {
      "select_changes": 0.08,
      "retrieve": 3.41,
      "llm_generate": 0.19,
      "validate": 0.14
    }
  },
  "disclaimer": "Informational analysis of public SEC filings only. Not investment advice, financial guidance, or a recommendation to buy, sell, or hold any security."
}
```

---

## Measured Evaluation & Retrieval Ablation Results

Measured via `make eval` (`eval/ablations.py`) over **115 `human_verified: true` golden items** (`65` XBRL numeric, `35` section retrieval, `15` grounded explanation) spanning **10 public companies** (`AAPL`, `MSFT`, `NVDA`, `WMT`, `COST`, `AMZN`, `GOOGL`, `META`, `JNJ`, `JPM` across Jan/Jun/Aug/Sep/Dec fiscal year-ends) recorded from official SEC EDGAR `companyfacts` and 10-K/10-Q filings (`eval/fixtures/sec_eval_snapshot.json`).

> **Backend Note:** CI runs deterministically with `USE_STUB_MODELS=true` (`HashStubEmbedder` + BM25 + RRF `k=60` + `LexicalOverlapReranker`) and `FakeLLM`, gated on every PR against [`eval/baseline.json`](eval/baseline.json) (`max_allowed_drop: 0.02`). Set `USE_STUB_MODELS=false` with `--extra ml` to evaluate neural `BAAI/bge-small-en-v1.5` + `BAAI/bge-reranker-base`.

| Mode | Verified Items | Numeric Acc | Recall@8 | MRR | Citation Prec | Citation Rec | Faithfulness | Validator Catch |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `dense-only` | 115 | 1.0000 | 1.0000 | 0.9200 | 0.3000 | 0.5333 | 1.0000 | 1.0000 |
| `lexical-only` | 115 | 1.0000 | 1.0000 | 0.9857 | 0.4000 | 0.6667 | 1.0000 | 1.0000 |
| `hybrid` | 115 | 1.0000 | 1.0000 | 0.9667 | 0.3000 | 0.5333 | 1.0000 | 1.0000 |
| `hybrid+rerank` | 115 | 1.0000 | 1.0000 | **1.0000** | 0.3667 | 0.6000 | 1.0000 | **1.0000** |

---

## Documentation & ADRs

- [System Architecture & Failure Modes](docs/architecture.md)
- [ADR 0001: Deterministic XBRL for All Financial Figures](docs/adr/0001-xbrl-for-numbers.md)
- [ADR 0002: Hybrid Retrieval & Measured Ablations](docs/adr/0002-hybrid-retrieval.md)
- [ADR 0003: Discrete Q4 & Quarterly Cash-Flow Derivation](docs/adr/0003-q4-derivation.md)
- [ADR 0004: Point-in-Time (`as_of`) Correctness](docs/adr/0004-point-in-time.md)
- [Contributing Guide](CONTRIBUTING.md) · [Security Policy](SECURITY.md) · [Code of Conduct](CODE_OF_CONDUCT.md)

## Limitations (Phase 1)

- Public SEC EDGAR data only (no market prices, technical indicators, earnings call transcripts, or web UI in Phase 1).
- Company-specific custom XBRL extension tags not mapped in [`config/xbrl_mappings.yaml`](config/xbrl_mappings.yaml) return `null` with `reason_code: "MISSING_TAG"` (e.g., banks such as `JPM` do not report GAAP `GrossProfit` or standard manufacturing `CapEx`).

## License

MIT — see [LICENSE](LICENSE).
