# Security Policy

## Supported Versions

| Version | Supported          |
| ------- | ------------------ |
| 0.1.x   | :white_check_mark: |

## Security & Data Guardrails

`earnings-intel` processes public SEC EDGAR filings and connects to configurable LLM endpoints. Keep the following security invariants intact when contributing:

1. **Never commit credentials or `.env` files.** API keys (`ANTHROPIC_API_KEY`, `OPENAI_API_KEY`) and database credentials must be supplied exclusively through environment variables.
2. **SEC Fair-Access compliance.** Do not raise `SEC_MAX_RPS` above SEC's documented fair-access limits or spoof `SEC_USER_AGENT`.
3. **Deterministic financial provenance.** Never bypass `earnings_intel.analysis.validator` or allow unvalidated LLM numbers into API responses.
4. **SQL parameterization.** All SQLAlchemy queries must remain parameterized; never interpolate raw user strings into `text(...)` clauses.

## Reporting a Vulnerability

Please **do not** open a public GitHub issue for security vulnerabilities. Instead, use GitHub's **Report a vulnerability** private security advisory tab on [`FutureHet/earnings-intel`](https://github.com/FutureHet/earnings-intel/security/advisories/new) with reproduction steps and affected module paths. You can expect an initial response within 72 hours.
