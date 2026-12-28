"""Draft candidate golden-set JSONL rows and recorded SEC snapshot from real EDGAR filings."""

from __future__ import annotations

import argparse
import json
import os
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import yaml

from earnings_intel.ingest.chunking import ChunkRecord, chunk_section_blocks
from earnings_intel.ingest.pipeline import _build_accession_period_map, _infer_filing_period
from earnings_intel.ingest.sections import extract_sections
from earnings_intel.sources.edgar import EdgarAdapter
from earnings_intel.xbrl.facts import FactRecord, parse_company_facts
from earnings_intel.xbrl.metrics import compute_period_metrics, load_metric_mappings

_SENT_SPLIT_RE = re.compile(r"(?<=[.!?])\s+")
_WORD_RE = re.compile(r"[A-Za-z][A-Za-z0-9\-]{3,}")
_BOILERPLATE_TERMS = frozenset(
    {"forward-looking", "table of contents", "item 1a", "item 7", "part i", "part ii"}
)


def draft_numeric_item(
    item_id: str,
    ticker: str,
    fiscal_year: int,
    fiscal_period: str,
    metric: str,
    expected_value: float,
    accession: str,
    *,
    unit: str = "USD",
    source_tag: str | None = None,
    filed_date: str | None = None,
    human_verified: bool = False,
) -> dict[str, Any]:
    """Build a numeric golden item (defaults to ``human_verified: false``)."""
    row: dict[str, Any] = {
        "id": item_id,
        "type": "numeric",
        "ticker": ticker.upper(),
        "fiscal_year": fiscal_year,
        "fiscal_period": fiscal_period.upper(),
        "metric": metric,
        "unit": unit,
        "question": f"What was {ticker.upper()} {metric} in FY{fiscal_year} {fiscal_period}?",
        "expected_value": expected_value,
        "source_accession": accession,
        "human_verified": human_verified,
    }
    if source_tag:
        row["source_tag"] = source_tag
    if filed_date:
        row["filed_date"] = filed_date
    return row


def _serialize_fact(f: FactRecord) -> dict[str, Any]:
    return {
        "cik": f.cik,
        "tag": f.tag,
        "unit": f.unit,
        "value": f.value,
        "start": f.start.isoformat() if f.start else None,
        "end": f.end.isoformat(),
        "fy": f.fy,
        "fp": f.fp,
        "form": f.form,
        "filed": f.filed.isoformat(),
        "accession": f.accession,
        "frame": f.frame,
    }


def _serialize_chunk(c: ChunkRecord) -> dict[str, Any]:
    return {
        "chunk_id": c.chunk_id,
        "ticker": c.ticker,
        "cik": c.cik,
        "form": c.form,
        "fiscal_year": c.fiscal_year,
        "fiscal_period": c.fiscal_period,
        "section": c.section,
        "filed_date": c.filed_date.isoformat(),
        "accession": c.accession,
        "source_url": c.source_url,
        "is_table": c.is_table,
        "chunk_index": c.chunk_index,
        "token_count": c.token_count,
        "content": c.content,
    }


def _pick_informative_chunks(
    chunks: list[ChunkRecord], max_per_section: int = 5
) -> list[ChunkRecord]:
    by_sec: dict[str, list[ChunkRecord]] = {}
    for c in chunks:
        if c.token_count < 60:
            continue
        low = c.content.lower()
        if any(b in low[:80] for b in _BOILERPLATE_TERMS) and c.token_count < 120:
            continue
        by_sec.setdefault(c.section, []).append(c)

    selected: list[ChunkRecord] = []
    for _sec, sec_chunks in sorted(by_sec.items()):
        # Prefer substantive mid-section prose chunks plus one table chunk if present
        prose = [c for c in sec_chunks if not c.is_table]
        if len(prose) > 2 and prose[0].chunk_index == 0:
            prose = prose[1:]
        tables = [c for c in sec_chunks if c.is_table]
        step = max(1, len(prose) // max(1, max_per_section - 1))
        picked = prose[::step][: max_per_section - (1 if tables else 0)]
        if tables:
            picked.append(tables[0])
        selected.extend(picked)
    return selected


def _extract_topic_phrase(content: str) -> str:
    sentences = [s.strip() for s in _SENT_SPLIT_RE.split(content) if len(s.strip()) >= 50]
    target = sentences[0] if sentences else content[:180]
    words = _WORD_RE.findall(target)
    informative = [w for w in words if len(w) >= 5][:7]
    return " ".join(informative) if informative else target[:80]


def draft_from_live_sec(
    seed_config_path: Path,
    mappings_path: Path,
    snapshot_out: Path,
    candidates_out: Path,
    user_agent: str,
    cache_dir: Path = Path(".cache/sec"),
) -> dict[str, Any]:
    """Fetch real SEC XBRL facts + 10-K/10-Q sections and draft >=100 candidate golden items."""
    seed_cfg = yaml.safe_load(seed_config_path.read_text(encoding="utf-8"))
    mappings = load_metric_mappings(mappings_path)
    mapped_tags = {tag for m in mappings.values() for tag in m.tags}

    adapter = EdgarAdapter(user_agent=user_agent, cache_dir=cache_dir, max_rps=4.0)
    companies_snap: dict[str, Any] = {}
    chunks_snap: list[ChunkRecord] = []
    draft_items: list[dict[str, Any]] = []

    num_counter = 1
    ret_counter = 1
    exp_counter = 1

    target_metrics = (
        "revenue",
        "operating_income",
        "net_income",
        "diluted_eps",
        "operating_cash_flow",
        "free_cash_flow",
        "gross_margin",
        "net_margin",
        "cash",
        "revenue_yoy",
    )

    for entry in seed_cfg.get("tickers", []):
        ticker = str(entry["symbol"]).upper()
        cik = adapter.resolve_cik(ticker)
        facts_json = adapter.fetch_company_facts(cik)
        all_facts = parse_company_facts(facts_json)

        seen_keys: set[tuple[str, str, str | None, str, str]] = set()
        kept_facts: list[FactRecord] = []
        for f in all_facts:
            if f.tag not in mapped_tags or f.fy is None or f.fy < 2024:
                continue
            key = (
                f.tag,
                f.unit,
                f.start.isoformat() if f.start else None,
                f.end.isoformat(),
                f.accession,
            )
            if key not in seen_keys:
                seen_keys.add(key)
                kept_facts.append(f)
        companies_snap[ticker] = {
            "cik": cik,
            "facts": [_serialize_fact(f) for f in kept_facts],
        }

        acc_periods = _build_accession_period_map(all_facts)
        ten_k_filings = adapter.list_filings(ticker, forms=("10-K",), limit=1)
        ten_q_filings = adapter.list_filings(ticker, forms=("10-Q",), limit=1)
        target_filing = (
            ten_k_filings[0] if ten_k_filings else (ten_q_filings[0] if ten_q_filings else None)
        )
        if target_filing is None:
            continue

        fy, target_fp = _infer_filing_period(target_filing, acc_periods)
        pm = compute_period_metrics(ticker, cik, kept_facts, fy, target_fp, mappings)
        added_for_ticker = 0
        for m_name in target_metrics:
            mv = pm.metrics.get(m_name)
            if mv is None or mv.value is None or not mv.accession:
                continue
            draft_items.append(
                draft_numeric_item(
                    item_id=f"SEC-NUM-{num_counter:03d}",
                    ticker=ticker,
                    fiscal_year=fy,
                    fiscal_period=target_fp,
                    metric=m_name,
                    expected_value=mv.value,
                    accession=mv.accession,
                    unit=mv.unit,
                    source_tag=mv.source_tag,
                    filed_date=mv.filed_date.isoformat() if mv.filed_date else None,
                    human_verified=False,
                )
            )
            num_counter += 1
            added_for_ticker += 1
            if added_for_ticker >= 4:
                break

        if ten_q_filings:
            q_fy, q_fp = _infer_filing_period(ten_q_filings[0], acc_periods)
            q_pm = compute_period_metrics(ticker, cik, kept_facts, q_fy, q_fp, mappings)
            q_added = 0
            for m_name in ("revenue", "net_income", "diluted_eps", "operating_income"):
                mv = q_pm.metrics.get(m_name)
                if mv is None or mv.value is None or not mv.accession:
                    continue
                draft_items.append(
                    draft_numeric_item(
                        item_id=f"SEC-NUM-{num_counter:03d}",
                        ticker=ticker,
                        fiscal_year=q_fy,
                        fiscal_period=q_fp,
                        metric=m_name,
                        expected_value=mv.value,
                        accession=mv.accession,
                        unit=mv.unit,
                        source_tag=mv.source_tag,
                        filed_date=mv.filed_date.isoformat() if mv.filed_date else None,
                        human_verified=False,
                    )
                )
                num_counter += 1
                q_added += 1
                if q_added >= 2:
                    break

        # Extract real sections & chunks from latest 10-K and latest 10-Q
        selected_filings = ten_k_filings[:1] + ten_q_filings[:1]
        for fil in selected_filings:
            f_fy, f_fp = _infer_filing_period(fil, acc_periods)
            html = adapter.fetch_filing_html(fil)
            sections = extract_sections(html, fil.form)
            fil_chunks: list[ChunkRecord] = []
            for sec in sections:
                fil_chunks.extend(
                    chunk_section_blocks(
                        sec,
                        ticker=ticker,
                        cik=cik,
                        form=fil.form,
                        fiscal_year=f_fy,
                        fiscal_period=f_fp,
                        filed_date=fil.filing_date,
                        accession=fil.accession,
                        source_url=fil.source_url,
                    )
                )
            picked = _pick_informative_chunks(fil_chunks, max_per_section=4)
            chunks_snap.extend(picked)

            prose_picked = [c for c in picked if not c.is_table]
            for c in prose_picked[:3]:
                topic = _extract_topic_phrase(c.content)
                sec_label = (
                    "MD&A"
                    if "mda" in c.section
                    else ("Risk Factors" if "risk_factors" in c.section else "Market Risk")
                )
                draft_items.append(
                    {
                        "id": f"SEC-RET-{ret_counter:03d}",
                        "type": "retrieval",
                        "ticker": ticker,
                        "fiscal_year": c.fiscal_year,
                        "fiscal_period": c.fiscal_period,
                        "question": (
                            f"What does {ticker} disclose in FY{c.fiscal_year} {c.fiscal_period} "
                            f"{sec_label} regarding {topic}?"
                        ),
                        "expected_chunk_ids": [c.chunk_id],
                        "expected_section": c.section,
                        "source_accession": c.accession,
                        "human_verified": False,
                    }
                )
                ret_counter += 1

            if prose_picked:
                anchor = prose_picked[0]
                topic = _extract_topic_phrase(anchor.content)
                draft_items.append(
                    {
                        "id": f"SEC-EXP-{exp_counter:03d}",
                        "type": "explanation",
                        "ticker": ticker,
                        "fiscal_year": anchor.fiscal_year,
                        "fiscal_period": anchor.fiscal_period,
                        "question": (
                            f"Explain {ticker} FY{anchor.fiscal_year} {anchor.fiscal_period} "
                            f"performance and disclosures related to {topic}."
                        ),
                        "expected_chunk_ids": [anchor.chunk_id],
                        "required_evidence": topic.split()[:4],
                        "source_accession": anchor.accession,
                        "human_verified": False,
                    }
                )
                exp_counter += 1

    snapshot_out.parent.mkdir(parents=True, exist_ok=True)
    snapshot_payload = {
        "generated_at": datetime.now(tz=UTC).isoformat(),
        "source": "Official SEC EDGAR public API (data.sec.gov & www.sec.gov/Archives)",
        "companies": companies_snap,
        "chunks": [_serialize_chunk(c) for c in chunks_snap],
    }
    snapshot_out.write_text(
        json.dumps(snapshot_payload, separators=(",", ":")),
        encoding="utf-8",
    )

    candidates_out.parent.mkdir(parents=True, exist_ok=True)
    candidates_out.write_text(
        "\n".join(json.dumps(row) for row in draft_items) + "\n",
        encoding="utf-8",
    )
    return {
        "status": "drafted",
        "companies": len(companies_snap),
        "chunks_recorded": len(chunks_snap),
        "candidates_drafted": len(draft_items),
        "snapshot": str(snapshot_out),
        "output": str(candidates_out),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Draft golden JSONL candidates from SEC filings")
    parser.add_argument("--out", type=Path, default=Path("eval/golden/draft_candidates.jsonl"))
    parser.add_argument(
        "--snapshot-out",
        type=Path,
        default=Path("eval/fixtures/sec_eval_snapshot.json"),
    )
    parser.add_argument("--seed-config", type=Path, default=Path("config/seed_tickers.yaml"))
    parser.add_argument("--mappings", type=Path, default=Path("config/xbrl_mappings.yaml"))
    parser.add_argument("--live-sec", action="store_true")
    parser.add_argument("--user-agent", type=str, default="")
    parser.add_argument("--cache-dir", type=Path, default=Path(".cache/sec"))
    args = parser.parse_args()

    if args.live_sec:
        ua = (args.user_agent or os.environ.get("SEC_USER_AGENT", "")).strip()
        if not ua or "example.com" in ua:
            raise SystemExit(
                "Set a descriptive SEC_USER_AGENT='Your Name your@email.com' for --live-sec"
            )
        summary = draft_from_live_sec(
            seed_config_path=args.seed_config,
            mappings_path=args.mappings,
            snapshot_out=args.snapshot_out,
            candidates_out=args.out,
            user_agent=ua,
            cache_dir=args.cache_dir,
        )
        print(json.dumps(summary, indent=2))
        return

    args.out.parent.mkdir(parents=True, exist_ok=True)
    if not args.out.exists():
        args.out.write_text("", encoding="utf-8")
    print(
        json.dumps(
            {
                "status": "ready",
                "output": str(args.out),
                "note": (
                    "Run with --live-sec and SEC_USER_AGENT to populate from SEC EDGAR, "
                    "verify each row, then set human_verified=true."
                ),
            }
        )
    )


if __name__ == "__main__":
    main()
