"""Draft candidate golden-set JSONL rows from ingested XBRL/filing data for human review."""

from __future__ import annotations

import argparse
import json
from pathlib import Path


def draft_numeric_item(
    item_id: str,
    ticker: str,
    fiscal_year: int,
    fiscal_period: str,
    metric: str,
    expected_value: float,
    accession: str,
) -> dict[str, object]:
    """Build a draft numeric golden item always initialized with ``human_verified: false``."""
    return {
        "id": item_id,
        "type": "numeric",
        "ticker": ticker.upper(),
        "fiscal_year": fiscal_year,
        "fiscal_period": fiscal_period.upper(),
        "metric": metric,
        "question": f"What was {ticker.upper()} {metric} in FY{fiscal_year} {fiscal_period}?",
        "expected_value": expected_value,
        "source_accession": accession,
        "human_verified": False,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Draft golden JSONL template file")
    parser.add_argument("--out", type=Path, default=Path("eval/golden/draft_candidates.jsonl"))
    args = parser.parse_args()
    args.out.parent.mkdir(parents=True, exist_ok=True)
    if not args.out.exists():
        args.out.write_text("", encoding="utf-8")
    print(
        json.dumps(
            {
                "status": "ready",
                "output": str(args.out),
                "note": (
                    "Populate from live XBRL ingest, verify each row, "
                    "then set human_verified=true."
                ),
            }
        )
    )


if __name__ == "__main__":
    main()
