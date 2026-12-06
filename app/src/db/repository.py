"""Postgres 16 + pgvector repository with SQL-enforced group access controls."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

import psycopg
from pgvector.psycopg import register_vector
from psycopg import sql
from psycopg.rows import dict_row

from src.ingestion.chunker import TextChunk
from src.security.audit import sha256_text
from src.spaces import DEFAULT_SPACES


@dataclass(frozen=True)
class SpaceRecord:
    """Stored knowledge space definition and default Entra ID group allocation."""

    slug: str
    name: str
    scope: str
    description: str
    default_groups: list[str]
    starter_prompts: list[str]
    created_at: datetime


@dataclass(frozen=True)
class DocumentRecord:
    """Stored document metadata."""

    id: str
    filename: str
    extension: str
    page_count: int
    chunk_count: int
    content_sha256: str
    space: str
    allowed_groups: list[str]
    redaction_count: int
    created_at: datetime


@dataclass(frozen=True)
class RetrievedChunk:
    """Chunk retrieved via pgvector semantic search, pre-filtered by user groups."""

    chunk_id: int
    document_id: str
    filename: str
    space: str
    page_number: int | None
    chunk_index: int
    content: str
    allowed_groups: list[str]
    similarity: float


class DocumentRepository(Protocol):
    """Protocol implemented by PostgresRepository (and in-memory test fakes)."""

    def init_schema(self) -> None: ...

    def ping(self) -> bool: ...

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
    ) -> DocumentRecord: ...

    def list_documents(
        self,
        user_groups: tuple[str, ...],
        *,
        space: str | None = None,
        include_all: bool = False,
    ) -> list[DocumentRecord]: ...

    def delete_document(self, document_id: str) -> bool: ...

    def update_document_access(
        self,
        document_id: str,
        *,
        space: str,
        allowed_groups: list[str],
    ) -> DocumentRecord | None: ...

    def list_spaces(self) -> list[SpaceRecord]: ...

    def upsert_space(
        self,
        *,
        slug: str,
        name: str,
        scope: str,
        description: str,
        default_groups: list[str],
        starter_prompts: list[str],
    ) -> SpaceRecord: ...

    def delete_space(self, slug: str) -> bool: ...

    def count_documents_in_space(self, slug: str) -> int: ...

    def search_chunks(
        self,
        *,
        query_embedding: list[float],
        user_groups: tuple[str, ...],
        top_k: int,
        min_similarity: float,
        space: str | None = None,
    ) -> list[RetrievedChunk]: ...


class PostgresRepository:
    """Production Postgres 16 + pgvector repository."""

    def __init__(self, database_url: str, embed_dimensions: int) -> None:
        if not (1 <= embed_dimensions <= 4096):
            raise ValueError(f"Unsupported embedding dimension: {embed_dimensions}")
        self._database_url = database_url
        self._embed_dimensions = int(embed_dimensions)

    def _connect(self, *, register_vec: bool = True) -> psycopg.Connection:
        conn = psycopg.connect(self._database_url, row_factory=dict_row)
        if register_vec:
            register_vector(conn)
        return conn

    def init_schema(self) -> None:
        """Create pgvector extension, tables, and indexes if missing."""
        dim = self._embed_dimensions
        with self._connect(register_vec=False) as conn:
            with conn.cursor() as cur:
                cur.execute("CREATE EXTENSION IF NOT EXISTS vector;")
                cur.execute(
                    """
                    CREATE TABLE IF NOT EXISTS spaces (
                        slug TEXT PRIMARY KEY,
                        name TEXT NOT NULL,
                        scope TEXT NOT NULL CHECK (scope IN ('org_wide', 'department')),
                        description TEXT NOT NULL DEFAULT '',
                        default_groups TEXT[] NOT NULL DEFAULT '{}',
                        starter_prompts TEXT[] NOT NULL DEFAULT '{}',
                        created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                    );
                    """
                )
                for spec in DEFAULT_SPACES:
                    cur.execute(
                        """
                        INSERT INTO spaces (
                            slug, name, scope, description, default_groups, starter_prompts
                        )
                        VALUES (%s, %s, %s, %s, %s, %s)
                        ON CONFLICT (slug) DO NOTHING;
                        """,
                        (
                            spec.slug,
                            spec.name,
                            spec.scope,
                            spec.description,
                            list(spec.default_groups),
                            list(spec.starter_prompts),
                        ),
                    )
                cur.execute(
                    """
                    CREATE TABLE IF NOT EXISTS documents (
                        id UUID PRIMARY KEY,
                        filename TEXT NOT NULL,
                        extension TEXT NOT NULL,
                        page_count INTEGER NOT NULL,
                        chunk_count INTEGER NOT NULL,
                        content_sha256 TEXT NOT NULL,
                        uploaded_by_hash TEXT NOT NULL,
                        space TEXT NOT NULL DEFAULT 'general',
                        allowed_groups TEXT[] NOT NULL DEFAULT '{}',
                        redaction_count INTEGER NOT NULL DEFAULT 0,
                        created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                    );
                    """
                )
                cur.execute(
                    """
                    ALTER TABLE documents
                        ADD COLUMN IF NOT EXISTS space TEXT NOT NULL DEFAULT 'general';
                    """
                )
                cur.execute(
                    """
                    CREATE INDEX IF NOT EXISTS idx_documents_space
                        ON documents (space);
                    """
                )
                cur.execute(
                    """
                    CREATE INDEX IF NOT EXISTS idx_documents_allowed_groups
                        ON documents USING GIN (allowed_groups);
                    """
                )
                cur.execute(
                    sql.SQL(
                        """
                        CREATE TABLE IF NOT EXISTS document_chunks (
                            id BIGSERIAL PRIMARY KEY,
                            document_id UUID NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
                            chunk_index INTEGER NOT NULL,
                            page_number INTEGER,
                            content TEXT NOT NULL,
                            content_sha256 TEXT NOT NULL,
                            embedding vector({}) NOT NULL
                        );
                        """
                    ).format(sql.Literal(dim))
                )
                cur.execute(
                    """
                    CREATE INDEX IF NOT EXISTS idx_document_chunks_doc_id
                        ON document_chunks (document_id);
                    """
                )
                cur.execute(
                    """
                    CREATE INDEX IF NOT EXISTS idx_document_chunks_embedding_hnsw
                        ON document_chunks USING hnsw (embedding vector_cosine_ops);
                    """
                )
            conn.commit()

    def ping(self) -> bool:
        try:
            with self._connect(register_vec=False) as conn:
                with conn.cursor() as cur:
                    cur.execute("SELECT 1;")
                    return cur.fetchone() is not None
        except Exception:
            return False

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
        if len(chunks) != len(embeddings):
            raise ValueError("Chunks and embeddings count mismatch.")

        doc_id = uuid.uuid4()
        clean_groups = sorted({g.strip() for g in allowed_groups if g.strip()})

        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO documents (
                        id, filename, extension, page_count, chunk_count,
                        content_sha256, uploaded_by_hash, space, allowed_groups, redaction_count
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                    RETURNING id, filename, extension, page_count, chunk_count,
                              content_sha256, space, allowed_groups, redaction_count, created_at;
                    """,
                    (
                        doc_id,
                        filename,
                        extension,
                        page_count,
                        len(chunks),
                        content_sha256,
                        uploaded_by_hash,
                        space,
                        clean_groups,
                        redaction_count,
                    ),
                )
                row = cur.fetchone()
                if row is None:
                    raise RuntimeError("Failed to insert document record.")

                for chunk, vec in zip(chunks, embeddings, strict=True):
                    cur.execute(
                        """
                        INSERT INTO document_chunks (
                            document_id, chunk_index, page_number,
                            content, content_sha256, embedding
                        )
                        VALUES (%s, %s, %s, %s, %s, %s);
                        """,
                        (
                            doc_id,
                            chunk.chunk_index,
                            chunk.page_number,
                            chunk.content,
                            sha256_text(chunk.content) or "",
                            vec,
                        ),
                    )
            conn.commit()

        return DocumentRecord(
            id=str(row["id"]),
            filename=row["filename"],
            extension=row["extension"],
            page_count=row["page_count"],
            chunk_count=row["chunk_count"],
            content_sha256=row["content_sha256"],
            space=row["space"],
            allowed_groups=list(row["allowed_groups"]),
            redaction_count=row["redaction_count"],
            created_at=row["created_at"],
        )

    def list_documents(
        self,
        user_groups: tuple[str, ...],
        *,
        space: str | None = None,
        include_all: bool = False,
    ) -> list[DocumentRecord]:
        """List authorized documents (or full catalog for admin management)."""
        group_list = list(user_groups)
        with self._connect(register_vec=False) as conn:
            with conn.cursor() as cur:
                if include_all:
                    if space:
                        cur.execute(
                            """
                            SELECT id, filename, extension, page_count, chunk_count,
                                   content_sha256, space, allowed_groups,
                                   redaction_count, created_at
                            FROM documents
                            WHERE space = %s
                            ORDER BY created_at DESC;
                            """,
                            (space,),
                        )
                    else:
                        cur.execute(
                            """
                            SELECT id, filename, extension, page_count, chunk_count,
                                   content_sha256, space, allowed_groups,
                                   redaction_count, created_at
                            FROM documents
                            ORDER BY created_at DESC;
                            """
                        )
                elif space:
                    cur.execute(
                        """
                        SELECT id, filename, extension, page_count, chunk_count,
                               content_sha256, space, allowed_groups,
                               redaction_count, created_at
                        FROM documents
                        WHERE (cardinality(allowed_groups) = 0 OR allowed_groups && %s::text[])
                          AND space = %s
                        ORDER BY created_at DESC;
                        """,
                        (group_list, space),
                    )
                else:
                    cur.execute(
                        """
                        SELECT id, filename, extension, page_count, chunk_count,
                               content_sha256, space, allowed_groups,
                               redaction_count, created_at
                        FROM documents
                        WHERE cardinality(allowed_groups) = 0
                           OR allowed_groups && %s::text[]
                        ORDER BY created_at DESC;
                        """,
                        (group_list,),
                    )
                rows = cur.fetchall()

        return [
            DocumentRecord(
                id=str(r["id"]),
                filename=r["filename"],
                extension=r["extension"],
                page_count=r["page_count"],
                chunk_count=r["chunk_count"],
                content_sha256=r["content_sha256"],
                space=r["space"],
                allowed_groups=list(r["allowed_groups"]),
                redaction_count=r["redaction_count"],
                created_at=r["created_at"],
            )
            for r in rows
        ]

    def delete_document(self, document_id: str) -> bool:
        try:
            doc_uuid = uuid.UUID(document_id)
        except ValueError:
            return False
        with self._connect(register_vec=False) as conn:
            with conn.cursor() as cur:
                cur.execute("DELETE FROM documents WHERE id = %s;", (doc_uuid,))
                deleted = cur.rowcount > 0
            conn.commit()
        return deleted

    def update_document_access(
        self,
        document_id: str,
        *,
        space: str,
        allowed_groups: list[str],
    ) -> DocumentRecord | None:
        try:
            doc_uuid = uuid.UUID(document_id)
        except ValueError:
            return None

        clean_groups = sorted({g.strip() for g in allowed_groups if g.strip()})
        with self._connect(register_vec=False) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    UPDATE documents
                    SET space = %s, allowed_groups = %s
                    WHERE id = %s
                    RETURNING id, filename, extension, page_count, chunk_count,
                              content_sha256, space, allowed_groups, redaction_count, created_at;
                    """,
                    (space, clean_groups, doc_uuid),
                )
                row = cur.fetchone()
            conn.commit()

        if row is None:
            return None

        return DocumentRecord(
            id=str(row["id"]),
            filename=row["filename"],
            extension=row["extension"],
            page_count=row["page_count"],
            chunk_count=row["chunk_count"],
            content_sha256=row["content_sha256"],
            space=row["space"],
            allowed_groups=list(row["allowed_groups"]),
            redaction_count=row["redaction_count"],
            created_at=row["created_at"],
        )

    def list_spaces(self) -> list[SpaceRecord]:
        with self._connect(register_vec=False) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT slug, name, scope, description,
                           default_groups, starter_prompts, created_at
                    FROM spaces
                    ORDER BY CASE WHEN scope = 'org_wide' THEN 0 ELSE 1 END, created_at ASC;
                    """
                )
                rows = cur.fetchall()

        return [
            SpaceRecord(
                slug=r["slug"],
                name=r["name"],
                scope=r["scope"],
                description=r["description"],
                default_groups=list(r["default_groups"]),
                starter_prompts=list(r["starter_prompts"]),
                created_at=r["created_at"],
            )
            for r in rows
        ]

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
        clean_groups = sorted({g.strip() for g in default_groups if g.strip()})
        clean_prompts = [p.strip() for p in starter_prompts if p.strip()][:8]
        with self._connect(register_vec=False) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO spaces (
                        slug, name, scope, description, default_groups, starter_prompts
                    )
                    VALUES (%s, %s, %s, %s, %s, %s)
                    ON CONFLICT (slug) DO UPDATE SET
                        name = EXCLUDED.name,
                        scope = EXCLUDED.scope,
                        description = EXCLUDED.description,
                        default_groups = EXCLUDED.default_groups,
                        starter_prompts = EXCLUDED.starter_prompts
                    RETURNING slug, name, scope, description,
                              default_groups, starter_prompts, created_at;
                    """,
                    (slug, name, scope, description, clean_groups, clean_prompts),
                )
                row = cur.fetchone()
                if row is None:
                    raise RuntimeError("Failed to upsert space record.")
            conn.commit()

        return SpaceRecord(
            slug=row["slug"],
            name=row["name"],
            scope=row["scope"],
            description=row["description"],
            default_groups=list(row["default_groups"]),
            starter_prompts=list(row["starter_prompts"]),
            created_at=row["created_at"],
        )

    def delete_space(self, slug: str) -> bool:
        with self._connect(register_vec=False) as conn:
            with conn.cursor() as cur:
                cur.execute("DELETE FROM spaces WHERE slug = %s;", (slug,))
                deleted = cur.rowcount > 0
            conn.commit()
        return deleted

    def count_documents_in_space(self, slug: str) -> int:
        with self._connect(register_vec=False) as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT COUNT(*) AS cnt FROM documents WHERE space = %s;", (slug,))
                row = cur.fetchone()
                return int(row["cnt"]) if row else 0

    def search_chunks(
        self,
        *,
        query_embedding: list[float],
        user_groups: tuple[str, ...],
        top_k: int,
        min_similarity: float,
        space: str | None = None,
    ) -> list[RetrievedChunk]:
        """Run pgvector cosine search restricted strictly to authorized groups & optional space."""
        group_list = list(user_groups)
        with self._connect() as conn:
            with conn.cursor() as cur:
                if space:
                    cur.execute(
                        """
                        SELECT
                            c.id AS chunk_id,
                            c.document_id,
                            d.filename,
                            d.space,
                            c.page_number,
                            c.chunk_index,
                            c.content,
                            d.allowed_groups,
                            1 - (c.embedding <=> %s::vector) AS similarity
                        FROM document_chunks c
                        INNER JOIN documents d ON d.id = c.document_id
                        WHERE (cardinality(d.allowed_groups) = 0 OR d.allowed_groups && %s::text[])
                          AND d.space = %s
                          AND (1 - (c.embedding <=> %s::vector)) >= %s
                        ORDER BY c.embedding <=> %s::vector ASC
                        LIMIT %s;
                        """,
                        (
                            query_embedding,
                            group_list,
                            space,
                            query_embedding,
                            min_similarity,
                            query_embedding,
                            top_k,
                        ),
                    )
                else:
                    cur.execute(
                        """
                        SELECT
                            c.id AS chunk_id,
                            c.document_id,
                            d.filename,
                            d.space,
                            c.page_number,
                            c.chunk_index,
                            c.content,
                            d.allowed_groups,
                            1 - (c.embedding <=> %s::vector) AS similarity
                        FROM document_chunks c
                        INNER JOIN documents d ON d.id = c.document_id
                        WHERE (cardinality(d.allowed_groups) = 0 OR d.allowed_groups && %s::text[])
                          AND (1 - (c.embedding <=> %s::vector)) >= %s
                        ORDER BY c.embedding <=> %s::vector ASC
                        LIMIT %s;
                        """,
                        (
                            query_embedding,
                            group_list,
                            query_embedding,
                            min_similarity,
                            query_embedding,
                            top_k,
                        ),
                    )
                rows = cur.fetchall()

        return [
            RetrievedChunk(
                chunk_id=int(r["chunk_id"]),
                document_id=str(r["document_id"]),
                filename=r["filename"],
                space=r["space"],
                page_number=r["page_number"],
                chunk_index=int(r["chunk_index"]),
                content=r["content"],
                allowed_groups=list(r["allowed_groups"]),
                similarity=float(r["similarity"]),
            )
            for r in rows
        ]
