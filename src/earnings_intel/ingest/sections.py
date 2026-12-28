"""Section extraction for 10-K and 10-Q filings with graceful fallback and coverage stats."""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass

from earnings_intel.ingest.filings import HtmlBlock, parse_html_blocks

logger = logging.getLogger(__name__)

_NON_ALNUM_RE = re.compile(r"[^a-z0-9]+")
_PART_PREFIX_RE = re.compile(r"^part(?:i|ii|iii|iv)")


@dataclass(frozen=True)
class ExtractedSection:
    """Extracted SEC filing section containing ordered prose and table blocks."""

    name: str
    blocks: list[HtmlBlock]

    @property
    def char_count(self) -> int:
        return sum(len(b.text) for b in self.blocks)


# Compact alphanumeric prefixes handle iXBRL kerning spans ("RIS K"), em-dashes, and 1-row tables.
_TEN_K_SLUGS: list[tuple[str, tuple[str, ...]]] = [
    ("item_1a_risk_factors", ("item1ariskfactors",)),
    ("item_7_mda", ("item7managementsdiscussion", "item7managementdiscussion")),
    ("item_7a_market_risk", ("item7aquantitativeandqualitative",)),
]

_TEN_Q_SLUGS: list[tuple[str, tuple[str, ...]]] = [
    ("item_2_mda", ("item2managementsdiscussion", "item2managementdiscussion")),
    ("item_1a_risk_factors", ("item1ariskfactors",)),
]

_ANY_ITEM_RE = re.compile(
    r"^\s*(?:part\s+[ivx]+[\.\:\-\u2013\u2014\|\s,]*)?"
    r"item\s+\d{1,2}[a-c]?[\.\:\-\u2013\u2014\|\s]",
    re.IGNORECASE,
)


def expected_sections_for_form(form: str) -> list[str]:
    norm = form.upper().replace("/A", "")
    if norm == "10-K":
        return [name for name, _ in _TEN_K_SLUGS]
    if norm == "10-Q":
        return [name for name, _ in _TEN_Q_SLUGS]
    return []


def _heading_slug(block: HtmlBlock) -> str | None:
    """Return normalized alphanumeric heading slug if ``block`` looks like a heading."""
    if len(block.text) > 220 or "\n" in block.text:
        return None
    slug = _NON_ALNUM_RE.sub("", block.text.lower())
    slug = _PART_PREFIX_RE.sub("", slug)
    return slug or None


def _is_any_item_heading(block: HtmlBlock) -> bool:
    if len(block.text) > 220 or "\n" in block.text:
        return False
    return bool(_ANY_ITEM_RE.match(block.text))


def _estimate_section_span_chars(blocks: list[HtmlBlock], start_idx: int) -> int:
    total = 0
    for probe in range(start_idx + 1, len(blocks)):
        if _is_any_item_heading(blocks[probe]):
            break
        total += len(blocks[probe].text)
    return total


def extract_sections(html: str, form: str) -> list[ExtractedSection]:
    """Detect and extract target SEC sections with table-of-contents filtering.

    handles Workiva/Donnelley iXBRL kerning spans, em-dash separators, and 1-row
    layout heading tables. Falls back to ``full_document`` if no heading matches.
    """
    norm_form = form.upper().replace("/A", "")
    slug_specs = _TEN_K_SLUGS if norm_form == "10-K" else _TEN_Q_SLUGS
    blocks = parse_html_blocks(html)

    candidates_by_sec: dict[str, list[int]] = {}
    for idx, block in enumerate(blocks):
        slug = _heading_slug(block)
        if slug is None:
            continue
        for sec_name, prefixes in slug_specs:
            if slug.startswith(prefixes):
                candidates_by_sec.setdefault(sec_name, []).append(idx)
                break

    # Choose the occurrence with the largest body character span (skips TOC & 1-line stubs).
    chosen_starts: dict[str, int] = {}
    for sec_name, idxs in candidates_by_sec.items():
        chosen_starts[sec_name] = max(
            idxs,
            key=lambda pos: (_estimate_section_span_chars(blocks, pos), pos),
        )

    extracted: list[ExtractedSection] = []
    sorted_starts = sorted((pos, name) for name, pos in chosen_starts.items())
    for i, (start_idx, sec_name) in enumerate(sorted_starts):
        next_target = sorted_starts[i + 1][0] if i + 1 < len(sorted_starts) else len(blocks)
        end_idx = next_target
        for probe in range(start_idx + 1, next_target):
            if _is_any_item_heading(blocks[probe]):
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
