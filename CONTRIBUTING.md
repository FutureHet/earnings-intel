# Contributing to `earnings-intel`

Thank you for your interest in contributing to `earnings-intel`! This guide covers local development setup, architectural invariants, and workflows for adding new data adapters, XBRL mappings, and golden evaluation items.

---

## 1. Non-Negotiable Architectural Guardrails

Every pull request must preserve the core system guarantees:

1. **Public SEC EDGAR data only (Phase 1):** Do not scrape non-SEC websites, earnings call transcripts, or proprietary market feeds. Always honor SEC fair-access rules (`SEC_USER_AGENT="Your Name your@email.com"`, `<= 5 req/s`, on-disk response caching).
2. **LLMs never compute or invent numbers:** Every financial figure in a report comes deterministically from `src/earnings_intel/xbrl/metrics.py`. `src/earnings_intel/analysis/validator.py` must reject or flag any number in LLM output not matching an allowed computed XBRL value within tolerance.
3. **Point-in-time (`as_of`) correctness:** Every `XbrlFact` and `FilingChunk` carries `filed_date`. Analysis or retrieval with `as_of=T` must strictly enforce `filed_date <= T` to prevent lookahead leakage across restatements or future filings.
4. **Never fabricate fixtures or benchmark scores:** Synthetic unit-test fixtures must be clearly labeled (`_synthetic: true`). Headline evaluation scores (`make eval`) only evaluate golden items where `human_verified: true`.
5. **Non-advisory output:** No buy/sell/hold or price-target language anywhere in prompts, code, or outputs.

---

## 2. Local Development Setup

### Fast Offline Setup (No Docker Required for Unit Tests & Eval Gate)

Prerequisite: [`uv`](https://docs.astral.sh/uv/) and Python 3.11+.

```bash
git clone https://github.com/FutureHet/earnings-intel.git
cd earnings-intel

uv sync --python 3.11 --extra dev
cp -n .env.example .env
```

Run the complete local verification suite (lint, format check, strict typing, unit tests, and evaluation regression gate):

```bash
make lint
uv run pytest --cov=earnings_intel --cov-report=term-missing -m "not live_sec and not integration"
make eval
```

Optional neural embedding & cross-encoder dependencies (`BAAI/bge-small-en-v1.5` + `BAAI/bge-reranker-base`):

```bash
uv sync --python 3.11 --extra dev --extra ml
# Set USE_STUB_MODELS=false in .env when running live Postgres ingestion/retrieval
```

### Full Stack Setup (Postgres 16 + `pgvector` via Docker Compose)

```bash
cp -n .env.example .env
# Edit SEC_USER_AGENT="Your Name your@email.com" in .env

docker compose up -d
make migrate
make seed
make serve
```

---

## 3. Common Contribution Workflows

### Adding or Updating XBRL Tag Fallbacks

1. Edit [`config/xbrl_mappings.yaml`](config/xbrl_mappings.yaml) and add the `us-gaap` concept name in priority order under the target metric.
2. Verify whether the concept is an `instant` (balance sheet), `flow` duration (income statement, where missing discrete Q4 is derived as `FY - 9M YTD`), or `ytd_cashflow` duration (cash flow statement, where discrete quarters are derived from successive YTD deltas).
3. Add a unit test in [`tests/test_xbrl.py`](tests/test_xbrl.py).

### Implementing a New `SourceAdapter`

1. Implement the `SourceAdapter` protocol in [`src/earnings_intel/sources/base.py`](src/earnings_intel/sources/base.py).
2. Inject an `HttpTransport`-style interface so all unit tests run 100% offline from recorded fixtures without hitting live endpoints in CI.

### Expanding the Golden Evaluation Set

1. Draft candidate items from cached or live SEC filings:
   ```bash
   uv run python eval/draft_golden.py --live-sec --user-agent "Your Name your@email.com"
   ```
2. Manually cross-check every candidate's `expected_value`, `source_accession`, `expected_chunk_ids`, and `required_evidence` against the official SEC EDGAR filing.
3. Move verified rows into [`eval/golden/sec_verified.jsonl`](eval/golden/sec_verified.jsonl) with `"human_verified": true`, then run `make eval` to verify no regression gate fails.

---

## 4. Commit & Pull Request Conventions

- Keep commits **small, atomic, and reversible** using Conventional Commit prefixes (`feat:`, `fix:`, `test:`, `docs:`, `refactor:`, `style:`, `ci:`).
- Ensure `ruff check`, `ruff format --check`, `mypy src` (strict mode), `pytest`, and `eval.run_eval --gate` all pass before opening a PR.
