# Evaluation & Retrieval Ablation Report

> **Status:** Awaiting live SEC EDGAR ingestion and `human_verified: true` golden set.
> No placeholder or fabricated scores are committed here. Run `make seed` followed by
> `make eval` (with `USE_STUB_MODELS=false`) to populate measured results.

| Mode | Verified Items | Numeric Accuracy | Recall@8 | MRR | Validator Catch Rate |
| :--- | :---: | :---: | :---: | :---: | :---: |
| `dense-only` | 0 | pending | pending | pending | 1.0000 (synthetic probe) |
| `lexical-only` | 0 | pending | pending | pending | 1.0000 (synthetic probe) |
| `hybrid` | 0 | pending | pending | pending | 1.0000 (synthetic probe) |
| `hybrid+rerank` | 0 | pending | pending | pending | 1.0000 (synthetic probe) |
