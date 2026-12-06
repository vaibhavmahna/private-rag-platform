"""Authentication and RBAC group resolution for Entra ID (oauth2-proxy) and local dev."""

from __future__ import annotations

from dataclasses import dataclass

from fastapi import Depends, HTTPException, Request, status

from src.config import Settings, get_settings


@dataclass(frozen=True)
class UserContext:
    """Authenticated user identity and group memberships."""

    username: str
    email: str
    groups: tuple[str, ...]
    can_upload: bool
    is_user: bool
    auth_mode: str


def _parse_groups(raw: str | None) -> tuple[str, ...]:
    if not raw:
        return ()
    parts = [part.strip() for part in raw.replace(";", ",").split(",")]
    unique = sorted({p for p in parts if p})
    return tuple(unique)


def get_current_user(
    request: Request,
    settings: Settings = Depends(get_settings),
) -> UserContext:
    """Extract authenticated user identity and Entra ID groups.

    In `proxy` mode (production Kubernetes), trusts headers injected strictly by
    oauth2-proxy after Entra ID OIDC authentication:
      - X-Forwarded-Email / X-Auth-Request-Email
      - X-Forwarded-User / X-Auth-Request-User
      - X-Forwarded-Groups / X-Auth-Request-Groups

    In `local` mode (Docker Compose local development), falls back to configured
    default identity while allowing X-Local-User / X-Local-Groups headers so devs
    can test uploaders and restricted groups locally on localhost:8080.
    """
    if settings.auth_mode == "proxy":
        email = (
            request.headers.get("x-auth-request-email")
            or request.headers.get("x-forwarded-email")
            or ""
        ).strip()
        user = (
            request.headers.get("x-auth-request-user")
            or request.headers.get("x-forwarded-user")
            or email
        ).strip()
        raw_groups = (
            request.headers.get("x-auth-request-groups")
            or request.headers.get("x-forwarded-groups")
            or ""
        )

        if not user and not email:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Authentication required via Entra ID / oauth2-proxy.",
            )

        groups = _parse_groups(raw_groups)
        if settings.users_group and (
            settings.users_group not in groups and settings.uploaders_group not in groups
        ):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="User is not a member of an authorized RAG access group.",
            )
    else:
        email = (
            request.headers.get("x-local-user")
            or request.headers.get("x-forwarded-email")
            or settings.local_default_user
        ).strip()
        user = email
        raw_groups = (
            request.headers.get("x-local-groups")
            if "x-local-groups" in request.headers
            else (
                request.headers.get("x-forwarded-groups")
                if "x-forwarded-groups" in request.headers
                else settings.local_default_groups
            )
        )
        groups = _parse_groups(raw_groups)

    can_upload = settings.uploaders_group in groups
    is_user = (settings.users_group in groups) if settings.users_group else True
    return UserContext(
        username=user,
        email=email or user,
        groups=groups,
        can_upload=can_upload,
        is_user=is_user,
        auth_mode=settings.auth_mode,
    )


def require_uploader(user: UserContext = Depends(get_current_user)) -> UserContext:
    """FastAPI dependency enforcing membership in the uploaders group."""
    if not user.can_upload:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Uploader group membership is required to manage documents.",
        )
    return user
