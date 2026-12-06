-- Reference schema for Private RAG Platform (Postgres 16 + pgvector).
-- Note: The application initializes this dynamically with RAG_EMBED_DIMENSIONS
-- (768 for nomic-embed-text on CPU, 384 for bge-small-en-v1.5 on GPU).

CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE IF NOT EXISTS spaces (
    slug TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    scope TEXT NOT NULL CHECK (scope IN ('org_wide', 'department')),
    description TEXT NOT NULL DEFAULT '',
    default_groups TEXT[] NOT NULL DEFAULT '{}',
    starter_prompts TEXT[] NOT NULL DEFAULT '{}',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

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

CREATE INDEX IF NOT EXISTS idx_documents_space
    ON documents (space);

CREATE INDEX IF NOT EXISTS idx_documents_allowed_groups
    ON documents USING GIN (allowed_groups);

CREATE TABLE IF NOT EXISTS document_chunks (
    id BIGSERIAL PRIMARY KEY,
    document_id UUID NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    chunk_index INTEGER NOT NULL,
    page_number INTEGER,
    content TEXT NOT NULL,
    content_sha256 TEXT NOT NULL,
    embedding vector(768) NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_document_chunks_doc_id
    ON document_chunks (document_id);

CREATE INDEX IF NOT EXISTS idx_document_chunks_embedding_hnsw
    ON document_chunks USING hnsw (embedding vector_cosine_ops);
