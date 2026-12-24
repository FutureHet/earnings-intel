"""HTML-to-block parsing preserving paragraphs and tables for filing ingestion."""

from __future__ import annotations

import re
from dataclasses import dataclass

from bs4 import BeautifulSoup

_WHITESPACE_RE = re.compile(r"\s+")


@dataclass(frozen=True)
class HtmlBlock:
    """Single parsed block extracted from a filing HTML document."""

    text: str
    is_table: bool = False


def _clean_text(raw: str) -> str:
    return _WHITESPACE_RE.sub(" ", raw.replace("\xa0", " ")).strip()


def _table_to_markdown(table_node: object) -> str:
    rows: list[str] = []
    find_all = getattr(table_node, "find_all", None)
    if find_all is None:
        return ""
    for tr in find_all("tr"):
        cells = [_clean_text(c.get_text(" ")) for c in tr.find_all(["th", "td"])]
        cells = [c for c in cells if c]
        if cells:
            rows.append(" | ".join(cells))
    return "\n".join(rows)


def parse_html_blocks(html: str) -> list[HtmlBlock]:
    """Extract ordered prose blocks and table blocks from raw SEC filing HTML."""
    soup = BeautifulSoup(html, "html.parser")
    for noisy in soup(["script", "style", "noscript"]):
        noisy.decompose()

    blocks: list[HtmlBlock] = []
    root = soup.body or soup
    for el in root.find_all(["h1", "h2", "h3", "h4", "p", "div", "table"], recursive=True):
        # Skip nested divs that only wrap other block elements
        if el.name == "div" and el.find(["p", "table", "div", "h1", "h2", "h3", "h4"]):
            continue
        if el.find_parent("table") is not None:
            continue
        if el.name == "table":
            md = _table_to_markdown(el)
            if len(md) >= 20:
                blocks.append(HtmlBlock(text=md, is_table=True))
        else:
            txt = _clean_text(el.get_text(" "))
            if len(txt) >= 15:
                blocks.append(HtmlBlock(text=txt, is_table=False))
    return blocks
