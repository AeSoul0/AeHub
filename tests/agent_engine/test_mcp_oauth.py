"""
@file tests/agent_engine/test_mcp_oauth.py
@description OAuth sign-in to MCP servers (ADR-086), against a real MCP
server over Streamable HTTP with its own OAuth authorization server (the
MCP SDK's), on this computer.

- a server that wants a sign-in shows "login", not an error, and keeps no tool;
- the owner signs in: dynamic registration, PKCE, the browser sent back to
  ÆHub's callback with the code; then the tools are listed and a call
  carries the token, with no page opened again;
- a run never opens a sign-in page: without tokens it fails with LoginNeeded;
- signing out forgets the tokens and the registration;
- tokens longer than Windows Credential Manager holds are written in parts;
- a connection goes only to https (or this computer), and an authorization
  server on another host only on public addresses;
- the routes: owner only, allowlisted servers only, a fixed token wins,
  an unknown or refused sign-in, the audit.
"""

from __future__ import annotations

import asyncio
import time
from types import SimpleNamespace
from typing import Any, Dict, List, Optional
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from fastapi import HTTPException
from mcp_test_server import Provider, free_port, secure_server_app, serve_mcp

from app.api import mcp_oauth as routes
from app.core.runtime_config import replace_stored
from app.core.security import Principal, RoleEnum
from app.skills import mcp_bridge, mcp_oauth
from app.skills.registry import SkillRegistry

OWNER = Principal(id="owner", role=RoleEnum.ADMIN, workspace_id="workspace-m")
GUEST: Optional[Principal] = Principal(id="guest", role=RoleEnum.USER, workspace_id="workspace-m")
CALLBACK = "http://localhost:8000" + mcp_oauth.CALLBACK_PATH
RETURN_TO = "http://localhost:3000/control-plane/tools"


# AN MCP SERVER WITH ITS OWN AUTHORIZATION SERVER


@pytest.fixture
def secure_server(monkeypatch):

    # Tokens in this process only: no keyring, no vault in tests.
    monkeypatch.setattr("app.core.vault.key_store", lambda: None)
    mcp_oauth._memory.clear()
    mcp_oauth._flows.clear()
    mcp_oauth._providers.clear()

    port = free_port()
    base = f"http://127.0.0.1:{port}"
    provider = Provider()
    server = secure_server_app(base, provider)

    @server.tool()
    def whoami() -> str:
        """Who is calling."""
        return "signed in"

    try:
        with serve_mcp(server.streamable_http_app(), port):
            yield SimpleNamespace(url=f"{base}/mcp", port=port, provider=provider)
    finally:
        mcp_oauth._memory.clear()
        mcp_oauth._flows.clear()
        mcp_oauth._providers.clear()


@pytest.fixture
def registry():
    registry = SkillRegistry()
    registry.register_skill(mcp_bridge.get_skill())
    yield registry
    mcp_bridge.get_skill().load([], {})
    replace_stored({})


def _allow(*urls: str) -> None:
    replace_stored({"AEHUB_MCP_ALLOWED_SERVERS": ",".join(urls)})


async def _browser(page: str) -> Dict[str, str]:
    """The owner approves on the server's page: where it sends the browser back."""
    async with httpx.AsyncClient() as browser:
        answer = await browser.get(page)
    assert answer.status_code in (302, 303, 307), answer.text
    location = answer.headers["location"]
    assert location.startswith(CALLBACK)
    return {key: values[0] for key, values in parse_qs(urlsplit(location).query).items()}


# SIGNING IN, END TO END


async def test_a_server_that_wants_a_sign_in_is_signed_in_once(secure_server, registry):
    _allow(secure_server.url)

    status = await mcp_bridge.refresh_mcp_servers(registry)
    assert (status[0]["state"], status[0]["tools"], status[0]["signed_in"]) == ("login", [], False)

    page = await mcp_oauth.start(secure_server.url, CALLBACK, RETURN_TO, "owner", "workspace-m")
    assert page is not None
    query = parse_qs(urlsplit(page).query)
    assert query["code_challenge_method"] == ["S256"] and query["redirect_uri"] == [CALLBACK]

    back = await _browser(page)
    flow = await mcp_oauth.finish(back["state"], back["code"], back.get("iss"))
    assert (flow.server_url, flow.return_to, flow.owner_id) == (secure_server.url, RETURN_TO, "owner")
    assert mcp_oauth.signed_in(secure_server.url)
    # The same state cannot be used twice.
    with pytest.raises(mcp_oauth.OAuthFailed):
        await mcp_oauth.finish(back["state"], back["code"])

    status = await mcp_bridge.refresh_mcp_servers(registry)
    assert status[0]["state"] == "connected" and status[0]["signed_in"] is True
    whoami = registry.get_tool(f"mcp_local{secure_server.port}_whoami")
    assert await whoami() == "signed in"
    # Calls and refreshes used the kept tokens: one sign-in page, ever.
    assert secure_server.provider.sign_ins == 1


async def _signed_in_tool(secure_server, registry):
    _allow(secure_server.url)
    await mcp_bridge.refresh_mcp_servers(registry)
    page = await mcp_oauth.start(secure_server.url, CALLBACK, RETURN_TO)
    back = await _browser(page)
    await mcp_oauth.finish(back["state"], back["code"])
    await mcp_bridge.refresh_mcp_servers(registry)
    return registry.get_tool(f"mcp_local{secure_server.port}_whoami")


async def test_a_run_never_opens_a_sign_in_page(secure_server, registry):
    whoami = await _signed_in_tool(secure_server, registry)

    # The server forgets every token: the kept ones no longer work, and the
    # refresh token is gone too. A call must fail, not wait on a page.
    secure_server.provider.access.clear()
    secure_server.provider.refresh.clear()
    with pytest.raises(BaseException) as failed:
        await asyncio.wait_for(whoami(), timeout=20)
    assert mcp_oauth.needs_login(failed.value) or "401" in repr(failed.value) or "LoginNeeded" in repr(failed.value)
    assert secure_server.provider.sign_ins == 1


async def test_concurrent_calls_renew_the_token_once(secure_server, registry):
    """
    ADR-088: every connection to a server shares one provider, and the SDK
    renews under its lock. Two calls that both find the token expired spend
    the rotating refresh token once; the second uses the new token.
    """
    whoami = await _signed_in_tool(secure_server, registry)
    assert await whoami() == "signed in"

    shared = mcp_oauth.provider(secure_server.url)
    assert shared is not None and shared is mcp_oauth.provider(secure_server.url)

    renewals: List[str] = []
    exchange = secure_server.provider.exchange_refresh_token

    async def counting(client: Any, refresh_token: Any, scopes: List[str]) -> Any:
        renewals.append(refresh_token.token)
        await asyncio.sleep(0.2)  # a slow token endpoint widens the race
        return await exchange(client, refresh_token, scopes)

    secure_server.provider.exchange_refresh_token = counting
    before = mcp_oauth._document(secure_server.url)["tokens"]["refresh_token"]
    shared.context.token_expiry_time = time.time() - 1

    assert await asyncio.gather(whoami(), whoami()) == ["signed in", "signed in"]

    assert renewals == [before]
    after = mcp_oauth._document(secure_server.url)["tokens"]["refresh_token"]
    assert after != before and after in secure_server.provider.refresh
    assert secure_server.provider.sign_ins == 1


async def test_a_new_sign_in_or_a_sign_out_drops_the_shared_provider(secure_server, registry):
    _allow(secure_server.url)
    await mcp_bridge.refresh_mcp_servers(registry)
    page = await mcp_oauth.start(secure_server.url, CALLBACK, RETURN_TO)
    back = await _browser(page)
    # A provider that read the tokens of an earlier sign-in...
    stale = object()
    mcp_oauth._providers[(mcp_oauth._normalized(secure_server.url), 0)] = stale  # type: ignore[assignment]
    await mcp_oauth.finish(back["state"], back["code"])
    # ...is dropped when the new tokens arrive: the next connection reads them.
    assert stale not in mcp_oauth._providers.values()
    fresh = mcp_oauth.provider(secure_server.url)
    assert fresh is not None and fresh is not stale

    mcp_oauth.forget(secure_server.url)
    assert mcp_oauth.provider(secure_server.url) is None
    assert not mcp_oauth._providers


async def test_signing_out_forgets_the_tokens(secure_server, registry):
    _allow(secure_server.url)
    page = await mcp_oauth.start(secure_server.url, CALLBACK, RETURN_TO)
    back = await _browser(page)
    await mcp_oauth.finish(back["state"], back["code"])
    assert mcp_oauth.signed_in(secure_server.url)

    mcp_oauth.forget(secure_server.url)

    assert not mcp_oauth.signed_in(secure_server.url)
    assert mcp_oauth._memory == {}
    status = await mcp_bridge.refresh_mcp_servers(registry)
    assert status[0]["state"] == "login"


async def test_a_refused_sign_in_ends_its_flow(secure_server):
    page = await mcp_oauth.start(secure_server.url, CALLBACK, RETURN_TO)
    state = parse_qs(urlsplit(page).query)["state"][0]

    flow = mcp_oauth.refuse(state)

    assert flow is not None and mcp_oauth.flow_of(state) is None and flow.task is not None
    # The waiting connection ends: cancelled, not left behind.
    with pytest.raises(BaseException):  # noqa: B017 - the task is cancelled, which is a BaseException
        await asyncio.wait_for(flow.task, timeout=10)
    assert flow.task.done()
    assert not mcp_oauth.signed_in(secure_server.url)


# STORAGE AND LIMITS


class Keyring:
    """Like Windows Credential Manager: at most 1280 characters a value."""

    def __init__(self) -> None:
        self.values: Dict[str, str] = {}

    def get(self, key: str) -> Optional[str]:
        return self.values.get(key)

    def set(self, key: str, value: str) -> None:
        assert len(value) <= 1280, "too long for Windows Credential Manager"
        self.values[key] = value

    def delete(self, key: str) -> None:
        self.values.pop(key, None)


def test_long_tokens_are_written_in_parts(monkeypatch):
    store = Keyring()
    monkeypatch.setattr("app.core.vault.key_store", lambda: store)
    url = "https://mcp.example.com/mcp"
    name = mcp_oauth.secret_name(url)

    mcp_oauth._save(url, {"tokens": {"access_token": "a" * 3500, "token_type": "Bearer"}})
    assert store.values[name] == "parts:4"
    assert mcp_oauth._document(url)["tokens"]["access_token"] == "a" * 3500
    assert mcp_oauth.signed_in(url)

    # Shorter again: the parts left over go.
    mcp_oauth._save(url, {"tokens": {"access_token": "b", "token_type": "Bearer"}})
    assert set(store.values) == {name}
    assert mcp_oauth._document(url)["tokens"]["access_token"] == "b"

    mcp_oauth.forget(url)
    assert store.values == {}
    assert mcp_oauth.storage_place() == "keyring"


def test_unreadable_tokens_mean_signed_out(monkeypatch):
    store = Keyring()
    monkeypatch.setattr("app.core.vault.key_store", lambda: store)
    url = "https://mcp.example.com/mcp"
    store.values[mcp_oauth.secret_name(url)] = "{not json"

    assert mcp_oauth.signed_in(url) is False
    assert mcp_oauth.provider(url) is None


def test_a_connection_goes_only_where_it_may(monkeypatch):
    from app.core.ssrf_protector import SSRFProtector

    server = "https://mcp.example.com/mcp"
    mcp_bridge._check_host("http://127.0.0.1:9000/mcp", "http://localhost:9000/authorize")

    with pytest.raises(PermissionError):
        mcp_bridge._check_host(server, "http://auth.example.com/token")

    def private(host: str) -> str:
        from app.core.ssrf_protector import SSRFError

        raise SSRFError(f"{host} resolves to 10.0.0.5")

    monkeypatch.setattr(SSRFProtector, "resolve_and_validate", staticmethod(private))
    with pytest.raises(PermissionError, match="not a public address"):
        mcp_bridge._check_host(server, "https://auth.internal.example/token")

    monkeypatch.setattr(SSRFProtector, "resolve_and_validate", staticmethod(lambda host: "93.184.216.34"))
    mcp_bridge._check_host(server, "https://auth.example.com/token")
    # The server's own host is checked like any other (ADR-088).
    mcp_bridge._check_host(server, "https://mcp.example.com/token")


def test_needs_login_reads_the_whole_chain():
    unauthorized = RuntimeError("HTTP error")
    unauthorized.response = SimpleNamespace(status_code=401)  # type: ignore[attr-defined]
    wrapped = RuntimeError("wrapped")
    wrapped.__cause__ = unauthorized

    assert mcp_oauth.needs_login(wrapped)
    assert mcp_oauth.needs_login(mcp_oauth.LoginNeeded("https://x/mcp"))
    assert mcp_oauth.needs_login(BaseExceptionGroup("group", [ValueError("x"), mcp_oauth.LoginNeeded("https://x/mcp")]))
    assert not mcp_oauth.needs_login(RuntimeError("500 Internal Server Error"))


# THE ROUTES


def _request(origin: str = "http://localhost:3000") -> Any:
    return SimpleNamespace(
        headers={"host": "localhost:8000", "origin": origin},
        url=SimpleNamespace(scheme="http", netloc="localhost:8000"),
    )


@pytest.fixture
def audit(monkeypatch) -> List[str]:
    entries: List[str] = []
    monkeypatch.setattr(
        routes, "_audit", lambda owner, workspace, action, server: entries.append(f"{owner}:{action}:{server}")
    )
    monkeypatch.setenv("AEHUB_ALLOWED_HOSTS", "localhost:8000,localhost")
    monkeypatch.setenv("AEHUB_ALLOWED_ORIGINS", "http://localhost:3000")
    return entries


async def test_the_routes(secure_server, registry, audit, monkeypatch):
    _allow(secure_server.url)
    body = routes.McpSignInRequest(url=secure_server.url)

    if GUEST is not None:
        with pytest.raises(HTTPException) as refused:
            await routes.mcp_sign_in(body, _request(), principal=GUEST)
        assert refused.value.status_code == 403

    with pytest.raises(HTTPException) as unknown:
        await routes.mcp_sign_in(
            routes.McpSignInRequest(url="https://other.example.com/mcp"), _request(), principal=OWNER
        )
    assert unknown.value.status_code == 404

    with pytest.raises(HTTPException) as foreign:
        await routes.mcp_sign_in(body, _request("https://evil.example.com"), principal=OWNER)
    assert foreign.value.status_code == 403

    started = await routes.mcp_sign_in(body, _request(), principal=OWNER)
    assert started["signed_in"] is False and started["url"]
    back = await _browser(started["url"])

    answer = await routes.mcp_sign_in_callback(
        state=back["state"], code=back["code"], error="", iss=back.get("iss", "")
    )
    assert answer.status_code == 303
    assert answer.headers["location"] == RETURN_TO + "?mcp=signed_in"
    assert audit == [f"owner:sign_in:{secure_server.url}"]
    assert mcp_bridge.get_skill().status()[0]["state"] == "connected"

    expired = await routes.mcp_sign_in_callback(state=back["state"], code=back["code"], error="", iss="")
    assert expired.status_code == 400

    signed_out = await routes.mcp_sign_out(url=secure_server.url, principal=OWNER)
    assert signed_out == {"signed_out": True}
    assert audit[-1] == f"owner:sign_out:{secure_server.url}"
    assert not mcp_oauth.signed_in(secure_server.url)

    # A refusal on the server's page goes back to the Tools page and keeps nothing.
    started = await routes.mcp_sign_in(body, _request(), principal=OWNER)
    state = parse_qs(urlsplit(started["url"]).query)["state"][0]
    refused_answer = await routes.mcp_sign_in_callback(state=state, code="", error="access_denied", iss="")
    assert refused_answer.headers["location"] == RETURN_TO + "?mcp=refused"

    # A fixed token for the host wins over a sign-in.
    monkeypatch.setenv("AEHUB_MCP_TOKENS", f"127.0.0.1:{secure_server.port}=fixed")
    with pytest.raises(HTTPException) as fixed:
        await routes.mcp_sign_in(body, _request(), principal=OWNER)
    assert fixed.value.status_code == 409
