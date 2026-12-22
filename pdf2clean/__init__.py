"""pdf2clean: convert PDFs into clean Markdown, JSON, or CSV tables, locally."""

from .extractor import (
    Block,
    Document,
    ExtractionError,
    Page,
    extract,
)
from .formatter import to_csv, to_json, to_markdown

__version__ = "0.1.0"

__all__ = [
    "Block",
    "Document",
    "ExtractionError",
    "Page",
    "extract",
    "to_csv",
    "to_json",
    "to_markdown",
    "__version__",
]
