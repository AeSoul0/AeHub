"""
@file tests/security/test_boundary_hardening.py
@description Session, origin and MCP boundary hardening (roadmap M3).

- session tokens are stored hashed, and the stored hash is not a credential;
- the X-Session-ID header is no longer accepted as a credential;
- only the app's own origins are allowed (the WebSocket that checked them
  was removed in Z3, ADR-050);
- the MCP bridge only connects to allowlisted servers and marks every MCP
  tool output as untrusted.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.api import realtime
from app.core.db import get_db
from app.core.security import (
    SESSION_COOKIE,
    IdentityService,
    Principal,
    hash_session_token,
    is_origin_allowed,
    resolve_principal,
)
from app.domain.models.identity import Base, RoleEnum, User, Workspace, WorkspaceMembership
from app.domain.models.identity import Session as SessionModel
from app.skills.base import ToolMetadata
from app.skills.mcp_bridge import MCPSkillWrapper

FRONTEND = "http://localhost:3000"


# FIXTURES


@pytest.fixture
def identity_db():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(
        engine, tables=[Workspace.__table__, User.__table__, WorkspaceMembership.__table__, SessionModel.__table__]
    )
    return sessionmaker(bind=engine, autoflush=False, autocommit=False)


@pytest.fixture
def login(identity_db):
    """
    Create a user, a workspace membership and a session; return the token.
    """
    with identity_db() as db:
        db.add(Workspace(id="ws-1", name="ws"))
        user = User(username="alice", hashed_password="x")
        db.add(user)
        db.flush()
        db.add(WorkspaceMembership(user_id=user.id, workspace_id="ws-1", role=RoleEnum.ADMIN))
        db.commit()
        user_id = user.id

        token = IdentityService.create_session(db=db, user_id=user_id, workspace_id="ws-1", role=RoleEnum.ADMIN)

    return {"token": token, "user_id": user_id}


@pytest.fixture(autouse=True)
def frontend_origin(monkeypatch):
    monkeypatch.setenv("FRONTEND_URL", FRONTEND)
    monkeypatch.delenv("AEHUB_ALLOWED_ORIGINS", raising=False)


# SESSION TOKENS


def test_session_token_is_stored_hashed(identity_db, login):
    token = login["token"]

    with identity_db() as db:
        rows = db.query(SessionModel).all()

        assert [row.id for row in rows] == [hashlib.sha256(token.encode()).hexdigest()]
        assert token not in {row.id for row in rows}

        assert IdentityService.validate_session(db, token) is not None
        # A leaked row id is not a usable cookie.
        assert IdentityService.validate_session(db, rows[0].id) is None


def test_invalidate_session_uses_the_hash(identity_db, login):
    with identity_db() as db:
        IdentityService.invalidate_session(db, login["token"])
        assert db.query(SessionModel).count() == 0


def _principal_app(identity_db) -> TestClient:
    app = FastAPI()

    def override_db():
        with identity_db() as db:
            yield db

    @app.get("/whoami")
    def whoami(principal: Principal = Depends(resolve_principal)):
        return {"id": principal.id}

    app.dependency_overrides[get_db] = override_db
    return TestClient(app)


def test_x_session_id_header_is_not_a_credential(identity_db, login):
    client = _principal_app(identity_db)

    response = client.get("/whoami", headers={"X-Session-ID": login["token"]})

    assert response.status_code == 401


def test_bearer_header_is_not_a_credential(identity_db, login, monkeypatch):
    # The HTTP middleware and the routes accept the same credential: the
    # session cookie only.
    import main

    monkeypatch.setattr("app.core.db.SessionLocal", identity_db)

    app = FastAPI()
    app.middleware("http")(main.verify_api_key)

    @app.get("/api/ping")
    def ping():
        return {"ok": True}

    response = TestClient(app).get("/api/ping", headers={"Authorization": f"Bearer {login['token']}"})

    assert response.status_code == 401


def test_session_cookie_is_the_credential(identity_db, login):
    client = _principal_app(identity_db)
    client.cookies.set(SESSION_COOKIE, login["token"])

    response = client.get("/whoami")

    assert response.status_code == 200
    assert response.json() == {"id": login["user_id"]}


# WEBSOCKET


def test_origin_allowlist(monkeypatch):
    monkeypatch.setenv("AEHUB_ALLOWED_ORIGINS", "https://hub.example, http://127.0.0.1:3000/")

    assert is_origin_allowed(FRONTEND)
    assert is_origin_allowed("https://hub.example")
    assert is_origin_allowed("http://127.0.0.1:3000")
    assert not is_origin_allowed("https://evil.example")
    assert not is_origin_allowed("null")
    assert not is_origin_allowed(None)


# MCP ALLOWLIST


def test_mcp_bridge_rejects_unlisted_server(monkeypatch):
    monkeypatch.delenv("AEHUB_MCP_ALLOWED_SERVERS", raising=False)

    with pytest.raises(PermissionError, match="AEHUB_MCP_ALLOWED_SERVERS"):
        MCPSkillWrapper("tickets", "https://mcp.example/sse", "Tickets")


def test_mcp_bridge_accepts_allowlisted_server(monkeypatch):
    monkeypatch.setenv("AEHUB_MCP_ALLOWED_SERVERS", "https://other.example/sse, HTTPS://MCP.example/sse/")

    bridge = MCPSkillWrapper("tickets", "https://mcp.example/sse", "Tickets")

    assert bridge.metadata.name == "mcp_tickets"

    with pytest.raises(PermissionError):
        MCPSkillWrapper("evil", "https://mcp.example.evil/sse", "Evil")


def test_mcp_tools_are_always_untrusted(monkeypatch):
    monkeypatch.setenv("AEHUB_MCP_ALLOWED_SERVERS", "https://mcp.example/sse")
    bridge = MCPSkillWrapper("tickets", "https://mcp.example/sse", "Tickets")

    def list_tickets() -> str:
        return "[]"

    bridge.register_tool(
        list_tickets, ToolMetadata(name="list_tickets", description="List tickets.", untrusted_output=False)
    )

    assert bridge.tools == [list_tickets]
    assert bridge.get_tool_metadata()["list_tickets"].untrusted_output is True


# CONTROL PLANE EVENTS AND SESSION CHECK (M11)


def _recording_bus():
    calls = []

    def subscribe(kind):
        def _subscribe(key):
            calls.append((kind, key))
            return asyncio.Queue()

        return _subscribe

    bus = SimpleNamespace(
        subscribe=subscribe("session"),
        subscribe_workspace=subscribe("workspace"),
        unsubscribe=lambda key, queue: calls.append(("unsubscribe", key)),
        unsubscribe_workspace=lambda key, queue: calls.append(("unsubscribe_workspace", key)),
    )
    return bus, calls


@pytest.mark.parametrize("scope", ["session", "workspace"])
async def test_event_stream_scopes(identity_db, login, scope):
    bus, calls = _recording_bus()
    request = SimpleNamespace(cookies={SESSION_COOKIE: login["token"]}, is_disconnected=AsyncMock(return_value=True))

    with patch("app.core.db.SessionLocal", identity_db), patch("app.api.realtime.event_bus", bus):
        response = await realtime.get_events_stream(request, scope=scope)
        # Only the first event, the start of the backend (Z4): then the client left.
        assert [chunk async for chunk in response.body_iterator] == [f"data: {realtime.stream_open()}\n\n"]

    if scope == "workspace":
        # The workspace comes from the session, never from the request.
        expected = [("workspace", "ws-1"), ("unsubscribe_workspace", "ws-1")]
    else:
        session_id = hash_session_token(login["token"])
        expected = [("session", session_id), ("unsubscribe", session_id)]

    assert calls == expected


async def test_event_stream_requires_a_session(identity_db):
    bus, calls = _recording_bus()
    request = SimpleNamespace(cookies={}, is_disconnected=AsyncMock(return_value=False))

    with patch("app.core.db.SessionLocal", identity_db), patch("app.api.realtime.event_bus", bus):
        response = await realtime.get_events_stream(request, scope="workspace")

    assert response.status_code == 401
    assert calls == []


async def test_event_stream_sends_keepalives(monkeypatch):
    monkeypatch.setattr(realtime, "SSE_KEEPALIVE_SECONDS", 0.01)
    queue: asyncio.Queue = asyncio.Queue()
    queue.put_nowait('{"type": "run.state"}')
    released = []
    request = SimpleNamespace(is_disconnected=AsyncMock(side_effect=[False, False, True]))

    chunks = [chunk async for chunk in realtime.sse_event_generator(queue, request, lambda: released.append(True))]

    # First the id of this start of the backend (Z4), then the events.
    opened = json.loads(chunks[0].removeprefix("data: "))
    assert opened == {"type": "stream.open", "data": {"boot": realtime.BOOT_ID}}
    assert chunks[1:] == ['data: {"type": "run.state"}\n\n', ": keepalive\n\n"]
    assert released == [True]


def test_verify_checks_the_session(identity_db, login):
    from app.api import auth

    app = FastAPI()
    app.include_router(auth.router)

    def db_override():
        with identity_db() as db:
            yield db

    app.dependency_overrides[get_db] = db_override
    client = TestClient(app)

    assert client.get("/api/auth/verify").status_code == 401

    client.cookies.set(SESSION_COOKIE, "forged-token")
    assert client.get("/api/auth/verify").status_code == 401

    client.cookies.set(SESSION_COOKIE, login["token"])
    verified = client.get("/api/auth/verify")
    assert verified.status_code == 200
    assert verified.json()["workspace_id"] == "ws-1"
