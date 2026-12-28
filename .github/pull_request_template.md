## Summary
- What changed and why:

## Architectural & Guardrail Checklist
- [ ] **Deterministic numbers:** No financial figures are computed or invented by an LLM.
- [ ] **Point-in-time safe:** All new queries/metrics respect `filed_date <= as_of`.
- [ ] **Offline CI:** Unit tests use recorded or clearly labeled `_synthetic` fixtures (no live SEC calls in CI).
- [ ] **Non-advisory:** No buy/sell/hold or price-target language introduced.

## Verification
- [ ] `uv run ruff check src tests eval`
- [ ] `uv run ruff format --check src tests eval`
- [ ] `uv run mypy src`
- [ ] `uv run pytest -m "not live_sec and not integration"`
- [ ] `uv run python -m eval.run_eval --baseline eval/baseline.json --gate`
