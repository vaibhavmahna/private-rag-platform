"""Unit tests for hardened file parsing (PDF, DOCX, MD, TXT, limits, zip-bomb defense)."""

from __future__ import annotations

import io
import zipfile

import pytest
from docx import Document as DocxDocument
from pypdf import PdfWriter

from src.config import Settings
from src.ingestion.parser import DocumentValidationError, parse_document


def _make_pdf(pages: int) -> bytes:
    """Create a minimal valid PDF with the requested page count."""
    writer = PdfWriter()
    for _ in range(pages):
        writer.add_blank_page(width=200, height=200)
    buf = io.BytesIO()
    writer.write(buf)
    return buf.getvalue()


def _make_docx(paragraphs: list[str]) -> bytes:
    doc = DocxDocument()
    for para in paragraphs:
        doc.add_paragraph(para)
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def test_parses_markdown_and_text() -> None:
    settings = Settings()
    parsed = parse_document("policy.md", b"# Security\nMFA is required.", settings)
    assert parsed.filename == "policy.md"
    assert parsed.extension == ".md"
    assert "MFA is required." in parsed.full_text


def test_parses_valid_docx() -> None:
    settings = Settings()
    data = _make_docx(["Remote work is permitted up to 3 days per week."])
    parsed = parse_document("faq.docx", data, settings)
    assert parsed.extension == ".docx"
    assert "3 days per week" in parsed.full_text


def test_rejects_unsupported_extension() -> None:
    settings = Settings()
    with pytest.raises(DocumentValidationError, match="Unsupported file type"):
        parse_document("payload.exe", b"MZ...", settings)


def test_enforces_upload_size_limit() -> None:
    settings = Settings(max_upload_bytes=1024)
    with pytest.raises(DocumentValidationError, match="exceeds limit"):
        parse_document("large.txt", b"A" * 2048, settings)


def test_enforces_pdf_page_limit() -> None:
    settings = Settings(max_pdf_pages=2)
    pdf_bytes = _make_pdf(pages=4)
    with pytest.raises(DocumentValidationError, match="exceeding the limit"):
        parse_document("too_many_pages.pdf", pdf_bytes, settings)


def test_blocks_docx_zip_bomb_by_uncompressed_size() -> None:
    settings = Settings(max_docx_uncompressed_bytes=100_000, max_zip_compression_ratio=20.0)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        # Highly compressible zeros simulate a zip bomb
        zf.writestr("word/document.xml", b"0" * 500_000)

    with pytest.raises(DocumentValidationError, match="zip-bomb guard"):
        parse_document("bomb.docx", buf.getvalue(), settings)


def test_blocks_docx_zip_slip_traversal() -> None:
    settings = Settings()
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("../../etc/passwd", b"root:x:0:0:")

    with pytest.raises(DocumentValidationError, match="path traversal"):
        parse_document("traversal.docx", buf.getvalue(), settings)


def test_blocks_docx_too_many_entries() -> None:
    settings = Settings(max_docx_entries=10)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for i in range(15):
            zf.writestr(f"file_{i}.xml", b"<x/>")

    with pytest.raises(DocumentValidationError, match="maximum entry limit"):
        parse_document("many_entries.docx", buf.getvalue(), settings)
