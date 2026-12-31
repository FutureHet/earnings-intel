# Changelog

All notable changes to `earnings-intel` are documented in this file.
This project adheres to [Semantic Versioning](https://semver.org/).

## [1.0.0] — 2026-12-28

### Added (Phases 4 & 5)
- **Pluggable Market Data & Valuation Engine** (`sources/market.py`, `analysis/valuation.py`): `MarketDataAdapter` protocol with `YahooChartMarketAdapter` and `StooqMarketAdapter`, XBRL `shares_outstanding` fallback mapping, deterministic `Market Cap`, `EV`, `P/E`, `EV/Rev`, `FCF Yield`, and post-filing price reactions (`T+1`, `T+5`, `T+20`).
- **SEC Form 4 Insider Filings** (`sources/insiders.py`): Point-in-time `EdgarInsidersAdapter` and `GET /v1/insiders`.
- **Cross-Company Comparative Q&A & SSE Streaming** (`analysis/comparative.py`): `POST /v1/compare/qa` with multi-issuer XBRL & citation validation and `POST /v1/reports/stream` (`text/event-stream`).
- **UI Workspaces 8 & 9**: Valuation & Form 4 Insiders (with SVG EOD close chart) and Cross-Company Comparative Q&A.
- **Automation**: Weekly scheduled SEC snapshot & eval gate workflow (`.github/workflows/refresh-sec.yml`).

## [0.3.0] — 2026-12-28

### Added (Phase 3)
- **SEC 8-K Corporate Events Adapter** (`sources/events.py`, `GET /v1/events`): Item 2.02 Earnings Releases, Item 5.02 Leadership Changes, Reg FD, and Non-Reliance filings.
- **Narrative Diff & Restatement Audit Engine** (`analysis/diff.py`, `GET /v1/diff`, `GET /v1/restatements`): Deterministic sentence-level Risk Factor drift and cross-accession XBRL restatement detection.
- **Screener & Guarded Live Ingest**: `GET /v1/screener` and `POST /v1/ingest` (guarded by `ALLOW_LIVE_INGEST`).
- **UI Workspaces 6 & 7**: Screener & Restatements and Filing Diff & 8-K Events.

## [0.2.0] — 2026-12-28

### Added (Phase 2)
- **Dual-Mode Backend (`db/snapshot.py`)**: Automatic fallback from Postgres 16 + `pgvector` to the recorded 10-company SEC EDGAR snapshot (`DATA_BACKEND=auto`).
- **Interactive APIs**: `GET /v1/companies`, `GET /v1/compare`, `POST /v1/search/ablate`, `POST /v1/validate`, and `GET /v1/eval/summary`.
- **React 19 + TypeScript Frontend (`frontend/`)**: 5 initial interactive workspaces deployed live to GitHub Pages.
- **Free Cloud Deployment**: Multi-stage `Dockerfile`, `render.yaml`, `.github/workflows/pages.yml`, and `docs/deployment.md`.

## [0.1.0] — 2026-12-28

### Added (Phase 1)
- Deterministic SEC EDGAR XBRL facts normalizer & metrics engine (`Q4 = FY - 9M YTD`, discrete quarterly cash flows, YoY/QoQ, TTM, point-in-time `as_of`).
- Linear-time `selectolax.lexbor` iXBRL HTML5 parser and section extractor (`Item 1A`, `Item 7`, `Item 7A`, `Item 2`).
- Hybrid retrieval (`pgvector` dense + Postgres FTS/BM25 + RRF + reranking) with toggleable ablation stages.
- Provider-agnostic `LLMClient` (`FakeLLM`, `OllamaClient`, `OpenAICompatibleClient`, `AnthropicClient`) and deterministic numeric/citation/non-advisory validator.
- 115 `human_verified: true` SEC EDGAR golden items across 10 issuers, 4-way ablation runner, CI regression gate, and contributor guidelines.
