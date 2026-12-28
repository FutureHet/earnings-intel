# ADR 0002: Hybrid Retrieval (Dense + Lexical + RRF + Rerank)

- **Status:** Accepted
- **Context:** SEC 10-K and 10-Q filings mix conceptual narrative ("macroeconomic headwinds", "cloud infrastructure capacity") with exact accounting terms, regulatory statutes (`IEEPA`, `FCPA`), ticker/product identifiers (`H200`, `Software Assurance`, `ARPP`), and markdown financial tables where dense embeddings alone suffer rank collisions.
- **Decision:** Combine dense cosine similarity (`pgvector` / `BAAI/bge-small-en-v1.5`, or `HashStubEmbedder` in fast offline CI) with lexical ranking (Postgres `TSVECTOR` / `ts_rank_cd` in DB mode; BM25 in in-memory evaluation mode) via Reciprocal Rank Fusion (`k=60`), followed by top-50 reranking (`BAAI/bge-reranker-base` in production; stopword-filtered content + bigram `LexicalOverlapReranker` in CI).
- **Measured Result (115 Verified SEC EDGAR Golden Items across 10 Companies, CI Deterministic Backend):**
  - `dense-only`: `Recall@8 = 1.0000`, `MRR = 0.9200`, `Citation Recall = 0.5333`
  - `lexical-only`: `Recall@8 = 1.0000`, `MRR = 0.9857`, `Citation Recall = 0.6667`
  - `hybrid` (Dense + Lexical RRF): `Recall@8 = 1.0000`, `MRR = 0.9667`, `Citation Recall = 0.5333`
  - `hybrid+rerank`: `Recall@8 = 1.0000`, **`MRR = 1.0000`** (`+8.0` pts over `dense-only`, `+3.3` pts over unreranked `hybrid`), `Claim Faithfulness = 1.0000`.
- **Consequences:** Every stage remains independently toggleable via `RetrievalConfig` (`use_dense`, `use_lexical`, `use_rerank`) so `eval/ablations.py` and `POST /v1/search` can benchmark any combination reproducibly.
