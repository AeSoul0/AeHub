"""
@file tests/agent_engine/test_chatgpt_plan.py
@description The owner's ChatGPT plan as a model provider (ADR-092).

The sign-in runs for real up to OpenAI's token endpoint, which is replaced
by its answer: the issued client id, the ID token for this attempt's nonce,
the granted scopes. The requests run for real through Pydantic AI's
provider, with the network replaced by a transport that checks the dialect
OpenAI asks for (streamed, `store: false`, the plan's token) and answers
with a server-sent stream.
"""

from __future__ import annotations

import base64
import json
import time
from typing import Any, Dict, List
from urllib.parse import parse_qs, urlsplit

import httpx2
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.agent_engine.adapters.pydantic_ai_adapter import PydanticAIAdapter
from app.api import auth
from app.api import chatgpt_plan as chatgpt_api
from app.core import db as database
from app.core import login_guard, split_secret
from app.domain.models.audit import AuditChainLink, AuditLog
from app.domain.models.identity import Base, Session, User, Workspace, WorkspaceMembership
from app.llm_config import chatgpt_plan, pricing

CLIENT_ID = "oaiapp_test"


def _jwt(claims: Dict[str, Any]) -> str:
    def part(value: Dict[str, Any]) -> str:
        return base64.urlsafe_b64encode(json.dumps(value).encode()).rstrip(b"=").decode()

    return f"{part({'alg': 'none'})}.{part(claims)}.sig"


def _id_token(nonce: str = "n", email: str = "owner@example.com") -> str:
    return _jwt(
        {
            "iss": "https://auth.openai.com",
            "aud": CLIENT_ID,
            "sub": "user-1",
            "nonce": nonce,
            "email": email,
            "exp": int(time.time()) + 3600,
        }
    )


def _access_token() -> str:
    return _jwt({"sub": "user-1", "exp": int(time.time()) + 3600})


SCOPES = "openid profile email offline_access resource.invoke chatgpt.tokens.use.direct"


@pytest.fixture(autouse=True)
def memory_store(monkeypatch):
    # Secrets in this process only: no keyring, no vault in tests.
    monkeypatch.setattr("app.core.vault.key_store", lambda: None)
    split_secret._memory.clear()
    chatgpt_plan._flows.clear()
    chatgpt_plan._state.limit = None
    chatgpt_plan._state.windows = {}
    chatgpt_plan.clear_models()
    yield
    split_secret._memory.clear()
    chatgpt_plan._flows.clear()


def _connect(scope: str = SCOPES) -> None:
    split_secret.write_secret(
        chatgpt_plan.SECRET,
        json.dumps(
            {
                "client_id": CLIENT_ID,
                "access_token": _access_token(),
                "refresh_token": "refresh-1",
                "id_token": _id_token(),
                "scope": scope,
            }
        ),
    )


# THE SIGN-IN


def test_a_first_sign_in_registers_this_installation():
    url = chatgpt_plan.start(3002, "http://localhost:3000/control-plane/settings")
    query = {name: values[0] for name, values in parse_qs(urlsplit(url).query).items()}

    assert url.startswith("https://auth.openai.com/api/accounts/authorize?")
    assert query["client_id"] == "dynamic_agent_client"
    assert query["agent_name_hint"] == "ÆHub"
    assert query["redirect_uri"] == "http://127.0.0.1:3002/auth/callback"
    assert "chatgpt.tokens.use.direct" in query["scope"].split()
    assert query["code_challenge_method"] == "S256"
    # One opaque id per installation, kept for the next sign-ins.
    assert query["ext_agent_host_id"].startswith("urn:uuid:")
    assert query["ext_agent_host_id"] == chatgpt_plan.host_id()
    assert chatgpt_plan.flow_of(query["state"]) is not None


def test_a_second_sign_in_reuses_the_registration_and_asks_again_for_plan_use():
    _connect(scope="openid profile email offline_access")
    url = chatgpt_plan.start(51234, "http://localhost:3000/control-plane/settings")
    query = {name: values[0] for name, values in parse_qs(urlsplit(url).query).items()}

    assert query["client_id"] == CLIENT_ID
    assert "agent_name_hint" not in query
    assert query["redirect_uri"] == "http://127.0.0.1:51234/auth/callback"
    assert query["id_token_hint"]
    # The last sign-in did not grant plan use: ask for it again.
    assert query["prompt"] == "consent"


@pytest.fixture
def api(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path / 'chatgpt.sqlite3'}")
    models = [Workspace, User, WorkspaceMembership, Session, AuditLog, AuditChainLink]
    Base.metadata.create_all(engine, tables=[model.__table__ for model in models])
    monkeypatch.setattr(database, "SessionLocal", sessionmaker(bind=engine, autoflush=False))
    from unittest.mock import AsyncMock

    monkeypatch.setattr(login_guard, "blocked_for", AsyncMock(return_value=0))
    monkeypatch.setattr(login_guard, "record_failure", AsyncMock(return_value=0))
    monkeypatch.setattr(login_guard, "record_success", AsyncMock())
    app = FastAPI()
    for router in (auth.router, chatgpt_api.router, chatgpt_api.callback_router):
        app.include_router(router)
    yield app
    engine.dispose()


def _owner(app: FastAPI, base_url: str = "http://127.0.0.1:3002") -> TestClient:
    client = TestClient(app, base_url=base_url)
    assert client.post("/api/auth/login", json={"key": auth.settings.AEHUB_SECRET_KEY}).status_code == 200
    return client


def test_continue_with_chatgpt_connects_the_plan_and_is_audited(api, monkeypatch):
    owner = _owner(api)
    assert owner.get("/api/models/chatgpt").json()["connected"] is False

    started = owner.post("/api/models/chatgpt/connect", json={}, headers={"Origin": "http://localhost:3000"})
    assert started.status_code == 200
    query = {name: values[0] for name, values in parse_qs(urlsplit(started.json()["url"]).query).items()}
    state = query["state"]
    nonce = chatgpt_plan.flow_of(state).flow.nonce

    sent: List[Dict[str, str]] = []

    async def token_endpoint(url, data, adapter, **kwargs):
        sent.append(dict(data))
        return adapter.validate_python(
            {
                "access_token": _access_token(),
                "refresh_token": "refresh-1",
                "id_token": _id_token(nonce),
                "scope": SCOPES,
            }
        )

    monkeypatch.setattr("pydantic_ai.providers.openai_chatgpt._post_token_request", token_endpoint)

    back = owner.get(
        "/auth/callback",
        params={"state": state, "code": "code-1", "client_id": CLIENT_ID, "scope": SCOPES},
        follow_redirects=False,
    )
    assert back.status_code == 303
    assert back.headers["location"] == "http://localhost:3000/control-plane/settings?chatgpt=connected"
    # The code was exchanged with the issued client, the same redirect and the PKCE verifier.
    assert sent[0]["client_id"] == CLIENT_ID and sent[0]["code"] == "code-1"
    assert sent[0]["redirect_uri"] == "http://127.0.0.1:3002/auth/callback"
    assert sent[0]["code_verifier"]

    status = owner.get("/api/models/chatgpt").json()
    assert status["connected"] is True and status["plan_usage"] is True
    assert status["email"] == "owner@example.com"
    assert status["storage"] == "memory"
    assert "access_token" not in json.dumps(status) and "refresh-1" not in json.dumps(status)

    # The state is one-shot.
    again = owner.get("/auth/callback", params={"state": state, "code": "code-1"}, follow_redirects=False)
    assert again.status_code == 400

    async def no_revocation(*args, **kwargs):
        raise httpx2.ConnectError("offline")

    monkeypatch.setattr("httpx.AsyncClient.get", no_revocation)
    gone = owner.delete("/api/models/chatgpt").json()
    assert gone == {"disconnected": True, "revoked": False}
    assert chatgpt_plan.signed_in() is False
    # The registration stays, so the next sign-in to this account reuses it.
    assert json.loads(split_secret.read_secret(chatgpt_plan.SECRET) or "{}") == {"client_id": CLIENT_ID}

    with database.SessionLocal() as db:
        actions = [record.tool_name for record in db.query(AuditLog).order_by(AuditLog.timestamp, AuditLog.id)]
        assert actions == ["chatgpt_plan.connect", "chatgpt_plan.disconnect"]
        assert "refresh" not in " ".join(record.execution_result or "" for record in db.query(AuditLog))


def test_a_refused_sign_in_goes_back_without_tokens(api):
    owner = _owner(api)
    url = owner.post("/api/models/chatgpt/connect", json={}, headers={"Origin": "http://localhost:3000"}).json()["url"]
    state = parse_qs(urlsplit(url).query)["state"][0]

    back = owner.get("/auth/callback", params={"state": state, "error": "access_denied"}, follow_redirects=False)
    assert back.headers["location"].endswith("?chatgpt=refused")
    assert chatgpt_plan.signed_in() is False


def test_the_sign_in_needs_the_api_on_this_computer(api):
    owner = _owner(api, base_url="http://aehub.example.com:3002")
    refused = owner.post("/api/models/chatgpt/connect", json={}, headers={"Origin": "http://localhost:3000"})
    assert refused.status_code == 422
    assert "127.0.0.1" in refused.json()["detail"]


def test_the_sign_in_goes_back_only_to_an_origin_of_aehub(api):
    owner = _owner(api)
    refused = owner.post("/api/models/chatgpt/connect", json={}, headers={"Origin": "https://evil.example"})
    assert refused.status_code == 403


# REQUESTS ON THE PLAN


def _stream(text: str) -> bytes:
    message = {
        "id": "msg_1",
        "type": "message",
        "role": "assistant",
        "status": "completed",
        "content": [{"type": "output_text", "text": text, "annotations": []}],
    }
    response = {
        "id": "resp_1",
        "object": "response",
        "created_at": 0,
        "model": "gpt-test",
        "status": "in_progress",
        "output": [],
        "parallel_tool_calls": True,
        "tool_choice": "auto",
        "tools": [],
    }
    done = {
        **response,
        "status": "completed",
        "output": [message],
        "usage": {
            "input_tokens": 12,
            "input_tokens_details": {"cached_tokens": 0},
            "output_tokens": 3,
            "output_tokens_details": {"reasoning_tokens": 0},
            "total_tokens": 15,
        },
    }
    events = [
        {"type": "response.created", "sequence_number": 0, "response": response},
        {
            "type": "response.output_item.added",
            "sequence_number": 1,
            "output_index": 0,
            "item": {**message, "status": "in_progress", "content": []},
        },
        {
            "type": "response.content_part.added",
            "sequence_number": 2,
            "output_index": 0,
            "item_id": "msg_1",
            "content_index": 0,
            "part": {"type": "output_text", "text": "", "annotations": []},
        },
        {
            "type": "response.output_text.delta",
            "sequence_number": 3,
            "output_index": 0,
            "item_id": "msg_1",
            "content_index": 0,
            "delta": text,
            "logprobs": [],
        },
        {
            "type": "response.output_text.done",
            "sequence_number": 4,
            "output_index": 0,
            "item_id": "msg_1",
            "content_index": 0,
            "text": text,
            "logprobs": [],
        },
        {"type": "response.output_item.done", "sequence_number": 5, "output_index": 0, "item": message},
        {"type": "response.completed", "sequence_number": 6, "response": done},
    ]
    return b"".join(f"event: {event['type']}\ndata: {json.dumps(event)}\n\n".encode() for event in events)


CONTEXT: Dict[str, Any] = {
    "run_id": "run-test",
    "system_prompt": "You are a test agent.",
    "task": {"description": "Say hello."},
    "tools": [],
}


async def test_a_request_on_the_plan_streams_without_storing_and_costs_nothing(monkeypatch):
    _connect()
    seen: List[httpx2.Request] = []

    def answer(request: httpx2.Request) -> httpx2.Response:
        seen.append(request)
        return httpx2.Response(
            200,
            headers={
                "content-type": "text/event-stream",
                "x-codex-primary-used-percent": "37.5",
                "x-codex-primary-window-minutes": "300",
                "x-codex-primary-reset-after-seconds": "4200",
            },
            content=_stream("Hello."),
        )

    adapter = PydanticAIAdapter.for_provider("chatgpt", "gpt-test")
    adapter._model = chatgpt_api_model(adapter, answer)
    adapter._model_client = adapter._client

    result = await adapter.generate(CONTEXT)

    assert result["output"] == "Hello."
    assert result["usage"]["model"] == "chatgpt:gpt-test"
    assert result["usage"]["cost"] == 0 and result["usage"]["estimated"] is False

    [request] = seen
    body = json.loads(request.content)
    assert str(request.url) == "https://api.openai.com/v1/responses"
    assert request.headers["authorization"].startswith("Bearer ey")
    assert body["stream"] is True and body["store"] is False
    for refused in ("temperature", "top_p", "max_output_tokens", "previous_response_id", "prompt_cache_retention"):
        assert refused not in body
    assert not any(item.get("role") == "system" for item in body["input"] if isinstance(item, dict))

    # The usage window the answer reported is shown; no limit is.
    status = chatgpt_plan.status()
    assert status["limit"] is None
    assert status["windows"] == [
        {"name": "primary", "used_percent": 37.5, "window_minutes": 300, "resets_in_seconds": 4200}
    ]


def chatgpt_api_model(adapter: PydanticAIAdapter, answer: Any) -> Any:
    from pydantic_ai.models.openai import OpenAIResponsesModel

    return OpenAIResponsesModel(
        adapter.model_name, provider=chatgpt_plan.provider(transport=httpx2.MockTransport(answer))
    )


async def test_a_reached_limit_is_remembered_and_the_error_moves_the_chain_on(monkeypatch):
    _connect()

    def answer(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(
            429,
            json={
                "error": {
                    "message": "You reached your ChatGPT plan's usage limit.",
                    "type": "usage_limit",
                    "code": "subscription_sharing_usage_limit_exceeded",
                }
            },
        )

    adapter = PydanticAIAdapter.for_provider("chatgpt", "gpt-test")
    adapter._model = chatgpt_api_model(adapter, answer)
    adapter._model_client = adapter._client

    with pytest.raises(Exception):  # noqa: B017 - any failure counts: the model is broken on purpose
        await adapter.generate(CONTEXT)

    limit = chatgpt_plan.status()["limit"]
    assert limit["kind"] == "limit" and limit["code"] == "subscription_sharing_usage_limit_exceeded"
    assert chatgpt_plan.status()["usage_page"] == "https://chatgpt.com/settings/usage"

    # A request that goes through clears it.
    chatgpt_plan.note_success()
    assert chatgpt_plan.status()["limit"] is None


async def test_without_a_sign_in_the_plan_is_not_called():
    adapter = PydanticAIAdapter.for_provider("chatgpt", "gpt-test")
    with pytest.raises(chatgpt_plan.NotSignedIn):
        await adapter.generate(CONTEXT)


async def test_the_role_editor_lists_the_plans_models(monkeypatch):
    _connect()

    def answer(request: httpx2.Request) -> httpx2.Response:
        assert str(request.url) == "https://api.openai.com/v1/models"
        return httpx2.Response(
            200,
            json={
                "models": [
                    {"slug": "gpt-b", "display_name": "GPT B", "visibility": "list"},
                    {"slug": "gpt-hidden", "display_name": "Hidden", "visibility": "hide"},
                    {"slug": "gpt-a", "display_name": "GPT A", "visibility": "list"},
                ]
            },
        )

    real = chatgpt_plan.provider
    monkeypatch.setattr(chatgpt_plan, "provider", lambda transport=None: real(httpx2.MockTransport(answer)))

    models = await chatgpt_plan.models()
    assert [model["id"] for model in models] == ["gpt-a", "gpt-b"]
    assert models[0]["name"] == "GPT A"


# PRICE AND CONFIGURATION


def test_the_plan_has_no_price_per_token():
    assert pricing.price_for("chatgpt:gpt-test") == (0.0, 0.0, False)
    assert pricing.compute_cost("chatgpt:gpt-test", 1_000_000, 1_000_000) == (0.0, False)


def test_the_configuration_check_asks_for_the_sign_in_not_a_price(monkeypatch):
    from app.core.settings_service import check_configuration, provider_view

    monkeypatch.setenv("AEHUB_MODEL_ROLES", json.dumps({"architect": ["chatgpt:gpt-test"], "critic": ["local:qwen"]}))
    monkeypatch.setattr(
        "app.core.settings_service.config_value", lambda name, default=None: __import__("os").getenv(name, default)
    )

    codes = {issue.code: issue for issue in check_configuration()}
    assert "chatgpt_signed_out" in codes and codes["chatgpt_signed_out"].severity == "error"
    assert "gpt-test" not in (codes["price_missing"].params.get("models", "") if "price_missing" in codes else "")
    assert provider_view()["chatgpt"] == {"key": False, "needs_key": False}

    _connect()
    codes = {issue.code for issue in check_configuration()}
    assert "chatgpt_signed_out" not in codes
    assert provider_view()["chatgpt"]["key"] is True


def test_in_the_desktop_app_the_sign_in_ends_on_a_page_that_says_to_go_back(api, monkeypatch):
    """
    The desktop app opens OpenAI's page in the system browser, which has no
    ÆHub session: sent back to SETTINGS it would land on the login. It gets
    a page that says to go back to the window instead (ADR-020).
    """
    monkeypatch.setenv("ENVIRONMENT", "desktop")
    owner = _owner(api)
    url = owner.post("/api/models/chatgpt/connect", json={}, headers={"Origin": "http://localhost:3000"}).json()["url"]
    state = parse_qs(urlsplit(url).query)["state"][0]

    back = owner.get("/auth/callback", params={"state": state, "error": "access_denied"}, follow_redirects=False)
    assert back.status_code == 200 and "location" not in back.headers
    assert "Nothing was connected" in back.text and "go back to the ÆHub window" in back.text
    assert chatgpt_plan.signed_in() is False


def test_the_page_that_ends_a_sign_in_is_only_for_the_desktop_app(monkeypatch):
    from app.api.callback_url import desktop_done

    monkeypatch.setenv("ENVIRONMENT", "development")
    assert desktop_done("Google", True) is None

    monkeypatch.setenv("ENVIRONMENT", "desktop")
    page = desktop_done("<Google>", True)
    assert page is not None and page.status_code == 200
    body = bytes(page.body).decode()
    assert "Done: ÆHub is connected." in body and "Fatto: ÆHub è collegato." in body
    # The service's name is escaped, never markup.
    assert "<Google>" not in body and "&lt;Google&gt;" in body
