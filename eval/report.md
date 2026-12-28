# Evaluation & Retrieval Ablation Report

- **Model Backend:** `stub (HashStubEmbedder + LexicalOverlapReranker)`
- **Verified Golden Items Evaluated:** `115` (numeric: `65`, retrieval: `35`, explanation: `15`)
- **Ground Truth Source:** Official SEC EDGAR XBRL `companyfacts` and 10-K/10-Q filings (`human_verified: true` items only).

| Mode | Verified Items | Numeric Acc | Recall@8 | MRR | Citation Prec | Citation Rec | Faithfulness | Validator Catch |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `dense-only` | 115 | 1.0000 | 1.0000 | 0.9200 | 0.3000 | 0.5333 | 1.0000 | 1.0000 |
| `lexical-only` | 115 | 1.0000 | 1.0000 | 0.9857 | 0.4000 | 0.6667 | 1.0000 | 1.0000 |
| `hybrid` | 115 | 1.0000 | 1.0000 | 0.9667 | 0.3000 | 0.5333 | 1.0000 | 1.0000 |
| `hybrid+rerank` | 115 | 1.0000 | 1.0000 | 1.0000 | 0.3667 | 0.6000 | 1.0000 | 1.0000 |
