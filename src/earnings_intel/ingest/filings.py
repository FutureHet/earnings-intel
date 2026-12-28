"""HTML-to-block parsing preserving paragraphs and tables for filing ingestion."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

from bs4 import BeautifulSoup
from selectolax.lexbor import LexborHTMLParser, LexborNode

_WHITESPACE_RE = re.compile(r"\s+")
_BLOCK_TAGS = frozenset({"h1", "h2", "h3", "h4", "p", "div", "table"})


@dataclass(frozen=True)
class HtmlBlock:
    """Single parsed block extracted from a filing HTML document."""

    text: str
    is_table: bool = False


def _clean_text(raw: str) -> str:
    return _WHITESPACE_RE.sub(" ", raw.replace("\xa0", " ")).strip()


def _lexbor_table_to_markdown(table_node: LexborNode) -> str:
    rows: list[str] = []
    for tr in table_node.css("tr"):
        cells = [_clean_text(c.text(separator=" ")) for c in tr.css("th, td")]
        cells = [c for c in cells if c]
        if cells:
            rows.append(" | ".join(cells))
    return "\n".join(rows)


def _parse_with_lexbor(html: str) -> list[HtmlBlock]:
    tree = LexborHTMLParser(html)
    tree.strip_tags(["script", "style", "noscript"])
    root = tree.body or tree.root
    if root is None:
        return []

    block_nodes = [
        node
        for node in root.traverse(include_text=False)
        if (node.tag or "").lower() in _BLOCK_TAGS
    ]
    # Single O(N) upward pass marking strict ancestors of block nodes and table descendants
    ancestors_with_block: set[int] = set()
    inside_table: set[int] = set()
    for node in block_nodes:
        cur = node.parent
        while cur is not None:
            ctag = (cur.tag or "").lower()
            if ctag in _BLOCK_TAGS:
                ancestors_with_block.add(cur.mem_id)
            if ctag == "table":
                inside_table.add(node.mem_id)
            cur = cur.parent

    blocks: list[HtmlBlock] = []
    for node in block_nodes:
        if node.mem_id in inside_table:
            continue
        tag = (node.tag or "").lower()
        if tag == "div" and node.mem_id in ancestors_with_block:
            continue
        if tag == "table":
            md = _lexbor_table_to_markdown(node)
            if len(md) >= 20:
                blocks.append(HtmlBlock(text=md, is_table=True))
        else:
            txt = _clean_text(node.text(separator=" "))
            if len(txt) >= 15:
                blocks.append(HtmlBlock(text=txt, is_table=False))
    return blocks


def _bs4_table_to_markdown(table_node: object) -> str:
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


def _parse_with_bs4(html: str) -> list[HtmlBlock]:
    soup = BeautifulSoup(html, "html.parser")
    for noisy in soup(["script", "style", "noscript"]):
        noisy.decompose()

    blocks: list[HtmlBlock] = []
    root = soup.body or soup
    for el in root.find_all(["h1", "h2", "h3", "h4", "p", "div", "table"], recursive=True):
        if el.name == "div" and el.find(["p", "table", "div", "h1", "h2", "h3", "h4"]):
            continue
        if el.find_parent("table") is not None:
            continue
        if el.name == "table":
            md = _bs4_table_to_markdown(el)
            if len(md) >= 20:
                blocks.append(HtmlBlock(text=md, is_table=True))
        else:
            txt = _clean_text(el.get_text(" "))
            if len(txt) >= 15:
                blocks.append(HtmlBlock(text=txt, is_table=False))
    return blocks


def parse_html_blocks(
    html: str,
    *,
    backend: Literal["lexbor", "bs4"] = "lexbor",
) -> list[HtmlBlock]:
    """Extract ordered prose blocks and table blocks from raw SEC filing HTML.

    Uses ``selectolax.lexbor`` by default for high-throughput C-level HTML5 parsing
    on multi-megabyte 10-K documents, with ``BeautifulSoup`` available as fallback.
    """
    if not html or not html.strip():
        return []
    if backend == "bs4":
        return _parse_with_bs4(html)
    try:
        return _parse_with_lexbor(html)
    except Exception:
        return _parse_with_bs4(html)
