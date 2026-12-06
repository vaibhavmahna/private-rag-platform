"""Application configuration loaded from environment variables."""

from __future__ import annotations

from functools import lru_cache
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime settings for Private RAG Platform."""

    model_config = SettingsConfigDict(
        env_prefix="RAG_",
        env_file=".env",
        extra="ignore",
    )

    app_name: str = "Private RAG Platform"
    app_version: str = "1.0.0"
    log_level: str = "INFO"

    # Database (override via RAG_DATABASE_URL in Docker Compose / Kubernetes)
    database_url: str = "postgresql://localhost:5432/ragdb"

    # Model backend: "ollama" (CPU) or "vllm" (GPU OpenAI-compatible)
    model_backend: Literal["ollama", "vllm"] = "ollama"

    # LLM endpoints & model names
    llm_base_url: str = "http://ollama:11434"
    llm_model: str = "qwen2.5:3b"
    llm_api_key: str = ""
    llm_timeout_seconds: float = 300.0
    llm_temperature: float = 0.1
    llm_max_tokens: int = 1024

    # Embedding endpoints & model names
    embed_base_url: str = "http://ollama:11434"
    embed_model: str = "nomic-embed-text"
    embed_dimensions: int = 768
    embed_api_key: str = ""
    embed_timeout_seconds: float = 60.0

    # Retrieval & chunking
    chunk_size: int = 900
    chunk_overlap: int = 150
    top_k: int = 5
    min_similarity: float = 0.20

    # Identity & RBAC
    # "proxy" enforces oauth2-proxy headers from Entra ID;
    # "local" allows local development user/group switching via headers/defaults.
    auth_mode: Literal["proxy", "local"] = "local"
    uploaders_group: str = "rag-uploaders"
    users_group: str = "rag-users"
    local_default_user: str = "dev.staff@internal.local"
    local_default_groups: str = "rag-users,rag-uploaders"

    # File upload & parser hardening limits
    max_upload_bytes: int = Field(default=10 * 1024 * 1024, ge=1024)  # 10 MiB
    max_pdf_pages: int = Field(default=100, ge=1)
    max_docx_entries: int = Field(default=500, ge=10)
    max_docx_uncompressed_bytes: int = Field(default=50 * 1024 * 1024, ge=1024)  # 50 MiB
    max_zip_compression_ratio: float = Field(default=100.0, ge=5.0)
    max_extracted_chars: int = Field(default=500_000, ge=1000)

    # Security features
    enable_pii_redaction: bool = True
    enable_injection_screening: bool = True
    block_injected_documents: bool = True


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached settings singleton."""
    return Settings()
