# ADR 0001: Deterministic XBRL for All Financial Numbers

- **Status:** Accepted
- **Context:** LLMs frequently hallucinate, mis-scale, or misalign fiscal periods when extracting financial figures from unstructured prose or HTML tables.
- **Decision:** All numeric metrics are computed deterministically from SEC EDGAR `companyfacts` (`us-gaap`) using `config/xbrl_mappings.yaml` tag fallbacks. The LLM is never permitted to compute or invent numbers, and a post-generation validator flags any number not matching the computed XBRL set within tolerance.
- **Consequences:** Numeric accuracy is auditable and reproducible with full provenance (`source_tag`, `accession`, `filed_date`), at the cost of returning `null` with a `reason_code` when an issuer uses an unmapped custom extension tag.
