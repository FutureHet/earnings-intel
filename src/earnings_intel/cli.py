"""Command-line entry point for seeding and ingesting SEC EDGAR data."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import yaml

from earnings_intel.config import get_settings
from earnings_intel.db.session import create_session_factory
from earnings_intel.ingest.embed import build_embedder
from earnings_intel.ingest.pipeline import ingest_company
from earnings_intel.logging_utils import configure_logging
from earnings_intel.sources.edgar import EdgarAdapter


def _load_seed_config(path: Path) -> tuple[list[dict[str, str | int]], tuple[str, ...], int]:
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    tickers = raw.get("tickers", [])
    forms = tuple(str(f) for f in raw.get("forms", ["10-K", "10-Q"]))
    max_filings = int(raw.get("max_filings_per_company", 8))
    return tickers, forms, max_filings


def _run_ingest(config_path: Path) -> None:
    settings = get_settings()
    configure_logging(settings.log_level)
    tickers, forms, max_filings = _load_seed_config(config_path)

    adapter = EdgarAdapter(
        user_agent=settings.sec_user_agent,
        cache_dir=settings.sec_cache_dir,
        max_rps=settings.sec_max_rps,
        timeout_seconds=settings.sec_timeout_seconds,
        max_retries=settings.sec_max_retries,
    )
    embedder = build_embedder(
        model_name=settings.embedding_model,
        dim=settings.embedding_dim,
        use_stub=settings.use_stub_models,
    )
    session_factory = create_session_factory()
    reports = []
    with session_factory() as session:
        for entry in tickers:
            symbol = str(entry["symbol"])
            sector = str(entry.get("sector", "")) or None
            rep = ingest_company(
                session=session,
                adapter=adapter,
                embedder=embedder,
                ticker=symbol,
                forms=forms,
                max_filings=max_filings,
                sector=sector,
            )
            reports.append(rep.__dict__)
    print(json.dumps(reports, indent=2))


def main() -> None:
    parser = argparse.ArgumentParser(prog="earnings-intel")
    sub = parser.add_subparsers(dest="command", required=True)

    for cmd in ("seed", "ingest"):
        p = sub.add_parser(cmd)
        p.add_argument("--config", type=Path, default=Path("config/seed_tickers.yaml"))

    args = parser.parse_args()
    if args.command in {"seed", "ingest"}:
        _run_ingest(args.config)


if __name__ == "__main__":
    main()
