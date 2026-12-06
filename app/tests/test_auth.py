"""Unit tests for Entra ID (oauth2-proxy) and local authentication modes."""

from fastapi.testclient import TestClient

from src.config import Settings
from src.main import create_app
from tests.conftest import FakeModelClient, InMemoryRepository


def _make_proxy_client() -> TestClient:
    settings = Settings(
        auth_mode="proxy",
        users_group="group-users-uuid",
        uploaders_group="group-uploaders-uuid",
        embed_dimensions=64,
    )
    app = create_app(
        settings=settings,
        repo=InMemoryRepository(),
        model_client=FakeModelClient(dim=64),
        init_db_on_startup=False,
    )
    return TestClient(app)


def test_proxy_mode_requires_auth_headers() -> None:
    client = _make_proxy_client()
    resp = client.get("/api/me")
    assert resp.status_code == 401


def test_proxy_mode_rejects_user_outside_rag_groups() -> None:
    client = _make_proxy_client()
    resp = client.get(
        "/api/me",
        headers={
            "X-Forwarded-Email": "outsider@corp.example",
            "X-Forwarded-Groups": "unrelated-group",
        },
    )
    assert resp.status_code == 403


def test_proxy_mode_distinguishes_users_and_uploaders() -> None:
    client = _make_proxy_client()
    staff = client.get(
        "/api/me",
        headers={
            "X-Forwarded-Email": "staff@corp.example",
            "X-Forwarded-Groups": "group-users-uuid",
        },
    )
    assert staff.status_code == 200
    assert staff.json()["can_upload"] is False

    uploader = client.get(
        "/api/me",
        headers={
            "X-Forwarded-Email": "admin@corp.example",
            "X-Forwarded-Groups": "group-users-uuid,group-uploaders-uuid",
        },
    )
    assert uploader.status_code == 200
    assert uploader.json()["can_upload"] is True
