"""Populate real public EOD price bars (Stooq) and cached SEC Form 4 filings into snapshot."""

from __future__ import annotations

import json
from pathlib import Path

from earnings_intel.sources.insiders import parse_form4_from_submissions
from earnings_intel.sources.market import YahooChartMarketAdapter


def main() -> None:
    root = Path(__file__).resolve().parent.parent
    snap_path = root / "eval/fixtures/sec_eval_snapshot.json"
    snap = json.loads(snap_path.read_text(encoding="utf-8"))
    market = YahooChartMarketAdapter(cache_dir=root / ".cache/market_yahoo", max_rps=3.0)

    insiders_map: dict[str, list[dict[str, object]]] = {}
    prices_map: dict[str, list[dict[str, object]]] = {}

    for ticker, comp in snap["companies"].items():
        cik = comp["cik"]
        sub_path = root / f".cache/sec/submissions/CIK{cik}.json"
        if sub_path.exists():
            subs = json.loads(sub_path.read_text(encoding="utf-8"))
            f4 = parse_form4_from_submissions(ticker, cik, subs, limit=10)
            insiders_map[ticker] = [x.to_dict() for x in f4]

        try:
            bars = market.fetch_daily_bars(ticker)
            prices_map[ticker] = [b.to_dict() for b in bars[-90:]]
        except Exception as exc:
            print(f"WARN: market bars skipped for {ticker}: {exc}")

    snap["insiders"] = insiders_map
    snap["prices"] = prices_map
    snap_path.write_text(json.dumps(snap, separators=(",", ":")), encoding="utf-8")
    print(
        json.dumps(
            {
                "insiders_counts": {k: len(v) for k, v in insiders_map.items()},
                "price_bar_counts": {k: len(v) for k, v in prices_map.items()},
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
