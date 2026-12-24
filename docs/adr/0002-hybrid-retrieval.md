# ADR 0002: Hybrid Retrieval (Dense + Lexical + RRF + Rerank)

- **Status:** Accepted
- **Context:** Financial filings mix conceptual narrative ("macro headwinds", "cloud optimization") with exact accounting terms, product names, and table headers where dense embeddings alone underperform.
- **Decision:** Combine `pgvector` cosine similarity (`BAAI/bge-small-en-v1.5`) with Postgres full-text search (`TSVECTOR` / `ts_rank_cd`) via Reciprocal Rank Fusion (`k=60`), followed by `BAAI/bge-reranker-base` cross-encoder reranking over the top 50 candidates.
- **Consequences:** Every stage is toggleable via `RetrievalConfig` so `eval/ablations.py` can measure `dense-only`, `lexical-only`, `hybrid`, and `hybrid+rerank` on the same golden set.
