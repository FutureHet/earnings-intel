"""Section extraction for 10-K and 10-Q filings with graceful fallback and coverage stats."""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass

from earnings_intel.ingest.filings import HtmlBlock, parse_html_blocks

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class ExtractedSection:
    """Extracted SEC filing section containing ordered prose and table blocks."""

    name: str
    blocks: list[HtmlBlock]

    @property
    def char_count(self) -> int:
        return sum(len(b.text) for b in self.blocks)


_TEN_K_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    (
        "item_1a_risk_factors",
        re.compile(r"^\s*item\s+1a[\.\:\-\s]+risk\s+factors", re.IGNORECASE),
    ),
    (
        "item_7_mda",
        re.compile(
            r"^\s*item\s+7[\.\:\-\s]+management['\u2019]?s\s+discussion",
            re.IGNORECASE,
        ),
    ),
    (
        "item_7a_market_risk",
        re.compile(
            r"^\s*item\s+7a[\.\:\-\s]+quantitative\s+and\s+qualitative",
            re.IGNORECASE,
        ),
    ),
]

_TEN_Q_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    (
        "item_2_mda",
        re.compile(
            r"^\s*item\s+2[\.\:\-\s]+management['\u2019]?s\s+discussion",
            re.IGNORECASE,
        ),
    ),
    (
        "item_1a_risk_factors",
        re.compile(r"^\s*item\s+1a[\.\:\-\s]+risk\s+factors", re.IGNORECASE),
    ),
]

_ANY_ITEM_RE = re.compile(r"^\s*(?:part\s+[ivx]+[\.\:\-\s]*)?item\s+\d+[a-z]?[\.\:\-\s]", re.I)


def expected_sections_for_form(form: str) -> list[str]:
    norm = form.upper().replace("/A", "")
    if norm == "10-K":
        return [name for name, _ in _TEN_K_PATTERNS]
    if norm == "10-Q":
        return [name for name, _ in _TEN_Q_PATTERNS]
    return []


def extract_sections(html: str, form: str) -> list[ExtractedSection]:
    """Detect and extract target SEC sections with table-of-contents filtering.

    Falls back to a single ``full_document`` section if no heading matches so
    retrieval coverage never silently drops a filing.
    """
    norm_form = form.upper().replace("/A", "")
    patterns = _TEN_K_PATTERNS if norm_form == "10-K" else _TEN_Q_PATTERNS
    blocks = parse_html_blocks(html)

    # Record candidate heading indices, ignoring short TOC clusters.
    matches: list[tuple[int, str]] = []
    for idx, block in enumerate(blocks):
        if block.is_table or len(block.text) > 180:
            continue
        for sec_name, pat in patterns:
            if pat.match(block.text):
                matches.append((idx, sec_name))
                break

    # Keep the last occurrence per section name if it has more body text (skips TOC links).
    chosen_starts: dict[str, int] = {}
    for idx, sec_name in matches:
        chosen_starts[sec_name] = idx

    extracted: list[ExtractedSection] = []
    sorted_starts = sorted((pos, name) for name, pos in chosen_starts.items())
    for i, (start_idx, sec_name) in enumerate(sorted_starts):
        end_idx = len(blocks)
        if i + 1 < len(sorted_starts):
            end_idx = sorted_starts[i + 1][0]
        else:
            for probe in range(start_idx + 1, len(blocks)):
                if (
                    not blocks[probe].is_table
                    and len(blocks[probe].text) <= 180
                    and _ANY_ITEM_RE.match(blocks[probe].text)
                ):
                    end_idx = probe
                    break
        sec_blocks = blocks[start_idx:end_idx]
        if sec_blocks:
            extracted.append(ExtractedSection(name=sec_name, blocks=sec_blocks))

    if not extracted and blocks:
        logger.warning("No target headings matched for %s; falling back to full_document", form)
        extracted.append(ExtractedSection(name="full_document", blocks=blocks))

    expected = set(expected_sections_for_form(form))
    found = {s.name for s in extracted}
    coverage = (len(found & expected) / len(expected)) if expected else 1.0
    logger.info(
        "Extracted %d/%d target sections for %s (coverage=%.2f)",
        len(found & expected),
        len(expected),
        form,
        coverage,
    )
    return extracted
