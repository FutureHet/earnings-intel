# ADR 0003: Deriving Q4 and Discrete Quarterly Cash Flows

- **Status:** Accepted
- **Context:** SEC filers report Q1, Q2, and Q3 on Form 10-Q and full-year (`FY`) on Form 10-K, often omitting standalone Q4 income-statement facts. Cash-flow statements on 10-Q are reported year-to-date (YTD).
- **Decision:** When a standalone Q4 duration fact is absent, derive `Q4 = FY - 9M YTD` (requiring matching `source_tag` and units). For `ytd_cashflow` metrics, derive discrete quarterly cash flows as `Q2 = 6M - Q1`, `Q3 = 9M - 6M`, and `Q4 = FY - 9M`.
- **Consequences:** Enables uniform quarterly comparisons and TTM calculations across issuers, while marking derived values with `derived: true` and returning `CANNOT_DERIVE_Q4` / `MISSING_YTD_FOR_DERIVATION` when components are missing.
