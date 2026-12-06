"""Shared fixtures and deterministic in-memory doubles for unit & API tests."""

from __future__ import annotations

import hashlib
import math
import re
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient

from src.config import Settings
from src.db.repository import DocumentRecord, RetrievedChunk, SpaceRecord
from src.ingestion.chunker import TextChunk
from src.main import create_app
from src.spaces import DEFAULT_SPACES


@dataclass
class _StoredChunk:
    chunk_id: int
    document_id: str
    filename: str
    space: str
    page_number: int | None
    chunk_index: int
    content: str
    allowed_groups: list[str]
    embedding: list[float]


class InMemoryRepository:
    """In-memory fake mirroring PostgresRepository SQL group filtering & cosine search."""

    def __init__(self) -> None:
        self.docs: dict[str, DocumentRecord] = {}
        self.chunks: list[_StoredChunk] = []
        self._next_chunk_id = 1
        self.spaces: dict[str, SpaceRecord] = {
            s.slug: SpaceRecord(
                slug=s.slug,
                name=s.name,
                scope=s.scope,
                description=s.description,
                default_groups=list(s.default_groups),
                starter_prompts=list(s.starter_prompts),
                created_at=datetime.now(UTC),
            )
            for s in DEFAULT_SPACES
        }

    def init_schema(self) -> None:
        return None

    def ping(self) -> bool:
        return True

    def save_document(
        self,
        *,
        filename: str,
        extension: str,
        page_count: int,
        content_sha256: str,
        uploaded_by_hash: str,
        space: str,
        allowed_groups: list[str],
        redaction_count: int,
        chunks: list[TextChunk],
        embeddings: list[list[float]],
    ) -> DocumentRecord:
        doc_id = str(uuid.uuid4())
        clean_groups = sorted({g.strip() for g in allowed_groups if g.strip()})
        record = DocumentRecord(
            id=doc_id,
            filename=filename,
            extension=extension,
            page_count=page_count,
            chunk_count=len(chunks),
            content_sha256=content_sha256,
            space=space,
            allowed_groups=clean_groups,
            redaction_count=redaction_count,
            created_at=datetime.now(UTC),
        )
        self.docs[doc_id] = record
        for chunk, vec in zip(chunks, embeddings, strict=True):
            self.chunks.append(
                _StoredChunk(
                    chunk_id=self._next_chunk_id,
                    document_id=doc_id,
                    filename=filename,
                    space=space,
                    page_number=chunk.page_number,
                    chunk_index=chunk.chunk_index,
                    content=chunk.content,
                    allowed_groups=clean_groups,
                    embedding=vec,
                )
            )
            self._next_chunk_id += 1
        return record

    def _is_authorized(self, allowed_groups: list[str], user_groups: tuple[str, ...]) -> bool:
        if not allowed_groups:
            return True
        return bool(set(allowed_groups).intersection(user_groups))

    def list_documents(
        self,
        user_groups: tuple[str, ...],
        *,
        space: str | None = None,
        include_all: bool = False,
    ) -> list[DocumentRecord]:
        items = list(self.docs.values())
        if not include_all:
            items = [d for d in items if self._is_authorized(d.allowed_groups, user_groups)]
        if space:
            items = [d for d in items if d.space == space]
        return items

    def delete_document(self, document_id: str) -> bool:
        if document_id not in self.docs:
            return False
        del self.docs[document_id]
        self.chunks = [c for c in self.chunks if c.document_id != document_id]
        return True

    def update_document_access(
        self,
        document_id: str,
        *,
        space: str,
        allowed_groups: list[str],
    ) -> DocumentRecord | None:
        doc = self.docs.get(document_id)
        if doc is None:
            return None
        clean_groups = sorted({g.strip() for g in allowed_groups if g.strip()})
        updated = DocumentRecord(
            id=doc.id,
            filename=doc.filename,
            extension=doc.extension,
            page_count=doc.page_count,
            chunk_count=doc.chunk_count,
            content_sha256=doc.content_sha256,
            space=space,
            allowed_groups=clean_groups,
            redaction_count=doc.redaction_count,
            created_at=doc.created_at,
        )
        self.docs[document_id] = updated
        for chunk in self.chunks:
            if chunk.document_id == document_id:
                chunk.space = space
                chunk.allowed_groups = clean_groups
        return updated

    def list_spaces(self) -> list[SpaceRecord]:
        return sorted(
            self.spaces.values(),
            key=lambda s: (0 if s.scope == "org_wide" else 1, s.created_at),
        )

    def upsert_space(
        self,
        *,
        slug: str,
        name: str,
        scope: str,
        description: str,
        default_groups: list[str],
        starter_prompts: list[str],
    ) -> SpaceRecord:
        existing = self.spaces.get(slug)
        rec = SpaceRecord(
            slug=slug,
            name=name,
            scope=scope,
            description=description,
            default_groups=sorted({g.strip() for g in default_groups if g.strip()}),
            starter_prompts=[p.strip() for p in starter_prompts if p.strip()][:8],
            created_at=existing.created_at if existing else datetime.now(UTC),
        )
        self.spaces[slug] = rec
        return rec

    def delete_space(self, slug: str) -> bool:
        return self.spaces.pop(slug, None) is not None

    def count_documents_in_space(self, slug: str) -> int:
        return sum(1 for d in self.docs.values() if d.space == slug)

    @staticmethod
    def _cosine(a: list[float], b: list[float]) -> float:
        dot = sum(x * y for x, y in zip(a, b, strict=True))
        norm_a = math.sqrt(sum(x * x for x in a))
        norm_b = math.sqrt(sum(y * y for y in b))
        if norm_a == 0.0 or norm_b == 0.0:
            return 0.0
        return dot / (norm_a * norm_b)

    def search_chunks(
        self,
        *,
        query_embedding: list[float],
        user_groups: tuple[str, ...],
        top_k: int,
        min_similarity: float,
        space: str | None = None,
    ) -> list[RetrievedChunk]:
        scored: list[RetrievedChunk] = []
        for c in self.chunks:
            if not self._is_authorized(c.allowed_groups, user_groups):
                continue
            if space and c.space != space:
                continue
            sim = self._cosine(query_embedding, c.embedding)
            if sim >= min_similarity:
                scored.append(
                    RetrievedChunk(
                        chunk_id=c.chunk_id,
                        document_id=c.document_id,
                        filename=c.filename,
                        space=c.space,
                        page_number=c.page_number,
                        chunk_index=c.chunk_index,
                        content=c.content,
                        allowed_groups=c.allowed_groups,
                        similarity=sim,
                    )
                )
        scored.sort(key=lambda item: item.similarity, reverse=True)
        return scored[:top_k]


class FakeModelClient:
    """Deterministic hashed-token embedder and grounded response generator for tests."""

    def __init__(self, *, dim: int = 64, answer_override: str | None = None) -> None:
        self._dim = dim
        self.answer_override = answer_override
        self.last_user_prompt: str | None = None

    def _embed_one(self, text: str) -> list[float]:
        vec = [0.0] * self._dim
        tokens = re.findall(r"[a-z0-9]+", text.lower())
        for tok in tokens:
            digest = hashlib.sha256(tok.encode("utf-8")).digest()
            idx = int.from_bytes(digest[:2], "big") % self._dim
            vec[idx] += 1.0
        norm = math.sqrt(sum(v * v for v in vec)) or 1.0
        return [v / norm for v in vec]

    async def embed(self, texts: list[str]) -> list[list[float]]:
        return [self._embed_one(t) for t in texts]

    async def generate(self, system_prompt: str, user_prompt: str) -> str:
        self.last_user_prompt = user_prompt
        if self.answer_override is not None:
            return self.answer_override
        return "Grounded answer based on internal policy [1]. Context excerpt processed."

    async def health_check(self) -> bool:
        return True


@pytest.fixture
def test_settings() -> Settings:
    return Settings(
        auth_mode="local",
        uploaders_group="rag-uploaders",
        users_group="rag-users",
        local_default_user="tester@internal.local",
        local_default_groups="rag-users,rag-uploaders",
        embed_dimensions=64,
        min_similarity=0.05,
    )


@pytest.fixture
def in_memory_repo() -> InMemoryRepository:
    return InMemoryRepository()


@pytest.fixture
def fake_model_client() -> FakeModelClient:
    return FakeModelClient(dim=64)


@pytest.fixture
def client(
    test_settings: Settings,
    in_memory_repo: InMemoryRepository,
    fake_model_client: FakeModelClient,
) -> TestClient:
    app = create_app(
        settings=test_settings,
        repo=in_memory_repo,
        model_client=fake_model_client,
        init_db_on_startup=False,
    )
    return TestClient(app)
