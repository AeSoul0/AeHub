"""
@file tests/test_auth.py
@description Login, logout and session checks of the access key.
"""

import os

os.environ["GROQ_API_KEY"] = "mock_key"
os.environ["POSTGRES_URL"] = "sqlite:///./aehub.db"

from unittest.mock import AsyncMock, MagicMock, patch  # noqa: E402 - the environment above must be set first

patch("main.startup_db").start()

import pytest  # noqa: E402 - the environment above must be set first
from fastapi.testclient import TestClient  # noqa: E402 - the environment above must be set first

from app.core.db import get_db  # noqa: E402 - the environment above must be set first
from app.core.security import RoleEnum  # noqa: E402 - the environment above must be set first
from main import AEHUB_SECRET_KEY, app  # noqa: E402 - the environment above must be set first


def mock_get_db():
    mock_db = MagicMock()

    mock_user = MagicMock()
    mock_user.id = "admin"
    mock_user.is_active = True

    mock_workspace = MagicMock()
    mock_workspace.id = "default"

    mock_membership = MagicMock()
    mock_membership.role = RoleEnum.ADMIN

    mock_db.query.return_value.filter.return_value.first.side_effect = [
        mock_user,
        mock_workspace,
        mock_user,
        mock_membership,
    ]

    yield mock_db


app.dependency_overrides[get_db] = mock_get_db

client = TestClient(app)


@pytest.fixture(autouse=True)
def no_login_guard():
    """The guard of the access key has its own tests (tests/security/test_login_guard.py)."""
    with (
        patch("app.core.login_guard.blocked_for", AsyncMock(return_value=0)),
        patch("app.core.login_guard.record_failure", AsyncMock(return_value=0)),
        patch("app.core.login_guard.record_success", AsyncMock(return_value=None)),
    ):
        yield


def test_auth_login_success():
    response = client.post("/api/auth/login", json={"key": AEHUB_SECRET_KEY})

    assert response.status_code == 200
    assert "aehub_session_token" in response.cookies
    # The token lives only in the HttpOnly cookie.
    assert "session_token" not in response.json()


def test_auth_login_failure():
    response = client.post("/api/auth/login", json={"key": "wrong-key"})

    assert response.status_code == 401


def test_auth_login_rejects_a_non_string_key():
    response = client.post("/api/auth/login", json={"key": 12345})

    assert response.status_code == 401


def test_protected_route_without_auth():
    # Attempt to access a protected endpoint without a cookie or header.
    client.cookies.clear()

    response = client.get("/api/memory")

    assert response.status_code == 401
