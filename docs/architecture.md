# Architecture — `earnings-intel` (Phase 1)

## Data Flow

1. **Ingestion (`sources/` → `ingest/` → `db/`)**
   - `EdgarAdapter` resolves `ticker → CIK` via SEC `company_tickers.json`, enforces ≤5 req/s rate limiting, sends `SEC_USER_AGENT`, caches raw responses on disk, and retries transient 429/5xx errors with exponential backoff.
   - `companyfacts` JSON is normalized into `xbrl_facts` with `filed_date`, `accession`, `start_date`, `end_date`, and `form`.
   - `10-K` / `10-Q` HTML documents are parsed into prose and `is_table` blocks (`selectolax` / `BeautifulSoup`), extracted by target section (`Item 1A`, `Item 7`, `Item 7A` on 10-K; `Item 2`, `Item 1A` on 10-Q), chunked into ~400-token windows with 15% overlap, embedded (`BAAI/bge-small-en-v1.5`), and upserted idempotently into `filing_chunks` (`pgvector` HNSW + Postgres `TSVECTOR` GIN).

2. **Deterministic Metrics (`xbrl/`)**
   - Facts are filtered to `filed_date <= as_of` and deduplicated by `(cik, tag, unit, start_date, end_date)` keeping the latest filing/accession.
   - Tag fallbacks are driven by `config/xbrl_mappings.yaml`.
   - Q4 income-statement metrics are derived as `FY - 9M YTD` when not directly reported; quarterly cash flows are derived from YTD deltas.
   - Missing or inapplicable tags (e.g., `gross_profit` for banks) return `null` with an explicit `reason_code`.

3. **Hybrid Retrieval (`retrieval/`)**
   - Mandatory metadata filters (`ticker`, `fiscal_year`, `fiscal_period`, `filed_date <= as_of`) prevent cross-period or lookahead leakage.
   - Dense (`pgvector` cosine) and lexical (`websearch_to_tsquery` + `ts_rank_cd`) candidates are fused via Reciprocal Rank Fusion (`k=60`) and reranked with `BAAI/bge-reranker-base` (top 50 → top 8).
   - Every stage is toggleable for ablations (`dense-only`, `lexical-only`, `hybrid`, `hybrid+rerank`).

4. **Report Generation & Validation (`llm/` → `analysis/` → `api/`)**
   - `POST /v1/reports` computes metrics, selects notable changes, retrieves supporting passages, and prompts `LLMClient` (`FakeLLM`, `OllamaClient`, or `AnthropicClient`) to emit structured JSON.
   - `validate_report` extracts every numeric token, verifies it against the allowed XBRL value set within `VALIDATOR_REL_TOLERANCE`, checks that every claim cites a valid retrieved `chunk_id`, and flags any advisory buy/sell/hold phrasing.

## Failure Modes & Mitigations

- **SEC rate limits / transient 5xx:** Token-bucket/interval limiter (≤5 req/s) + disk cache + exponential backoff.
- **Non-standard HTML headings:** Graceful fallback to `full_document` with logged section-extraction coverage.
- **LLM numeric hallucination or uncited claims:** Deterministic post-generation validator marks offending claims `unverified: true` and surfaces structured `ValidationFinding`s.
- **Lookahead bias:** Every `xbrl_facts` and `filing_chunks` query enforces `filed_date <= as_of`.
