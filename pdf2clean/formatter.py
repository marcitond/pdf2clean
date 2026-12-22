"""Render a :class:`pdf2clean.extractor.Document` as Markdown, JSON or CSV."""

from __future__ import annotations

import csv
import io
import json
from typing import Any, Dict, List, Optional

from .extractor import Block, Document


def _escape_cell(value: str) -> str:
    return value.replace("\\", "\\\\").replace("|", "\\|").replace("\n", " ").strip()


def _table_markdown(rows: List[List[str]]) -> str:
    if not rows:
        return ""
    header, *body = rows
    out = ["| " + " | ".join(_escape_cell(c) for c in header) + " |"]
    out.append("| " + " | ".join("---" for _ in header) + " |")
    out.extend("| " + " | ".join(_escape_cell(c) for c in row) + " |" for row in body)
    return "\n".join(out)


def to_markdown(doc: Document, *, page_breaks: bool = False, front_matter: bool = False) -> str:
    """Return clean Markdown.

    Headings become ``#`` levels, list items become ``-`` bullets and tables become
    GitHub-flavoured pipe tables. Set ``page_breaks`` to separate pages with a
    horizontal rule, or ``front_matter`` to prepend a YAML metadata block.
    """
    chunks: List[str] = []
    if front_matter and doc.metadata:
        lines = ["---"]
        for key, value in doc.metadata.items():
            lines.append(f"{key}: {json.dumps(value, ensure_ascii=False)}")
        lines.append("---")
        chunks.append("\n".join(lines))

    for index, page in enumerate(doc.pages):
        if page_breaks and index > 0:
            chunks.append("---")
        previous: Optional[Block] = None
        parts: List[str] = []
        for block in page.blocks:
            if block.kind == "heading":
                rendered = f"{'#' * max(1, block.level)} {block.text}"
            elif block.kind == "list_item":
                rendered = f"- {block.text}"
            elif block.kind == "table":
                rendered = _table_markdown(block.rows)
            else:
                rendered = block.text
            # Keep consecutive list items tight; separate everything else.
            if previous is not None and previous.kind == "list_item" and block.kind == "list_item":
                parts[-1] += "\n" + rendered
            else:
                parts.append(rendered)
            previous = block
        if parts:
            chunks.append("\n\n".join(parts))
    return "\n\n".join(chunks).strip() + "\n"


def to_dict(doc: Document) -> Dict[str, Any]:
    """Structured representation used by :func:`to_json`."""
    return {
        "source": doc.source,
        "metadata": doc.metadata,
        "pages": [
            {"page": page.number, "blocks": [b.to_dict() for b in page.blocks]}
            for page in doc.pages
        ],
        "tables": [
            {"page": page.number, "rows": t.rows} for page in doc.pages for t in page.tables
        ],
    }


def to_json(doc: Document, *, indent: Optional[int] = 2) -> str:
    """Return the document as structured JSON (metadata, pages, blocks, tables)."""
    return json.dumps(to_dict(doc), indent=indent, ensure_ascii=False) + "\n"


def to_csv(doc: Document, *, table: Optional[int] = None) -> str:
    """Return detected tables as CSV.

    By default every table is emitted, separated by a blank row. Pass ``table``
    (1-based) to select a single table. Returns an empty string if the document
    has no tables; raises ``IndexError`` for an out-of-range ``table``.
    """
    tables = doc.tables
    if table is not None:
        if not 1 <= table <= len(tables):
            raise IndexError(f"table {table} out of range (document has {len(tables)})")
        tables = [tables[table - 1]]

    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    for position, block in enumerate(tables):
        if position:
            writer.writerow([])
        writer.writerows(block.rows)
    return buffer.getvalue()
