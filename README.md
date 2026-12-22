# pdf2clean

[![CI](https://github.com/marcitond/pdf2clean/actions/workflows/ci.yml/badge.svg)](https://github.com/marcitond/pdf2clean/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue.svg)](https://www.python.org/)

**Turn PDFs (reports, resumes, invoices, tables) into clean Markdown, structured JSON, or CSV — fast, offline, no API keys.**

## Features

- **Three outputs:** Markdown, structured JSON, and CSV tables from the same extraction.
- **Headings detected from font size**, so `#` / `##` / `###` follow the document's real hierarchy.
- **Table detection** from column alignment, exported as GitHub pipe tables or CSV.
- **Lists, paragraphs and metadata** (title, author, page count, dates); wrapped lines are merged and hyphenated words re-joined.
- **Batch mode:** convert a whole folder with `--dir`.
- **Runs locally with one dependency** (`pypdf`); automatically falls back to `pdftotext` (poppler-utils) if `pypdf` can't read a file.
- **Typed** (`py.typed`), tested on Python 3.10–3.12, MIT licensed.

## Install

```bash
git clone https://github.com/marcitond/pdf2clean.git
cd pdf2clean
pip install .
```

## CLI usage

```bash
pdf2clean report.pdf                          # Markdown to stdout
pdf2clean report.pdf --format md   -o report.md
pdf2clean report.pdf --format json -o report.json
pdf2clean report.pdf --format csv  -o tables.csv   # all detected tables
pdf2clean report.pdf --format csv  --table 2       # just the 2nd table
pdf2clean --dir ./pdfs --format md -o ./markdown   # batch: every *.pdf in a folder
```

| Option | Description |
| --- | --- |
| `-f, --format {md,json,csv}` | Output format (default `md`) |
| `-o, --output PATH` | Output file, or output directory with `--dir` |
| `--dir DIR` | Convert every PDF in `DIR` |
| `--backend {auto,pypdf,pdftotext}` | Extraction backend (default `auto`) |
| `--table N` | CSV only: export table `N` |
| `--page-breaks`, `--front-matter` | Markdown only: page separators / YAML metadata |

Exit code is `0` on success, `1` if any file failed, `2` on invalid usage.

Example Markdown output:

```markdown
# Quarterly Report

## Sales by Region

| Region | Units | Revenue |
| --- | --- | --- |
| North | 120 | $4,800 |
| South | 95 | $3,610 |
```

## Python usage

```python
from pdf2clean import extract, to_markdown, to_json, to_csv

doc = extract("report.pdf")

print(doc.metadata)          # {'pages': 3, 'title': 'Quarterly Report', ...}
print([h.text for h in doc.headings])
print(doc.tables[0].rows)    # [['Region', 'Units', 'Revenue'], ['North', '120', '$4,800'], ...]

markdown = to_markdown(doc)
json_text = to_json(doc)
csv_text = to_csv(doc, table=1)
```

## Architecture

```
pdf2clean/
├── extractor.py   # PDF -> Document model (pypdf, pdftotext fallback, layout analysis)
├── formatter.py   # Document -> Markdown / JSON / CSV
├── cli.py         # argparse CLI, single-file and batch modes
└── __init__.py    # public API
```

1. **Extract:** `pypdf` yields text fragments with position, font size and weight. Fragments are grouped into lines, and wide gaps split lines into cells.
2. **Analyse:** the most common font size is the body size; larger sizes become heading levels. Runs of two or more multi-cell lines become tables; the rest become paragraphs and list items.
3. **Format:** the resulting `Document` (pages → blocks) is a plain dataclass model, rendered by `to_markdown`, `to_json` or `to_csv`.

Limitations: scanned (image-only) PDFs have no text layer and are not OCR'd, and tables without clear column alignment may be read as text.

## Running tests

```bash
pip install -e ".[dev]"
pytest
```

The tests generate their own PDFs in memory, so they run fully offline.

## License

[MIT](LICENSE) © 2026 Marc Itond
