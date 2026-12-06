"""FastAPI entrypoint for Private RAG Platform."""

from __future__ import annotations

import logging
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal

from fastapi import (
    Depends,
    FastAPI,
    File,
    Form,
    HTTPException,
    Request,
    Response,
    UploadFile,
    status,
)
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from src.auth import UserContext, get_current_user, require_uploader
from src.config import Settings, get_settings
from src.db.repository import DocumentRepository, PostgresRepository
from src.ingestion.parser import DocumentValidationError
from src.llm.client import ModelBackendError, ModelClient, ModelClientProtocol
from src.rag.service import RAGService, SecurityBlockError
from src.security.audit import audit_logger
from src.spaces import normalize_space_slug

logger = logging.getLogger("private_rag.api")
STATIC_DIR = Path(__file__).resolve().parent.parent / "static"


class ChatRequest(BaseModel):
    question: str = Field(..., min_length=2, max_length=2000)
    space: str | None = Field(default=None, max_length=64)


class CitationOut(BaseModel):
    index: int
    document_id: str
    filename: str
    space: str
    page_number: int | None
    similarity: float
    excerpt: str


class ChatResponse(BaseModel):
    request_id: str
    answer: str
    citations: list[CitationOut]
    question_redactions: dict[str, int]
    answer_redactions: dict[str, int]
    blocked_chunks: int


class DocumentOut(BaseModel):
    id: str
    filename: str
    extension: str
    page_count: int
    chunk_count: int
    content_sha256: str
    space: str
    allowed_groups: list[str]
    redaction_count: int
    created_at: str


class SpaceOut(BaseModel):
    slug: str
    name: str
    scope: str
    description: str
    default_groups: list[str]
    starter_prompts: list[str]
    document_count: int
    chunk_count: int
    pii_redacted: int


class SpacesResponse(BaseModel):
    org_wide: list[SpaceOut]
    department: list[SpaceOut]
    total_authorized_documents: int


class SpaceUpsertRequest(BaseModel):
    slug: str = Field(..., min_length=2, max_length=48)
    name: str = Field(..., min_length=2, max_length=80)
    scope: Literal["org_wide", "department"] = "department"
    description: str = Field(default="", max_length=300)
    default_groups: list[str] = Field(default_factory=list)
    starter_prompts: list[str] = Field(default_factory=list)


class DocumentAccessUpdateRequest(BaseModel):
    space: str = Field(..., min_length=1, max_length=48)
    allowed_groups: list[str] = Field(default_factory=list)


class FeedbackRequest(BaseModel):
    chat_request_id: str = Field(default="", max_length=64)
    rating: Literal["helpful", "flagged"]
    reason: str = Field(default="", max_length=200)


class PlatformStatsResponse(BaseModel):
    authorized_documents: int
    restricted_documents: int
    total_chunks: int
    total_pii_redacted: int
    recent_queries: int
    recent_uploads: int
    recent_security_blocks: int
    security_controls: dict[str, bool]


class UploadResponse(BaseModel):
    document: DocumentOut
    redactions: dict[str, int]


class UserProfileResponse(BaseModel):
    username: str
    email: str
    groups: list[str]
    can_upload: bool
    is_admin: bool
    is_user: bool
    auth_mode: str
    model_backend: str
    llm_model: str
    embed_model: str


def create_app(
    *,
    settings: Settings | None = None,
    repo: DocumentRepository | None = None,
    model_client: ModelClientProtocol | None = None,
    init_db_on_startup: bool = True,
) -> FastAPI:
    """Application factory supporting dependency injection for tests."""
    app_settings = settings or get_settings()
    app_repo: DocumentRepository = repo or PostgresRepository(
        app_settings.database_url, app_settings.embed_dimensions
    )
    app_model_client: ModelClientProtocol = model_client or ModelClient(app_settings)
    rag_service = RAGService(
        settings=app_settings,
        repo=app_repo,
        model_client=app_model_client,
    )

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        if init_db_on_startup:
            try:
                app_repo.init_schema()
            except Exception as exc:
                logger.warning("Database schema init deferred/failed on startup: %s", exc)
        yield

    app = FastAPI(
        title=app_settings.app_name,
        version=app_settings.app_version,
        lifespan=lifespan,
    )

    # Override get_settings so injected settings propagate to auth dependencies
    app.dependency_overrides[get_settings] = lambda: app_settings

    @app.middleware("http")
    async def add_security_headers(request: Request, call_next):  # type: ignore[no-untyped-def]
        request.state.request_id = request.headers.get("x-request-id") or str(uuid.uuid4())
        response = await call_next(request)
        response.headers["X-Request-ID"] = request.state.request_id
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; script-src 'self'; style-src 'self'; "
            "img-src 'self' data:; connect-src 'self'; frame-ancestors 'none';"
        )
        return response

    @app.get("/api/health")
    async def health() -> JSONResponse:
        db_ok = app_repo.ping()
        model_ok = await app_model_client.health_check()
        status_code = status.HTTP_200_OK if db_ok else status.HTTP_503_SERVICE_UNAVAILABLE
        return JSONResponse(
            status_code=status_code,
            content={
                "status": "ok" if (db_ok and model_ok) else ("degraded" if db_ok else "unhealthy"),
                "database": "up" if db_ok else "down",
                "model_backend": app_settings.model_backend,
                "model_server": "up" if model_ok else "warming_or_down",
            },
        )

    @app.get("/api/livez")
    async def livez() -> dict[str, str]:
        return {"status": "alive"}

    @app.get("/api/me", response_model=UserProfileResponse)
    async def get_me(user: UserContext = Depends(get_current_user)) -> UserProfileResponse:
        return UserProfileResponse(
            username=user.username,
            email=user.email,
            groups=list(user.groups),
            can_upload=user.can_upload,
            is_admin=user.can_upload,
            is_user=user.is_user,
            auth_mode=user.auth_mode,
            model_backend=app_settings.model_backend,
            llm_model=app_settings.llm_model,
            embed_model=app_settings.embed_model,
        )

    @app.get("/api/spaces", response_model=SpacesResponse)
    async def list_spaces(
        include_all: bool = False,
        user: UserContext = Depends(get_current_user),
    ) -> SpacesResponse:
        if include_all and not user.can_upload:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Admin / uploader role required to view all org allocations.",
            )

        docs = app_repo.list_documents(user.groups, include_all=include_all)
        by_space: dict[str, list] = {}
        for d in docs:
            by_space.setdefault(d.space, []).append(d)

        db_spaces = app_repo.list_spaces()
        known_slugs = {s.slug for s in db_spaces}

        org_wide: list[SpaceOut] = []
        department: list[SpaceOut] = []
        user_group_set = set(user.groups)

        for spec in db_spaces:
            space_docs = by_space.get(spec.slug, [])
            is_allocated = (
                spec.scope == "org_wide"
                or include_all
                or bool(set(spec.default_groups).intersection(user_group_set))
                or len(space_docs) > 0
            )
            if not is_allocated:
                continue

            item = SpaceOut(
                slug=spec.slug,
                name=spec.name,
                scope=spec.scope,
                description=spec.description,
                default_groups=list(spec.default_groups),
                starter_prompts=list(spec.starter_prompts),
                document_count=len(space_docs),
                chunk_count=sum(d.chunk_count for d in space_docs),
                pii_redacted=sum(d.redaction_count for d in space_docs),
            )
            if spec.scope == "org_wide":
                org_wide.append(item)
            else:
                department.append(item)

        # Include any ad-hoc document spaces not yet registered in the spaces table
        for slug, space_docs in sorted(by_space.items()):
            if slug in known_slugs:
                continue
            groups = sorted({g for d in space_docs for g in d.allowed_groups})
            scope = "department" if groups else "org_wide"
            label = slug.replace("-", " ").title()
            item = SpaceOut(
                slug=slug,
                name=label,
                scope=scope,
                description=f"Custom knowledge space for {label}.",
                default_groups=groups,
                starter_prompts=[f"Summarize key policies in {label}."],
                document_count=len(space_docs),
                chunk_count=sum(d.chunk_count for d in space_docs),
                pii_redacted=sum(d.redaction_count for d in space_docs),
            )
            if scope == "org_wide":
                org_wide.append(item)
            else:
                department.append(item)

        return SpacesResponse(
            org_wide=org_wide,
            department=department,
            total_authorized_documents=len(docs),
        )

    @app.post("/api/spaces", response_model=SpaceOut, status_code=status.HTTP_201_CREATED)
    async def create_space(
        payload: SpaceUpsertRequest,
        request: Request,
        admin: UserContext = Depends(require_uploader),
    ) -> SpaceOut:
        slug = normalize_space_slug(payload.slug)
        if slug == "all":
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Space slug 'all' is reserved.",
            )
        groups = [] if payload.scope == "org_wide" else payload.default_groups
        if payload.scope == "department" and not [g for g in groups if g.strip()]:
            groups = [slug]

        record = app_repo.upsert_space(
            slug=slug,
            name=payload.name.strip(),
            scope=payload.scope,
            description=payload.description.strip(),
            default_groups=groups,
            starter_prompts=payload.starter_prompts,
        )
        audit_logger.log_event(
            action="space_upsert",
            outcome="success",
            actor=admin.username,
            groups=list(admin.groups),
            request_id=request.state.request_id,
            resource_id=record.slug,
            details={"scope": record.scope, "default_group_count": len(record.default_groups)},
        )
        doc_count = app_repo.count_documents_in_space(record.slug)
        return SpaceOut(
            slug=record.slug,
            name=record.name,
            scope=record.scope,
            description=record.description,
            default_groups=record.default_groups,
            starter_prompts=record.starter_prompts,
            document_count=doc_count,
            chunk_count=0,
            pii_redacted=0,
        )

    @app.put("/api/spaces/{slug}", response_model=SpaceOut)
    async def update_space(
        slug: str,
        payload: SpaceUpsertRequest,
        request: Request,
        admin: UserContext = Depends(require_uploader),
    ) -> SpaceOut:
        clean_slug = normalize_space_slug(slug)
        if clean_slug == "all":
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Space slug 'all' is reserved.",
            )
        groups = [] if payload.scope == "org_wide" else payload.default_groups
        if payload.scope == "department" and not [g for g in groups if g.strip()]:
            groups = [clean_slug]

        record = app_repo.upsert_space(
            slug=clean_slug,
            name=payload.name.strip(),
            scope=payload.scope,
            description=payload.description.strip(),
            default_groups=groups,
            starter_prompts=payload.starter_prompts,
        )
        audit_logger.log_event(
            action="space_update",
            outcome="success",
            actor=admin.username,
            groups=list(admin.groups),
            request_id=request.state.request_id,
            resource_id=record.slug,
            details={"scope": record.scope, "default_group_count": len(record.default_groups)},
        )
        doc_count = app_repo.count_documents_in_space(record.slug)
        return SpaceOut(
            slug=record.slug,
            name=record.name,
            scope=record.scope,
            description=record.description,
            default_groups=record.default_groups,
            starter_prompts=record.starter_prompts,
            document_count=doc_count,
            chunk_count=0,
            pii_redacted=0,
        )

    @app.delete(
        "/api/spaces/{slug}",
        status_code=status.HTTP_204_NO_CONTENT,
        response_class=Response,
    )
    async def delete_space(
        slug: str,
        request: Request,
        admin: UserContext = Depends(require_uploader),
    ) -> Response:
        clean_slug = normalize_space_slug(slug)
        if clean_slug == "general":
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Default 'general' space cannot be deleted.",
            )
        doc_count = app_repo.count_documents_in_space(clean_slug)
        if doc_count > 0:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=(
                    f"Cannot delete space '{clean_slug}' while {doc_count} document(s) remain. "
                    "Move or delete them first."
                ),
            )
        deleted = app_repo.delete_space(clean_slug)
        audit_logger.log_event(
            action="space_delete",
            outcome="success" if deleted else "not_found",
            actor=admin.username,
            groups=list(admin.groups),
            request_id=request.state.request_id,
            resource_id=clean_slug,
        )
        if not deleted:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Space not found.")
        return Response(status_code=status.HTTP_204_NO_CONTENT)

    @app.get("/api/documents", response_model=list[DocumentOut])
    async def list_documents(
        request: Request,
        space: str | None = None,
        include_all: bool = False,
        user: UserContext = Depends(get_current_user),
    ) -> list[DocumentOut]:
        if include_all and not user.can_upload:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Admin / uploader role required to view full org document catalog.",
            )
        target_space = (
            None
            if not space or space.strip().lower() in {"", "all"}
            else normalize_space_slug(space)
        )
        docs = app_repo.list_documents(
            user.groups,
            space=target_space,
            include_all=include_all,
        )
        audit_logger.log_event(
            action="document_list",
            outcome="success",
            actor=user.username,
            groups=list(user.groups),
            request_id=request.state.request_id,
            details={
                "visible_document_count": len(docs),
                "space": target_space or "all",
                "admin_scope": include_all,
            },
        )
        return [
            DocumentOut(
                id=d.id,
                filename=d.filename,
                extension=d.extension,
                page_count=d.page_count,
                chunk_count=d.chunk_count,
                content_sha256=d.content_sha256,
                space=d.space,
                allowed_groups=d.allowed_groups,
                redaction_count=d.redaction_count,
                created_at=d.created_at.isoformat(),
            )
            for d in docs
        ]

    @app.post("/api/documents/upload", response_model=UploadResponse, status_code=201)
    async def upload_document(
        request: Request,
        file: UploadFile = File(...),
        space: str = Form(default="general"),
        allowed_groups: str = Form(default=""),
        user: UserContext = Depends(require_uploader),
    ) -> UploadResponse:
        # Read at most max_upload_bytes + 1 to enforce cap without OOM
        raw_bytes = await file.read(app_settings.max_upload_bytes + 1)
        groups_list = [g.strip() for g in allowed_groups.split(",") if g.strip()]

        try:
            outcome = await rag_service.ingest_document(
                filename=file.filename or "document.txt",
                raw_bytes=raw_bytes,
                space=space,
                allowed_groups=groups_list,
                user=user,
                request_id=request.state.request_id,
            )
        except DocumentValidationError as exc:
            audit_logger.log_event(
                action="document_upload",
                outcome="rejected_validation",
                actor=user.username,
                groups=list(user.groups),
                request_id=request.state.request_id,
                details={"reason": str(exc)},
            )
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
        except SecurityBlockError as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail={"message": str(exc), "matched_rules": exc.matched_rules},
            ) from exc
        except ModelBackendError as exc:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="Internal embedding service unavailable.",
            ) from exc

        doc = outcome.document
        return UploadResponse(
            document=DocumentOut(
                id=doc.id,
                filename=doc.filename,
                extension=doc.extension,
                page_count=doc.page_count,
                chunk_count=doc.chunk_count,
                content_sha256=doc.content_sha256,
                space=doc.space,
                allowed_groups=doc.allowed_groups,
                redaction_count=doc.redaction_count,
                created_at=doc.created_at.isoformat(),
            ),
            redactions=outcome.redactions,
        )

    @app.patch("/api/documents/{document_id}", response_model=DocumentOut)
    async def update_document_access(
        document_id: str,
        payload: DocumentAccessUpdateRequest,
        request: Request,
        admin: UserContext = Depends(require_uploader),
    ) -> DocumentOut:
        clean_space = normalize_space_slug(payload.space)
        updated = app_repo.update_document_access(
            document_id,
            space=clean_space,
            allowed_groups=payload.allowed_groups,
        )
        audit_logger.log_event(
            action="document_update_access",
            outcome="success" if updated else "not_found",
            actor=admin.username,
            groups=list(admin.groups),
            request_id=request.state.request_id,
            resource_id=document_id,
            details={
                "space": clean_space,
                "restricted_group_count": len(updated.allowed_groups) if updated else 0,
            },
        )
        if updated is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found.")
        return DocumentOut(
            id=updated.id,
            filename=updated.filename,
            extension=updated.extension,
            page_count=updated.page_count,
            chunk_count=updated.chunk_count,
            content_sha256=updated.content_sha256,
            space=updated.space,
            allowed_groups=updated.allowed_groups,
            redaction_count=updated.redaction_count,
            created_at=updated.created_at.isoformat(),
        )

    @app.delete(
        "/api/documents/{document_id}",
        status_code=status.HTTP_204_NO_CONTENT,
        response_class=Response,
    )
    async def delete_document(
        document_id: str,
        request: Request,
        user: UserContext = Depends(require_uploader),
    ) -> Response:
        deleted = app_repo.delete_document(document_id)
        audit_logger.log_event(
            action="document_delete",
            outcome="success" if deleted else "not_found",
            actor=user.username,
            groups=list(user.groups),
            request_id=request.state.request_id,
            resource_id=document_id,
        )
        if not deleted:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found.")
        return Response(status_code=status.HTTP_204_NO_CONTENT)

    @app.post("/api/chat", response_model=ChatResponse)
    async def chat(
        payload: ChatRequest,
        request: Request,
        user: UserContext = Depends(get_current_user),
    ) -> ChatResponse:
        try:
            outcome = await rag_service.ask_question(
                question=payload.question,
                user=user,
                request_id=request.state.request_id,
                space=payload.space,
            )
        except SecurityBlockError as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail={"message": str(exc), "matched_rules": exc.matched_rules},
            ) from exc
        except ModelBackendError as exc:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="Internal LLM or embedding service unavailable.",
            ) from exc

        return ChatResponse(
            request_id=request.state.request_id,
            answer=outcome.answer,
            citations=[
                CitationOut(
                    index=c.index,
                    document_id=c.document_id,
                    filename=c.filename,
                    space=c.space,
                    page_number=c.page_number,
                    similarity=c.similarity,
                    excerpt=c.excerpt,
                )
                for c in outcome.citations
            ],
            question_redactions=outcome.question_redactions,
            answer_redactions=outcome.answer_redactions,
            blocked_chunks=outcome.blocked_chunks,
        )

    @app.get("/api/stats", response_model=PlatformStatsResponse)
    async def get_stats(
        include_all: bool = False,
        user: UserContext = Depends(get_current_user),
    ) -> PlatformStatsResponse:
        if include_all and not user.can_upload:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Admin / uploader role required to view org-wide statistics.",
            )
        docs = app_repo.list_documents(user.groups, include_all=include_all)
        counts = audit_logger.summary_counts()
        return PlatformStatsResponse(
            authorized_documents=len(docs),
            restricted_documents=sum(1 for d in docs if len(d.allowed_groups) > 0),
            total_chunks=sum(d.chunk_count for d in docs),
            total_pii_redacted=sum(d.redaction_count for d in docs),
            recent_queries=counts["recent_queries"],
            recent_uploads=counts["recent_uploads"],
            recent_security_blocks=counts["recent_security_blocks"],
            security_controls={
                "pii_redaction": app_settings.enable_pii_redaction,
                "injection_screening": app_settings.enable_injection_screening,
                "block_injected_documents": app_settings.block_injected_documents,
                "entra_proxy_auth": app_settings.auth_mode == "proxy",
            },
        )

    @app.get("/api/audit/recent")
    async def get_recent_audit(
        limit: int = 30,
        _admin: UserContext = Depends(require_uploader),
    ) -> list[dict[str, object]]:
        return audit_logger.recent_events(limit=min(max(limit, 1), 100))

    @app.post("/api/feedback", status_code=status.HTTP_202_ACCEPTED)
    async def submit_feedback(
        payload: FeedbackRequest,
        request: Request,
        user: UserContext = Depends(get_current_user),
    ) -> dict[str, str]:
        audit_logger.log_event(
            action="chat_feedback",
            outcome=payload.rating,
            actor=user.username,
            groups=list(user.groups),
            request_id=request.state.request_id,
            resource_id=payload.chat_request_id or None,
            details={"has_reason": bool(payload.reason.strip())},
        )
        return {"status": "recorded"}

    if STATIC_DIR.exists():
        app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

        @app.get("/", include_in_schema=False)
        async def index() -> FileResponse:
            return FileResponse(STATIC_DIR / "index.html")

    return app


app = create_app()
