# ADR 0004: Point-in-Time Correctness via `filed_date`

- **Status:** Accepted
- **Context:** Restatements and subsequent filings can retroactively alter historical numbers or introduce future commentary if queries filter only by `fiscal_year` / `fiscal_period`.
- **Decision:** Every `xbrl_facts` row and `filing_chunks` row stores `filed_date`. When `as_of` is supplied, both XBRL restatement deduplication and retrieval queries enforce `filed_date <= as_of`.
- **Consequences:** Backtesting and historical point-in-time analysis never leak future restatements or subsequent-quarter disclosures.
