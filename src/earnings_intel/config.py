"""Application configuration driven by environment variables."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Typed environment settings with safe local/CI defaults."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # SEC EDGAR fair-access configuration
    sec_user_agent: str = Field(default="earnings-intel-dev dev@example.com")
    sec_max_rps: float = Field(default=5.0, gt=0, le=10.0)
    sec_cache_dir: Path = Field(default=Path(".cache/sec"))
    sec_timeout_seconds: float = Field(default=30.0, gt=0)
    sec_max_retries: int = Field(default=4, ge=0, le=10)

    # Database & dual-mode fallback (auto | postgres | snapshot)
    database_url: str = Field(
        default="postgresql+psycopg://postgres:postgres@localhost:5432/earnings_intel"
    )
    data_backend: Literal["auto", "postgres", "snapshot"] = Field(default="auto")
    snapshot_path: Path = Field(default=Path("eval/fixtures/sec_eval_snapshot.json"))
    eval_baseline_path: Path = Field(default=Path("eval/baseline.json"))
    eval_report_path: Path = Field(default=Path("eval/report.md"))
    eval_golden_dir: Path = Field(default=Path("eval/golden"))
    frontend_dist_dir: Path = Field(default=Path("frontend/dist"))
    cors_origins: str = Field(default="*")
    allow_live_ingest: bool = Field(default=False)

    # Config paths
    xbrl_mappings_path: Path = Field(default=Path("config/xbrl_mappings.yaml"))
    seed_tickers_path: Path = Field(default=Path("config/seed_tickers.yaml"))

    # Embedding and reranking
    embedding_model: str = Field(default="BAAI/bge-small-en-v1.5")
    embedding_dim: int = Field(default=384, ge=1)
    reranker_model: str = Field(default="BAAI/bge-reranker-base")
    use_stub_models: bool = Field(default=True)

    # Retrieval stage toggles (used by ablations)
    retrieval_use_dense: bool = Field(default=True)
    retrieval_use_lexical: bool = Field(default=True)
    retrieval_use_rerank: bool = Field(default=True)
    retrieval_rrf_k: int = Field(default=60, ge=1)
    retrieval_candidates_per_stage: int = Field(default=50, ge=1)
    retrieval_rerank_top_k: int = Field(default=50, ge=1)
    retrieval_final_top_k: int = Field(default=8, ge=1)

    # LLM configuration
    llm_provider: Literal["fake", "anthropic", "openai", "ollama"] = Field(default="fake")
    llm_model: str = Field(default="claude-sonnet-4-20250514")
    anthropic_api_key: str = Field(default="")
    anthropic_base_url: str = Field(default="https://api.anthropic.com")
    openai_api_key: str = Field(default="")
    openai_base_url: str = Field(default="https://api.openai.com/v1")
    openai_model: str = Field(default="gpt-4o-mini")
    ollama_base_url: str = Field(default="http://localhost:11434")
    ollama_model: str = Field(default="llama3.1:8b")

    # Validator and notable-change detection
    validator_rel_tolerance: float = Field(default=0.005, ge=0.0, le=0.1)
    notable_growth_pct: float = Field(default=0.10, ge=0.0)
    notable_margin_bps: int = Field(default=150, ge=0)

    # Ops
    log_level: str = Field(default="INFO")
    environment: str = Field(default="development")


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached singleton Settings instance."""
    return Settings()
