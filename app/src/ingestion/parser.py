"""Hardened file parser for PDF, DOCX, Markdown, and plain text.

Protections:
- Strict extension allowlist (.pdf, .docx, .md, .txt)
- Upload byte size cap
- PDF page count cap
- DOCX zip-bomb protection (entry count, declared & streamed uncompressed size,
  compression ratio cap, and archive path traversal check)
- Maximum extracted character cap
"""

from __future__ import annotations

import io
import os
import zipfile
from dataclasses import dataclass
from pathlib import Path

from docx import Document as DocxDocument
from pypdf import PdfReader

from src.config import Settings

ALLOWED_EXTENSIONS = frozenset({".pdf", ".docx", ".md", ".txt"})


class DocumentValidationError(ValueError):
    """Raised when an uploaded file fails security or format validation."""


@dataclass(frozen=True)
class ParsedSection:
    """Extracted text segment with optional 1-based page number."""

    text: str
    page: int | None = None


@dataclass(frozen=True)
class ParsedDocument:
    """Normalized parsed document ready for redaction, screening, and chunking."""

    filename: str
    extension: str
    page_count: int
    sections: list[ParsedSection]

    @property
    def full_text(self) -> str:
        return "\n\n".join(s.text for s in self.sections if s.text)


def sanitize_filename(filename: str) -> str:
    """Strip directory paths and control chars from an uploaded filename."""
    base = Path(filename or "document.txt").name
    cleaned = "".join(ch for ch in base if ch.isprintable() and ch not in {"/", "\\", "\x00"})
    return cleaned[:200] or "document.txt"


def _validate_docx_archive(data: bytes, settings: Settings) -> None:
    """Inspect a DOCX zip archive for zip bombs and traversal attacks before parsing."""
    if not zipfile.is_zipfile(io.BytesIO(data)):
        raise DocumentValidationError("Invalid DOCX file: not a valid ZIP archive.")

    compressed_total = max(len(data), 1)
    streamed_total = 0
    chunk_read_size = 64 * 1024

    try:
        with zipfile.ZipFile(io.BytesIO(data), "r") as zf:
            infos = zf.infolist()
            if len(infos) > settings.max_docx_entries:
                raise DocumentValidationError(
                    f"DOCX archive exceeds maximum entry limit ({settings.max_docx_entries})."
                )

            declared_total = 0
            for info in infos:
                # Reject zip-slip / path traversal names
                norm = os.path.normpath(info.filename)
                if info.filename.startswith(("/", "\\")) or norm.startswith(".."):
                    raise DocumentValidationError(
                        "DOCX archive contains unsafe path traversal entry."
                    )

                declared_total += info.file_size
                if declared_total > settings.max_docx_uncompressed_bytes:
                    raise DocumentValidationError(
                        "DOCX archive exceeds maximum uncompressed size limit (zip-bomb guard)."
                    )

                # Stream-read actual decompressed bytes in case zip headers are forged
                with zf.open(info, "r") as member:
                    while True:
                        buf = member.read(chunk_read_size)
                        if not buf:
                            break
                        streamed_total += len(buf)
                        if streamed_total > settings.max_docx_uncompressed_bytes:
                            raise DocumentValidationError(
                                "DOCX uncompressed payload exceeded safety cap (zip-bomb guard)."
                            )

            ratio = streamed_total / compressed_total
            if streamed_total > 1024 * 1024 and ratio > settings.max_zip_compression_ratio:
                raise DocumentValidationError(
                    f"DOCX compression ratio ({ratio:.1f}x) exceeds safety limit "
                    f"({settings.max_zip_compression_ratio:.1f}x)."
                )
    except zipfile.BadZipFile as exc:
        raise DocumentValidationError("Corrupted or malformed DOCX archive.") from exc


def _parse_pdf(data: bytes, settings: Settings) -> tuple[list[ParsedSection], int]:
    try:
        reader = PdfReader(io.BytesIO(data), strict=False)
    except Exception as exc:
        raise DocumentValidationError(f"Unable to read PDF file: {exc}") from exc

    if reader.is_encrypted:
        raise DocumentValidationError("Encrypted PDFs are not supported.")

    num_pages = len(reader.pages)
    if num_pages == 0:
        raise DocumentValidationError("PDF contains no readable pages.")
    if num_pages > settings.max_pdf_pages:
        raise DocumentValidationError(
            f"PDF has {num_pages} pages, exceeding the limit of {settings.max_pdf_pages}."
        )

    sections: list[ParsedSection] = []
    total_chars = 0
    for idx, page in enumerate(reader.pages, start=1):
        text = (page.extract_text() or "").strip()
        if not text:
            continue
        total_chars += len(text)
        if total_chars > settings.max_extracted_chars:
            raise DocumentValidationError(
                f"Extracted text exceeds maximum limit ({settings.max_extracted_chars} chars)."
            )
        sections.append(ParsedSection(text=text, page=idx))

    if not sections:
        raise DocumentValidationError("No extractable text found in PDF.")

    return sections, num_pages


def _parse_docx(data: bytes, settings: Settings) -> tuple[list[ParsedSection], int]:
    _validate_docx_archive(data, settings)
    try:
        doc = DocxDocument(io.BytesIO(data))
    except Exception as exc:
        raise DocumentValidationError(f"Unable to read DOCX file: {exc}") from exc

    blocks: list[str] = []
    for para in doc.paragraphs:
        text = para.text.strip()
        if text:
            blocks.append(text)

    for table in doc.tables:
        for row in table.rows:
            cells = [cell.text.strip() for cell in row.cells if cell.text.strip()]
            if cells:
                blocks.append(" | ".join(cells))

    joined = "\n\n".join(blocks).strip()
    if not joined:
        raise DocumentValidationError("No extractable text found in DOCX.")
    if len(joined) > settings.max_extracted_chars:
        raise DocumentValidationError(
            f"Extracted text exceeds maximum limit ({settings.max_extracted_chars} chars)."
        )

    return [ParsedSection(text=joined, page=1)], 1


def _parse_text(data: bytes, settings: Settings) -> tuple[list[ParsedSection], int]:
    if b"\x00" in data:
        raise DocumentValidationError("Binary null bytes detected in text/markdown upload.")
    try:
        text = data.decode("utf-8").strip()
    except UnicodeDecodeError as exc:
        raise DocumentValidationError("Text/Markdown files must be valid UTF-8.") from exc

    if not text:
        raise DocumentValidationError("Uploaded file is empty.")
    if len(text) > settings.max_extracted_chars:
        raise DocumentValidationError(
            f"Extracted text exceeds maximum limit ({settings.max_extracted_chars} chars)."
        )

    return [ParsedSection(text=text, page=1)], 1


def parse_document(filename: str, data: bytes, settings: Settings) -> ParsedDocument:
    """Validate and extract text from an uploaded PDF, DOCX, Markdown, or text file."""
    safe_name = sanitize_filename(filename)
    ext = Path(safe_name).suffix.lower()

    if ext not in ALLOWED_EXTENSIONS:
        raise DocumentValidationError(
            f"Unsupported file type '{ext or 'unknown'}'. "
            f"Allowed types: {', '.join(sorted(ALLOWED_EXTENSIONS))}."
        )

    if not data:
        raise DocumentValidationError("Uploaded file is empty.")

    if len(data) > settings.max_upload_bytes:
        raise DocumentValidationError(
            f"File size ({len(data)} bytes) exceeds limit ({settings.max_upload_bytes} bytes)."
        )

    if ext == ".pdf":
        sections, page_count = _parse_pdf(data, settings)
    elif ext == ".docx":
        sections, page_count = _parse_docx(data, settings)
    else:
        sections, page_count = _parse_text(data, settings)

    return ParsedDocument(
        filename=safe_name,
        extension=ext,
        page_count=page_count,
        sections=sections,
    )
