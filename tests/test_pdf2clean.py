"""Unit and integration tests. PDFs are generated in-memory, so everything runs offline."""

from __future__ import annotations

import csv
import io
import json
import shutil
from pathlib import Path
from typing import List, Optional, Sequence, Tuple

import pytest

from pdf2clean import ExtractionError, extract, to_csv, to_json, to_markdown
from pdf2clean.cli import main

# (x, y, font size, bold, text)
Item = Tuple[float, float, float, bool, str]


def make_pdf(pages: Sequence[Sequence[Item]], title: Optional[str] = None, author: Optional[str] = None) -> bytes:
    """Build a minimal, valid PDF (Helvetica / Helvetica-Bold) with no third-party dependencies."""
    objs: List[bytes] = []

    def add(body: str) -> int:
        objs.append(body.encode("latin-1"))
        return len(objs)

    catalog = add("")  # placeholders, patched below
    pages_obj = add("")
    regular = add("<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    bold = add("<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold >>")
    kids: List[int] = []
    for items in pages:
        ops = []
        for x, y, size, is_bold, text in items:
            safe = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
            ops.append(f"BT /{'F2' if is_bold else 'F1'} {size} Tf {x} {y} Td ({safe}) Tj ET")
        stream = "\n".join(ops)
        content = add(f"<< /Length {len(stream)} >>\nstream\n{stream}\nendstream")
        kids.append(
            add(
                f"<< /Type /Page /Parent {pages_obj} 0 R /MediaBox [0 0 612 792] /Contents {content} 0 R "
                f"/Resources << /Font << /F1 {regular} 0 R /F2 {bold} 0 R >> >> >>"
            )
        )
    objs[catalog - 1] = f"<< /Type /Catalog /Pages {pages_obj} 0 R >>".encode()
    objs[pages_obj - 1] = (
        f"<< /Type /Pages /Count {len(kids)} /Kids [{' '.join(f'{k} 0 R' for k in kids)}] >>".encode()
    )
    info = ""
    if title or author:
        info_id = add(f"<< /Title ({title or ''}) /Author ({author or ''}) >>")
        info = f" /Info {info_id} 0 R"

    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for number, body in enumerate(objs, start=1):
        offsets.append(len(out))
        out += f"{number} 0 obj\n".encode() + body + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode()
    for off in offsets:
        out += f"{off:010d} 00000 n \n".encode()
    out += f"trailer\n<< /Size {len(objs) + 1} /Root {catalog} 0 R{info} >>\nstartxref\n{xref}\n%%EOF\n".encode()
    return bytes(out)


def invoice_items() -> List[Item]:
    items: List[Item] = [
        (72, 740, 24, True, "Quarterly Report"),
        (72, 700, 16, True, "Summary"),
        (72, 676, 11, False, "Revenue grew steadily across all regions this quarter and"),
        (72, 662, 11, False, "margins improved because of lower shipping costs."),
        (72, 630, 11, False, "- Expanded into two new markets"),
        (72, 616, 11, False, "- Launched the mobile app"),
        (72, 580, 16, True, "Sales by Region"),
    ]
    rows = [("Region", "Units", "Revenue"), ("North", "120", "$4,800"), ("South", "95", "$3,610"), ("West", "210", "$9,450")]
    y = 556.0
    for row in rows:
        for x, cell in zip((72, 250, 400), row):
            items.append((x, y, 11, row is rows[0], cell))
        y -= 16
    return items


@pytest.fixture(scope="session")
def pdf_path(tmp_path_factory: pytest.TempPathFactory) -> Path:
    path = tmp_path_factory.mktemp("pdfs") / "report.pdf"
    path.write_bytes(make_pdf([invoice_items()], title="Quarterly Report", author="Jane Doe"))
    return path


@pytest.fixture(scope="session")
def doc(pdf_path: Path):
    return extract(pdf_path, backend="pypdf")


# --------------------------------------------------------------------------- extractor
def test_metadata(doc):
    assert doc.metadata["pages"] == 1
    assert doc.metadata["title"] == "Quarterly Report"
    assert doc.metadata["author"] == "Jane Doe"


def test_headings_levels_follow_font_size(doc):
    headings = [(h.level, h.text) for h in doc.headings]
    assert headings == [(1, "Quarterly Report"), (2, "Summary"), (2, "Sales by Region")]


def test_paragraph_lines_are_merged(doc):
    paragraphs = [b.text for b in doc.blocks if b.kind == "paragraph"]
    assert paragraphs == [
        "Revenue grew steadily across all regions this quarter and margins improved because of lower shipping costs."
    ]


def test_list_items_detected(doc):
    items = [b.text for b in doc.blocks if b.kind == "list_item"]
    assert items == ["Expanded into two new markets", "Launched the mobile app"]


def test_table_detected(doc):
    assert len(doc.tables) == 1
    assert doc.tables[0].rows == [
        ["Region", "Units", "Revenue"],
        ["North", "120", "$4,800"],
        ["South", "95", "$3,610"],
        ["West", "210", "$9,450"],
    ]


def test_plain_text_contains_content(doc):
    assert "Quarterly Report" in doc.text and "$9,450" in doc.text


def test_multi_page_and_hyphen_rejoin(tmp_path):
    page1: List[Item] = [(72, 740, 20, True, "Title"), (72, 700, 11, False, "A long infra-"), (72, 686, 11, False, "structure paragraph.")]
    page2: List[Item] = [(72, 740, 11, False, "Second page text.")]
    path = tmp_path / "two.pdf"
    path.write_bytes(make_pdf([page1, page2]))
    result = extract(path)
    assert [p.number for p in result.pages] == [1, 2]
    assert result.pages[0].blocks[1].text == "A long infrastructure paragraph."
    assert result.pages[1].blocks[0].text == "Second page text."


def test_single_multicell_line_is_text_not_table(tmp_path):
    items: List[Item] = [(72, 700, 11, False, "Invoice 42"), (300, 700, 11, False, "Date 2026-01-05")]
    path = tmp_path / "inv.pdf"
    path.write_bytes(make_pdf([items]))
    result = extract(path)
    assert result.tables == []
    assert "Invoice 42" in result.blocks[0].text and "Date 2026-01-05" in result.blocks[0].text


def test_missing_file_and_garbage_raise(tmp_path):
    with pytest.raises(ExtractionError):
        extract(tmp_path / "nope.pdf")
    bad = tmp_path / "bad.pdf"
    bad.write_text("this is not a pdf")
    with pytest.raises(ExtractionError):
        extract(bad, backend="pypdf")


def test_unknown_backend(pdf_path):
    with pytest.raises(ValueError):
        extract(pdf_path, backend="magic")


@pytest.mark.skipif(shutil.which("pdftotext") is None, reason="poppler-utils not installed")
def test_pdftotext_backend_finds_same_table(pdf_path):
    result = extract(pdf_path, backend="pdftotext")
    assert result.tables and result.tables[0].rows[0] == ["Region", "Units", "Revenue"]
    assert result.tables[0].rows[-1] == ["West", "210", "$9,450"]


# --------------------------------------------------------------------------- formatter
def test_markdown(doc):
    md = to_markdown(doc)
    assert md.startswith("# Quarterly Report\n")
    assert "## Summary" in md
    assert "- Expanded into two new markets\n- Launched the mobile app" in md
    assert "| Region | Units | Revenue |\n| --- | --- | --- |\n| North | 120 | $4,800 |" in md
    assert md.endswith("\n") and not md.endswith("\n\n")


def test_markdown_front_matter_and_page_breaks(tmp_path):
    path = tmp_path / "two.pdf"
    path.write_bytes(make_pdf([[(72, 700, 11, False, "One")], [(72, 700, 11, False, "Two")]], title="T"))
    md = to_markdown(extract(path), page_breaks=True, front_matter=True)
    assert md.startswith("---\npages: 2\ntitle: \"T\"\n---")
    assert "One\n\n---\n\nTwo" in md


def test_markdown_escapes_pipes(tmp_path):
    items: List[Item] = [(72, 700, 11, False, "a|b"), (300, 700, 11, False, "c"), (72, 684, 11, False, "d"), (300, 684, 11, False, "e")]
    path = tmp_path / "p.pdf"
    path.write_bytes(make_pdf([items]))
    assert "| a\\|b | c |" in to_markdown(extract(path))


def test_json_roundtrip(doc):
    data = json.loads(to_json(doc))
    assert data["metadata"]["title"] == "Quarterly Report"
    assert data["pages"][0]["blocks"][0] == {"type": "heading", "text": "Quarterly Report", "level": 1}
    assert data["tables"][0]["page"] == 1
    assert data["tables"][0]["rows"][1] == ["North", "120", "$4,800"]


def test_csv(doc):
    rows = list(csv.reader(io.StringIO(to_csv(doc))))
    assert rows[0] == ["Region", "Units", "Revenue"]
    assert rows[3] == ["West", "210", "$9,450"]  # "$4,800"-style commas are quoted correctly
    assert len(rows) == 4


def test_csv_multiple_tables_and_selection(tmp_path):
    items: List[Item] = []
    for base_y, tag in ((700, "a"), (500, "b")):
        for n in range(2):
            items.append((72, base_y - n * 16, 11, False, f"{tag}{n}"))
            items.append((250, base_y - n * 16, 11, False, f"{tag}{n}x"))
    path = tmp_path / "m.pdf"
    path.write_bytes(make_pdf([items]))
    result = extract(path)
    assert len(result.tables) == 2
    assert to_csv(result, table=2).splitlines() == ["b0,b0x", "b1,b1x"]
    assert to_csv(result).splitlines() == ["a0,a0x", "a1,a1x", "", "b0,b0x", "b1,b1x"]
    with pytest.raises(IndexError):
        to_csv(result, table=3)


def test_csv_empty_when_no_tables(tmp_path):
    path = tmp_path / "t.pdf"
    path.write_bytes(make_pdf([[(72, 700, 11, False, "Just text")]]))
    assert to_csv(extract(path)) == ""


# --------------------------------------------------------------------------- CLI
@pytest.mark.parametrize("fmt, marker", [("md", "# Quarterly Report"), ("json", '"tables"'), ("csv", "Region,Units,Revenue")])
def test_cli_stdout(pdf_path, capsys, fmt, marker):
    assert main([str(pdf_path), "--format", fmt]) == 0
    assert marker in capsys.readouterr().out


@pytest.mark.parametrize("fmt, suffix", [("md", ".md"), ("json", ".json"), ("csv", ".csv")])
def test_cli_output_file(pdf_path, tmp_path, fmt, suffix):
    out = tmp_path / "nested" / f"out{suffix}"
    assert main([str(pdf_path), "-f", fmt, "-o", str(out)]) == 0
    assert out.read_text(encoding="utf-8").strip()


def test_cli_batch_dir(tmp_path, capsys):
    src = tmp_path / "in"
    src.mkdir()
    for name in ("a.pdf", "b.PDF"):
        (src / name).write_bytes(make_pdf([invoice_items()]))
    (src / "notes.txt").write_text("ignored")
    out = tmp_path / "out"
    assert main(["--dir", str(src), "-f", "json", "-o", str(out)]) == 0
    assert sorted(p.name for p in out.iterdir()) == ["a.json", "b.json"]
    assert "Converted 2/2" in capsys.readouterr().out


def test_cli_batch_reports_failures(tmp_path, capsys):
    (tmp_path / "ok.pdf").write_bytes(make_pdf([invoice_items()]))
    (tmp_path / "broken.pdf").write_text("nope")
    assert main(["--dir", str(tmp_path), "--backend", "pypdf"]) == 1
    captured = capsys.readouterr()
    assert "broken.pdf" in captured.err and "Converted 1/2" in captured.out
    assert (tmp_path / "ok.md").exists()


def test_cli_errors(tmp_path, capsys):
    assert main([str(tmp_path / "missing.pdf")]) == 1
    assert "error" in capsys.readouterr().err
    assert main(["--dir", str(tmp_path / "nodir")]) == 1
    with pytest.raises(SystemExit) as exc:
        main([])
    assert exc.value.code == 2


def test_cli_bad_table_index(pdf_path, capsys):
    assert main([str(pdf_path), "-f", "csv", "--table", "9"]) == 1
    assert "out of range" in capsys.readouterr().err
