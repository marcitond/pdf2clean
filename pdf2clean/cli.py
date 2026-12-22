"""Command line interface: ``pdf2clean input.pdf --format md|json|csv``."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import List, Optional, Sequence

from . import __version__
from .extractor import ExtractionError, extract
from .formatter import to_csv, to_json, to_markdown

_EXTENSIONS = {"md": ".md", "json": ".json", "csv": ".csv"}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="pdf2clean",
        description="Convert PDFs into clean Markdown, structured JSON, or CSV tables. Runs locally.",
    )
    parser.add_argument("input", nargs="?", type=Path, help="PDF file to convert")
    parser.add_argument("--dir", type=Path, metavar="DIR", help="convert every *.pdf in DIR (batch mode)")
    parser.add_argument("-f", "--format", choices=sorted(_EXTENSIONS), default="md", help="output format (default: md)")
    parser.add_argument(
        "-o", "--output", type=Path, metavar="PATH",
        help="output file (single mode) or output directory (batch mode); default: stdout / next to each PDF",
    )
    parser.add_argument("--backend", choices=["auto", "pypdf", "pdftotext"], default="auto", help="extraction backend (default: auto)")
    parser.add_argument("--table", type=int, metavar="N", help="csv only: export only table N (1-based)")
    parser.add_argument("--page-breaks", action="store_true", help="md only: separate pages with a horizontal rule")
    parser.add_argument("--front-matter", action="store_true", help="md only: prepend YAML metadata")
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    return parser


def _render(path: Path, args: argparse.Namespace) -> str:
    doc = extract(path, backend=args.backend)
    if args.format == "json":
        return to_json(doc)
    if args.format == "csv":
        return to_csv(doc, table=args.table)
    return to_markdown(doc, page_breaks=args.page_breaks, front_matter=args.front_matter)


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if bool(args.input) == bool(args.dir):
        parser.error("provide exactly one of INPUT or --dir")

    if args.dir:
        return _run_batch(args)

    try:
        text = _render(args.input, args)
    except (ExtractionError, IndexError) as exc:
        print(f"pdf2clean: error: {exc}", file=sys.stderr)
        return 1
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(text, encoding="utf-8")
    else:
        sys.stdout.write(text)
    return 0


def _run_batch(args: argparse.Namespace) -> int:
    folder: Path = args.dir
    if not folder.is_dir():
        print(f"pdf2clean: error: not a directory: {folder}", file=sys.stderr)
        return 1
    pdfs: List[Path] = sorted(p for p in folder.iterdir() if p.suffix.lower() == ".pdf")
    if not pdfs:
        print(f"pdf2clean: error: no PDF files in {folder}", file=sys.stderr)
        return 1

    out_dir = args.output or folder
    out_dir.mkdir(parents=True, exist_ok=True)
    failures = 0
    for pdf in pdfs:
        target = out_dir / (pdf.stem + _EXTENSIONS[args.format])
        try:
            target.write_text(_render(pdf, args), encoding="utf-8")
            print(f"{pdf.name} -> {target}")
        except (ExtractionError, IndexError) as exc:
            failures += 1
            print(f"pdf2clean: {pdf.name}: {exc}", file=sys.stderr)
    print(f"Converted {len(pdfs) - failures}/{len(pdfs)} file(s).")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
