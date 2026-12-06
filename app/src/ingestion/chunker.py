"""Sentence/paragraph-aware overlapping text chunker."""

from __future__ import annotations

from dataclasses import dataclass

from src.ingestion.parser import ParsedSection


@dataclass(frozen=True)
class TextChunk:
    """A single chunk ready for embedding and pgvector storage."""

    chunk_index: int
    content: str
    page_number: int | None


def _split_long_segment(text: str, chunk_size: int, overlap: int) -> list[str]:
    if len(text) <= chunk_size:
        return [text]

    chunks: list[str] = []
    start = 0
    step = max(chunk_size - overlap, 1)
    while start < len(text):
        end = min(start + chunk_size, len(text))
        if end < len(text):
            # Prefer splitting on newline or sentence/word boundary
            split_at = max(
                text.rfind("\n\n", start + chunk_size // 2, end),
                text.rfind(". ", start + chunk_size // 2, end),
                text.rfind(" ", start + chunk_size // 2, end),
            )
            if split_at > start:
                end = split_at + 1
        piece = text[start:end].strip()
        if piece:
            chunks.append(piece)
        if end >= len(text):
            break
        start = max(end - overlap, start + step if end == start else end - overlap)
        if start <= 0:
            start = end
    return chunks


def chunk_sections(
    sections: list[ParsedSection],
    *,
    chunk_size: int = 900,
    chunk_overlap: int = 150,
) -> list[TextChunk]:
    """Split parsed document sections into overlapping chunks preserving page numbers."""
    results: list[TextChunk] = []
    idx = 0

    for section in sections:
        paragraphs = [p.strip() for p in section.text.split("\n\n") if p.strip()]
        buffer = ""

        for para in paragraphs:
            if len(para) > chunk_size:
                if buffer:
                    results.append(
                        TextChunk(chunk_index=idx, content=buffer, page_number=section.page)
                    )
                    idx += 1
                    buffer = ""
                for sub in _split_long_segment(para, chunk_size, chunk_overlap):
                    results.append(
                        TextChunk(chunk_index=idx, content=sub, page_number=section.page)
                    )
                    idx += 1
                continue

            candidate = f"{buffer}\n\n{para}" if buffer else para
            if len(candidate) <= chunk_size:
                buffer = candidate
            else:
                if buffer:
                    results.append(
                        TextChunk(chunk_index=idx, content=buffer, page_number=section.page)
                    )
                    idx += 1
                tail = buffer[-chunk_overlap:].strip() if chunk_overlap > 0 and buffer else ""
                if tail and len(tail) + len(para) + 2 <= chunk_size:
                    buffer = f"{tail}\n\n{para}".strip()
                else:
                    buffer = para

        if buffer:
            results.append(TextChunk(chunk_index=idx, content=buffer, page_number=section.page))
            idx += 1

    return results
