"""Extract text, headings, metadata and tables from PDFs.

Two backends are supported:

* ``pypdf`` (default, pure Python) -- uses font sizes and positions, so it can
  detect headings and table columns.
* ``pdftotext`` (poppler-utils) -- used as a fallback when ``pypdf`` fails or is
  requested explicitly; works from the plain-text layout.

Both feed the same layout analysis (``_build_blocks``), so the output model is
identical regardless of backend.
"""

from __future__ import annotations

import re
import shutil
import subprocess
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Literal, Optional, Union

BlockKind = Literal["heading", "paragraph", "list_item", "table"]

_BULLET_RE = re.compile(r"^\s*(?:[\u2022\u25aa\u25cf\u2023\u2043\u00b7*-]|\d{1,2}[.)])\s+(?=\S)")
_GAP_SPLIT_RE = re.compile(r"\s{2,}")
_HEADING_RATIO = 1.15
_MAX_HEADING_CHARS = 120


class ExtractionError(RuntimeError):
    """Raised when a PDF cannot be read by any available backend."""


@dataclass
class Block:
    """A piece of page content: heading, paragraph, list item or table."""

    kind: BlockKind
    text: str = ""
    level: int = 0  # heading level (1-6); 0 for everything else
    rows: List[List[str]] = field(default_factory=list)  # table rows, header first

    def to_dict(self) -> Dict[str, Any]:
        data: Dict[str, Any] = {"type": self.kind}
        if self.kind == "table":
            data["rows"] = self.rows
        else:
            data["text"] = self.text
        if self.kind == "heading":
            data["level"] = self.level
        return data


@dataclass
class Page:
    number: int
    blocks: List[Block] = field(default_factory=list)

    @property
    def tables(self) -> List[Block]:
        return [b for b in self.blocks if b.kind == "table"]


@dataclass
class Document:
    source: str
    metadata: Dict[str, Any] = field(default_factory=dict)
    pages: List[Page] = field(default_factory=list)

    @property
    def blocks(self) -> List[Block]:
        return [b for p in self.pages for b in p.blocks]

    @property
    def tables(self) -> List[Block]:
        return [b for b in self.blocks if b.kind == "table"]

    @property
    def headings(self) -> List[Block]:
        return [b for b in self.blocks if b.kind == "heading"]

    @property
    def text(self) -> str:
        """Plain text of the whole document (tables flattened with tabs)."""
        parts: List[str] = []
        for block in self.blocks:
            if block.kind == "table":
                parts.append("\n".join("\t".join(r) for r in block.rows))
            else:
                parts.append(block.text)
        return "\n\n".join(parts)


@dataclass
class _Frag:
    text: str
    x: float
    y: float
    size: float
    bold: bool


@dataclass
class _Line:
    cells: List[str]
    y: float
    size: float
    bold: bool = False

    @property
    def text(self) -> str:
        return "  ".join(self.cells)


# --------------------------------------------------------------------------- #
# Public API
# --------------------------------------------------------------------------- #
def extract(path: Union[str, Path], backend: str = "auto") -> Document:
    """Extract a :class:`Document` from the PDF at ``path``.

    ``backend`` is ``"auto"`` (pypdf, falling back to pdftotext), ``"pypdf"``
    or ``"pdftotext"``.
    """
    pdf = Path(path)
    if not pdf.is_file():
        raise ExtractionError(f"File not found: {pdf}")
    if backend not in {"auto", "pypdf", "pdftotext"}:
        raise ValueError(f"Unknown backend: {backend!r}")

    errors: List[str] = []
    if backend in {"auto", "pypdf"}:
        try:
            return _extract_pypdf(pdf)
        except Exception as exc:  # noqa: BLE001 - any parser failure triggers fallback
            errors.append(f"pypdf: {exc}")
            if backend == "pypdf":
                raise ExtractionError(errors[-1]) from exc
    if backend in {"auto", "pdftotext"}:
        try:
            return _extract_pdftotext(pdf)
        except Exception as exc:  # noqa: BLE001
            errors.append(f"pdftotext: {exc}")
    raise ExtractionError(f"Could not read {pdf.name} ({'; '.join(errors)})")


# --------------------------------------------------------------------------- #
# Backends
# --------------------------------------------------------------------------- #
def _extract_pypdf(pdf: Path) -> Document:
    from pypdf import PdfReader

    reader = PdfReader(str(pdf))
    if reader.is_encrypted and not reader.decrypt(""):
        raise ExtractionError("PDF is password protected")

    page_lines: List[List[_Line]] = []
    for page in reader.pages:
        frags: List[_Frag] = []

        def visitor(text: str, cm: Any, tm: Any, font: Any, size: Any, _f: List[_Frag] = frags) -> None:
            clean = " ".join(text.split())
            if not clean:
                return
            x = tm[4] * cm[0] + tm[5] * cm[2] + cm[4]
            y = tm[4] * cm[1] + tm[5] * cm[3] + cm[5]
            scale = (tm[3] ** 2 + tm[2] ** 2) ** 0.5 * (cm[3] ** 2 + cm[2] ** 2) ** 0.5
            eff = float(size or 0) * (scale or 1.0)
            name = str((font or {}).get("/BaseFont", "")) if hasattr(font, "get") else ""
            bold = "bold" in name.lower() or "black" in name.lower()
            _f.append(_Frag(clean, float(x), float(y), eff if eff > 0 else 10.0, bold))

        page.extract_text(visitor_text=visitor)
        page_lines.append(_group_lines(frags))

    meta = reader.metadata
    metadata: Dict[str, Any] = {"pages": len(reader.pages)}
    if meta:
        for key, attr in (
            ("title", "title"),
            ("author", "author"),
            ("subject", "subject"),
            ("creator", "creator"),
            ("producer", "producer"),
        ):
            value = getattr(meta, attr, None)
            if value:
                metadata[key] = str(value)
        created = getattr(meta, "creation_date", None)
        if created:
            metadata["created"] = created.isoformat()

    if not any(page_lines):
        raise ExtractionError("no extractable text (scanned PDF?)")
    return Document(str(pdf), metadata, _build_blocks(page_lines))


def _extract_pdftotext(pdf: Path) -> Document:
    exe = shutil.which("pdftotext")
    if not exe:
        raise ExtractionError("pdftotext (poppler-utils) is not installed")
    proc = subprocess.run(
        [exe, "-layout", "-enc", "UTF-8", str(pdf), "-"],
        capture_output=True,
        text=True,
        check=False,
        timeout=120,
    )
    if proc.returncode != 0:
        raise ExtractionError(proc.stderr.strip() or f"exit code {proc.returncode}")

    pages_raw = proc.stdout.split("\f")
    if pages_raw and not pages_raw[-1].strip():
        pages_raw.pop()
    page_lines: List[List[_Line]] = []
    for raw in pages_raw:
        lines: List[_Line] = []
        y = 0.0
        for row in raw.splitlines():
            y -= 12.0
            if not row.strip():
                y -= 12.0  # a blank line becomes a paragraph-sized gap
                continue
            cells = [c for c in _GAP_SPLIT_RE.split(row.strip()) if c]
            lines.append(_Line(cells, y, 10.0))
        page_lines.append(lines)
    if not any(page_lines):
        raise ExtractionError("no extractable text (scanned PDF?)")
    return Document(str(pdf), {"pages": len(page_lines)}, _build_blocks(page_lines))


# --------------------------------------------------------------------------- #
# Layout analysis
# --------------------------------------------------------------------------- #
def _group_lines(frags: List[_Frag]) -> List[_Line]:
    """Group text fragments into visual lines and split each into cells."""
    lines: List[_Line] = []
    current: List[_Frag] = []
    for frag in sorted(frags, key=lambda f: (-f.y, f.x)):
        if current and abs(frag.y - current[0].y) > max(1.0, 0.4 * frag.size):
            lines.append(_make_line(current))
            current = []
        current.append(frag)
    if current:
        lines.append(_make_line(current))
    return lines


def _make_line(frags: List[_Frag]) -> _Line:
    frags = sorted(frags, key=lambda f: f.x)
    size = max(f.size for f in frags)
    cells: List[str] = []
    prev_end: Optional[float] = None
    for frag in frags:
        # Approximate advance width: average glyph is ~0.5 em wide.
        width = len(frag.text) * frag.size * 0.5
        gap = None if prev_end is None else frag.x - prev_end
        if gap is None or gap > 1.2 * size:
            cells.append(frag.text)
        elif gap > 0.15 * size:
            cells[-1] += " " + frag.text
        else:
            cells[-1] += frag.text
        prev_end = frag.x + width
    # Whole lines that carry their own wide spacing split into cells too.
    split: List[str] = []
    for cell in cells:
        split.extend(c for c in _GAP_SPLIT_RE.split(cell.strip()) if c)
    return _Line(split, frags[0].y, size, all(f.bold for f in frags))


def _body_size(page_lines: List[List[_Line]]) -> float:
    counter: Counter[float] = Counter()
    for lines in page_lines:
        for line in lines:
            counter[round(line.size * 2) / 2] += len(line.text)
    return counter.most_common(1)[0][0] if counter else 10.0


def _build_blocks(page_lines: List[List[_Line]]) -> List[Page]:
    body = _body_size(page_lines)
    big = sorted(
        {round(l.size * 2) / 2 for ls in page_lines for l in ls if l.size >= body * _HEADING_RATIO},
        reverse=True,
    )
    levels = {size: min(i + 1, 6) for i, size in enumerate(big)}

    pages: List[Page] = []
    for number, lines in enumerate(page_lines, start=1):
        pages.append(Page(number, _page_blocks(lines, body, levels)))
    return pages


def _page_blocks(lines: List[_Line], body: float, levels: Dict[float, int]) -> List[Block]:
    blocks: List[Block] = []
    prev: Optional[_Line] = None  # previous line that was folded into blocks[-1]
    i = 0
    while i < len(lines):
        line = lines[i]

        # --- tables: a run of 2+ adjacent multi-cell lines -------------------
        if len(line.cells) >= 2:
            j = i + 1
            while (
                j < len(lines)
                and len(lines[j].cells) >= 2
                and lines[j - 1].y - lines[j].y <= 2.5 * max(lines[j].size, body)
            ):
                j += 1
            if j - i >= 2:
                width = max(len(l.cells) for l in lines[i:j])
                rows = [l.cells + [""] * (width - len(l.cells)) for l in lines[i:j]]
                blocks.append(Block("table", rows=rows))
                prev = None
                i = j
                continue
            # A lone multi-cell line (e.g. "Invoice: 42    Date: ...") reads as text.

        text = line.text if len(line.cells) > 1 else line.cells[0]
        size_key = round(line.size * 2) / 2

        if size_key in levels and len(text) <= _MAX_HEADING_CHARS and not _BULLET_RE.match(text):
            if prev and blocks and blocks[-1].kind == "heading" and blocks[-1].level == levels[size_key] \
                    and prev.y - line.y <= 1.8 * line.size:
                blocks[-1].text += " " + text
            else:
                blocks.append(Block("heading", text, levels[size_key]))
        elif _BULLET_RE.match(text):
            blocks.append(Block("list_item", _BULLET_RE.sub("", text, count=1)))
        elif (
            line.bold
            and len(line.cells) == 1
            and len(text) <= 80
            and not text.endswith((".", ",", ";"))
            and size_key >= body
        ):
            blocks.append(Block("heading", text, min(len(levels) + 1, 6)))
        elif (
            prev
            and blocks
            and blocks[-1].kind in {"paragraph", "list_item"}
            and abs(prev.size - line.size) < 0.6
            and prev.y - line.y <= 1.8 * line.size
            and not (blocks[-1].kind == "paragraph" and prev.bold != line.bold)
        ):
            last = blocks[-1]
            if last.text.endswith("-") and text[:1].islower():
                last.text = last.text[:-1] + text  # re-join hyphenated words
            else:
                last.text += " " + text
        else:
            blocks.append(Block("paragraph", text))
        prev = line
        i += 1
    return blocks
