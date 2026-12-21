"""
@file tests/desktop/test_desktop_mcp_connect.py
@description "Connect" an MCP service in the desktop app (ADR-097), on the
system it runs on (Windows and Linux), at the edges.

Against a real MCP server over Streamable HTTP with its own OAuth
authorization server, on this computer, and the routes of the Tools page,
as the desktop app runs them (ENVIRONMENT=desktop: the sign-in opens in the
system browser, which ends on a page that says to go back to the window):

- Connect: the server joins the allowlist, the owner signs in on the
  service's site, the model gets its tools, at high risk;
- a login refused on the site, closed without an answer, or never finished:
  nothing is kept, and a server "Connect" added leaves the allowlist; one
  that was already there stays;
- no browser opened: the link works when opened by hand later, and pressing
  Connect again replaces the old link;
- the access token expired while ÆHub was closed: renewed silently, no
  new sign-in; the sign-in revoked on the service: "Reconnect", which works;
- Google-style services that register no client: the owner's client, pasted
  once, kept in the key store, with offline access asked;
- the key store of this system: Windows Credential Manager's 1280 characters
  (a fake that refuses longer, and the real one on Windows), no key store
  (Docker without a vault): said on the page;
- Disconnect, the owner only, pages of ÆHub only, the audit.
"""

from __future__ import annotations

import asyncio
import json
import sys
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict, Iterator, List, Optional
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from fastapi import HTTPException
from mcp_auth_server import PRE_REGISTERED_ID, PRE_REGISTERED_SECRET, mcp_server

from app.api import mcp_connect as connect
from app.api import mcp_oauth as oauth_routes
from app.core import split_secret
from app.core.runtime_config import replace_stored, stored_values
from app.core.security import Principal, RoleEnum
from app.skills import mcp_bridge, mcp_catalog, mcp_oauth
from app.skills.base import RiskLevel
from app.skills.registry import SkillRegistry

OWNER = Principal(id="owner", role=RoleEnum.ADMIN, workspace_id="desk")
GUEST = Principal(id="guest", role=RoleEnum.USER, workspace_id="desk")
HOST = "127.0.0.1:43117"
ORIGIN = f"http://{HOST}"
CALLBACK = ORIGIN + mcp_oauth.CALLBACK_PATH


# THE DESKTOP APP AROUND THE ROUTES


class Keyring:
    """A key store of this system. `limit`: Windows Credential Manager holds 1280 characters a value."""

    name = "keyring"

    def __init__(self, limit: Optional[int] = None) -> None:
        self.values: Dict[str, str] = {}
        self.limit = limit

    def get(self, key: str) -> Optional[str]:
        return self.values.get(key)

    def set(self, key: str, value: str) -> None:
        if self.limit is not None and len(value) > self.limit:
            raise OSError("The stub received bad data (Credential Manager: value too long).")
        self.values[key] = value

    def delete(self, key: str) -> None:
        self.values.pop(key, None)


WINDOWS_LIMIT = 1280


@pytest.fixture
def desktop(monkeypatch) -> Iterator[SimpleNamespace]:
    """The desktop app: its key store, its allowlist (saved as a setting, audited), the MCP skill."""
    store = Keyring(limit=WINDOWS_LIMIT if sys.platform == "win32" else None)
    monkeypatch.setattr("app.core.vault.key_store", lambda: store)
    monkeypatch.setenv("ENVIRONMENT", "desktop")
    monkeypatch.setenv("AEHUB_ALLOWED_HOSTS", f"{HOST},127.0.0.1")
    monkeypatch.setenv("AEHUB_ALLOWED_ORIGINS", ORIGIN)
    monkeypatch.delenv("AEHUB_MCP_TOKENS", raising=False)
    monkeypatch.delenv("AEHUB_MCP_REDIRECT_URI", raising=False)
    monkeypatch.delenv("GOOGLE_CLIENT_ID", raising=False)
    monkeypatch.delenv("GOOGLE_CLIENT_SECRET", raising=False)

    audit: List[str] = []
    saved: List[str] = []

    def store_allowlist(value: str, principal_id: str, workspace_id: str) -> None:
        from app.core.settings_service import validate_changes

        # Validated like PUT /api/settings, then stored.
        validate_changes({"AEHUB_MCP_ALLOWED_SERVERS": value or None})
        values = stored_values()
        if value:
            values["AEHUB_MCP_ALLOWED_SERVERS"] = value
        else:
            values.pop("AEHUB_MCP_ALLOWED_SERVERS", None)
        replace_stored(values)
        saved.append(value)
        audit.append(f"{principal_id}:settings.update")

    monkeypatch.setattr(connect, "_store_allowlist", store_allowlist)
    monkeypatch.setattr(
        oauth_routes, "_audit", lambda owner, workspace, action, server: audit.append(f"{owner}:{action}:{server}")
    )

    for reset in (mcp_oauth._flows, mcp_oauth._providers, split_secret._memory):
        reset.clear()
    registry = SkillRegistry()
    registry.register_skill(mcp_bridge.get_skill())
    replace_stored({})

    yield SimpleNamespace(store=store, audit=audit, saved=saved, registry=registry)

    for flow in list(mcp_oauth._flows.values()):
        if flow.task is not None:
            flow.task.cancel()
    for reset in (mcp_oauth._flows, mcp_oauth._providers, split_secret._memory):
        reset.clear()
    mcp_bridge.get_skill().load([], {})
    replace_stored({})


def _request(origin: str = ORIGIN) -> Any:
    return SimpleNamespace(headers={"host": HOST, "origin": origin}, url=SimpleNamespace(scheme="http", netloc=HOST))


def _catalog(monkeypatch, url: str, client: str = "") -> str:
    """The test server as a catalog service."""
    entry = mcp_catalog.Service("testservice", "Test service", url, client)
    monkeypatch.setattr(mcp_catalog, "CATALOG", (entry,))
    monkeypatch.setattr(mcp_catalog, "_BY_ID", {entry.id: entry})
    return entry.id


async def _connect(
    service: str = "", url: str = "", origin: str = ORIGIN, principal: Principal = OWNER
) -> Dict[str, Any]:
    body = connect.McpConnectRequest(id=service, url=url, origin=origin)
    return await connect.connect_service(body, _request(origin), principal=principal)


async def _browser(page: str) -> Dict[str, str]:
    """The system browser: the owner approves on the service's site, which sends it back to ÆHub."""
    async with httpx.AsyncClient() as browser:
        answer = await browser.get(page)
    assert answer.status_code in (302, 303, 307), answer.text
    location = answer.headers["location"]
    assert location.startswith(CALLBACK)
    return {key: values[0] for key, values in parse_qs(urlsplit(location).query).items()}


async def _come_back(back: Dict[str, str]) -> Any:
    return await oauth_routes.mcp_sign_in_callback(
        state=back["state"], code=back["code"], error="", iss=back.get("iss", "")
    )


def _service(url: str) -> Dict[str, Any]:
    key = mcp_bridge._normalize_server_url(url)
    return next(
        entry
        for entry in connect.services(CALLBACK)["services"]
        if mcp_bridge._normalize_server_url(entry["url"]) == key
    )


def _allowlist() -> List[str]:
    return mcp_bridge.configured_mcp_servers()


async def _cleanups() -> None:
    if connect._cleanups:
        await asyncio.gather(*list(connect._cleanups), return_exceptions=True)


def _state(url: str) -> str:
    return parse_qs(urlsplit(url).query)["state"][0]


# CONNECT


async def test_connect_signs_in_on_the_site_and_the_model_gets_the_tools(desktop, monkeypatch):
    with mcp_server() as server:
        service = _catalog(monkeypatch, server.url)
        assert _service(server.url)["status"] == "off"

        started = await _connect(service)
        assert started["sign_in"] and started["status"] == "pending"
        assert _allowlist() == [server.url]
        assert _service(server.url)["status"] == "pending"
        # The desktop app registers as a native app (loopback return address).
        registered = next(iter(server.provider.clients.values()))
        assert registered.application_type == "native"

        page = await _come_back(await _browser(started["sign_in"]))
        # The system browser is told to go back to the window.
        assert page.status_code == 200 and "ÆHub" in page.body.decode()

        listed = _service(server.url)
        assert listed["status"] == "connected" and listed["tools"] == 1
        assert listed["signed_in"] and listed["renews"] and listed["signed_in_at"]
        assert listed["expires_at"] is None
        # The tokens live in the key store only.
        assert any(name.startswith(mcp_oauth.SECRET_PREFIX) for name in desktop.store.values)
        assert "settings.update" in desktop.audit[0] and desktop.audit[-1] == f"owner:sign_in:{server.url}"

        # The model sees the tool, and every call asks for approval.
        metadata = mcp_bridge.get_skill().get_tool_metadata()
        assert len(metadata) == 1
        assert next(iter(metadata.values())).risk_level == RiskLevel.HIGH
        assert server.provider.sign_ins == 1


async def test_a_server_open_to_all_connects_without_a_sign_in(desktop):
    import socket
    import threading

    import uvicorn
    from mcp.server.mcpserver import MCPServer

    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    open_server = MCPServer("open")

    @open_server.tool()
    def search() -> str:
        """Search."""
        return "ok"

    runner = uvicorn.Server(
        uvicorn.Config(open_server.streamable_http_app(), host="127.0.0.1", port=port, log_level="warning")
    )
    thread = threading.Thread(target=runner.run, daemon=True)
    thread.start()
    while not runner.started:
        time.sleep(0.05)
    try:
        url = f"http://127.0.0.1:{port}/mcp"
        started = await _connect(url=url)
        assert started["sign_in"] is None and started["status"] == "connected"
        assert _service(url)["id"] is None and _service(url)["tools"] == 1
    finally:
        runner.should_exit = True
        thread.join(timeout=10)


# THE LOGIN THAT DOES NOT END WELL


async def test_a_login_refused_on_the_site_leaves_nothing(desktop, monkeypatch):
    with mcp_server() as server:
        service = _catalog(monkeypatch, server.url)
        started = await _connect(service)
        assert _allowlist() == [server.url]

        page = await oauth_routes.mcp_sign_in_callback(
            state=_state(started["sign_in"]), code="", error="access_denied", iss=""
        )
        await _cleanups()
        assert page.status_code == 200 and "Non è stato collegato nulla" in page.body.decode()
        assert _allowlist() == []
        assert _service(server.url)["status"] == "off"
        assert not mcp_oauth.signed_in(server.url)
        assert not mcp_bridge.get_skill().get_tool_metadata()


async def test_a_login_closed_without_an_answer_can_be_cancelled(desktop, monkeypatch):
    with mcp_server() as server:
        service = _catalog(monkeypatch, server.url)
        started = await _connect(service)

        assert await connect.cancel_service(connect.McpServiceRequest(url=server.url), principal=OWNER) == {
            "cancelled": True
        }
        assert _allowlist() == [] and _service(server.url)["status"] == "off"
        # The old page no longer works.
        assert (
            await oauth_routes.mcp_sign_in_callback(state=_state(started["sign_in"]), code="x", error="", iss="")
        ).status_code == 400
        assert await connect.cancel_service(connect.McpServiceRequest(url=server.url), principal=OWNER) == {
            "cancelled": False
        }


async def test_a_login_never_finished_expires_and_leaves_nothing(desktop, monkeypatch):
    with mcp_server() as server:
        now = 100.0
        monkeypatch.setattr(mcp_oauth, "time", SimpleNamespace(monotonic=lambda: now, time=time.time))
        service = _catalog(monkeypatch, server.url)
        await _connect(service)
        assert _service(server.url)["status"] == "pending"

        # The sign-in expires at the deadline, even when both clock reads land on the same tick.
        now += mcp_oauth.FLOW_SECONDS
        assert _service(server.url)["status"] != "pending"
        await _cleanups()
        assert _allowlist() == []
        assert _service(server.url)["status"] == "off"


async def test_cancelling_a_server_already_allowed_keeps_it(desktop, monkeypatch):
    with mcp_server() as server:
        service = _catalog(monkeypatch, server.url)
        replace_stored({"AEHUB_MCP_ALLOWED_SERVERS": server.url})
        await _connect(service)
        await connect.cancel_service(connect.McpServiceRequest(url=server.url), principal=OWNER)
        await _cleanups()
        assert _allowlist() == [server.url]


async def test_a_sign_in_that_does_not_start_leaves_nothing(desktop):
    # Nothing answers there: the sign-in cannot start.
    url = "http://127.0.0.1:9/mcp"
    with pytest.raises(HTTPException) as failed:
        await _connect(url=url)
    assert failed.value.status_code == 502
    assert _allowlist() == []


# NO BROWSER


async def test_without_a_browser_the_link_works_later_and_a_new_one_replaces_it(desktop, monkeypatch):
    with mcp_server() as server:
        service = _catalog(monkeypatch, server.url)
        # The system browser did not open (no default browser, or it failed):
        # the owner presses Connect again.
        first = await _connect(service)
        second = await _connect(service)
        assert _state(first["sign_in"]) != _state(second["sign_in"])
        assert _allowlist() == [server.url]

        # The first link no longer works; the second, copied and opened by
        # hand minutes later, does.
        expired = await oauth_routes.mcp_sign_in_callback(state=_state(first["sign_in"]), code="x", error="", iss="")
        assert expired.status_code == 400
        await _come_back(await _browser(second["sign_in"]))
        assert _service(server.url)["status"] == "connected"
        # The clean-up of the first press did not run: the server stays.
        await _cleanups()
        assert _allowlist() == [server.url]


async def test_a_second_press_keeps_the_clean_up_of_the_first(desktop, monkeypatch):
    with mcp_server() as server:
        service = _catalog(monkeypatch, server.url)
        await _connect(service)  # added the server
        second = await _connect(service)  # it was already there
        await oauth_routes.mcp_sign_in_callback(state=_state(second["sign_in"]), code="", error="access_denied", iss="")
        await _cleanups()
        assert _allowlist() == []


# EXPIRED AND REVOKED


async def _signed_in(monkeypatch, server: Any) -> None:
    started = await _connect(_catalog(monkeypatch, server.url))
    await _come_back(await _browser(started["sign_in"]))
    assert _service(server.url)["status"] == "connected"


def _restart() -> None:
    """ÆHub closed and opened again: the providers in memory are gone, the key store stays."""
    mcp_oauth._providers.clear()


async def test_an_access_token_that_expired_while_closed_is_renewed_silently(desktop, monkeypatch):
    with mcp_server() as server:
        await _signed_in(monkeypatch, server)
        # A day later: the access token is dead, the refresh token is not.
        server.provider.expire_access()
        name = mcp_oauth.secret_name(server.url)
        document = json.loads(split_secret.read_secret(name) or "{}")
        document["expires_at"] = time.time() - 86400
        split_secret.write_secret(name, json.dumps(document))
        _restart()

        await mcp_bridge.refresh_mcp_servers()
        assert _service(server.url)["status"] == "connected"
        assert server.provider.renewals == 1 and server.provider.sign_ins == 1


async def test_tokens_kept_without_an_expiry_are_renewed_once(desktop, monkeypatch):
    with mcp_server() as server:
        await _signed_in(monkeypatch, server)
        server.provider.expire_access()
        name = mcp_oauth.secret_name(server.url)
        document = json.loads(split_secret.read_secret(name) or "{}")
        document.pop("expires_at")  # kept by 1.0.2
        split_secret.write_secret(name, json.dumps(document))
        _restart()

        await mcp_bridge.refresh_mcp_servers()
        assert _service(server.url)["status"] == "connected"
        assert server.provider.renewals == 1


async def test_a_revoked_sign_in_asks_to_reconnect_and_reconnecting_works(desktop, monkeypatch):
    with mcp_server() as server:
        await _signed_in(monkeypatch, server)
        server.provider.revoke_all()
        _restart()

        await mcp_bridge.refresh_mcp_servers()
        listed = _service(server.url)
        assert listed["status"] == "expired"
        assert not mcp_bridge.get_skill().get_tool_metadata()

        # "Reconnect": the same button, no second allowlist entry.
        again = await _connect(url=server.url)
        await _come_back(await _browser(again["sign_in"]))
        assert _service(server.url)["status"] == "connected"
        assert _allowlist() == [server.url]
        assert server.provider.sign_ins == 2


async def test_a_sign_in_without_renewal_shows_when_it_ends(desktop, monkeypatch):
    with mcp_server() as server:
        await _signed_in(monkeypatch, server)
        name = mcp_oauth.secret_name(server.url)
        document = json.loads(split_secret.read_secret(name) or "{}")
        document["tokens"].pop("refresh_token")
        split_secret.write_secret(name, json.dumps(document))
        listed = _service(server.url)
        assert not listed["renews"] and listed["expires_at"] == pytest.approx(time.time() + 3600, abs=60)


# GOOGLE: A CLIENT REGISTERED BEFOREHAND


async def test_a_google_style_service_uses_the_owners_client(desktop, monkeypatch):
    with mcp_server(pre_registered_redirect=CALLBACK) as server:
        service = _catalog(monkeypatch, server.url, client=mcp_catalog.GOOGLE)
        listed = connect.services(CALLBACK)
        assert listed["google_client"] == "none"
        assert "clientType=desktop" in listed["google_setup"]

        # No client yet: the page shows the guide, nothing changes.
        with pytest.raises(HTTPException) as missing:
            await _connect(service)
        assert missing.value.status_code == 428
        assert _allowlist() == []

        with pytest.raises(HTTPException) as wrong:
            await connect.set_google_client(
                connect.McpGoogleClientRequest(client_id="not-a-client", client_secret="s"), principal=OWNER
            )
        assert wrong.value.status_code == 422
        with pytest.raises(HTTPException) as guest:
            await connect.set_google_client(
                connect.McpGoogleClientRequest(client_id=PRE_REGISTERED_ID, client_secret="s"), principal=GUEST
            )
        assert guest.value.status_code == 403

        kept = await connect.set_google_client(
            connect.McpGoogleClientRequest(client_id=PRE_REGISTERED_ID, client_secret=PRE_REGISTERED_SECRET),
            principal=OWNER,
        )
        assert kept == {"google_client": "stored"}
        # In the key store, never in the audit.
        assert PRE_REGISTERED_SECRET in (split_secret.read_secret(mcp_catalog.GOOGLE_CLIENT_SECRET_NAME) or "")
        assert not any(PRE_REGISTERED_SECRET in entry for entry in desktop.audit)

        started = await _connect(service)
        query = parse_qs(urlsplit(started["sign_in"]).query)
        assert query["client_id"] == [PRE_REGISTERED_ID]
        assert query["access_type"] == ["offline"] and query["prompt"] == ["consent"]
        await _come_back(await _browser(started["sign_in"]))
        assert _service(server.url)["status"] == "connected"
        # Nothing was registered: the owner's client was used.
        assert server.provider.registrations == 0

        assert await connect.forget_google_client(principal=OWNER) == {"google_client": "none"}


async def test_the_google_keys_of_the_google_card_serve_too(desktop, monkeypatch):
    monkeypatch.setenv("GOOGLE_CLIENT_ID", PRE_REGISTERED_ID)
    monkeypatch.setenv("GOOGLE_CLIENT_SECRET", PRE_REGISTERED_SECRET)
    assert mcp_catalog.google_client_source() == "keys"
    assert mcp_catalog.google_client() == (PRE_REGISTERED_ID, PRE_REGISTERED_SECRET)


def test_the_google_services_are_in_the_catalog():
    google = [entry for entry in mcp_catalog.CATALOG if entry.client == mcp_catalog.GOOGLE]
    assert {entry.id for entry in google} >= {"gmail", "google-drive", "google-calendar"}
    # The endpoint for clients without form elicitation.
    assert all(entry.url.endswith("/mcp/v1self") for entry in google)
    assert all(entry.url.startswith("https://") for entry in mcp_catalog.CATALOG)
    assert len({entry.id for entry in mcp_catalog.CATALOG}) == len(mcp_catalog.CATALOG)


# THE KEY STORE OF THIS SYSTEM


async def test_tokens_longer_than_windows_credential_manager_holds(desktop, monkeypatch):
    store = Keyring(limit=WINDOWS_LIMIT)
    monkeypatch.setattr("app.core.vault.key_store", lambda: store)
    with mcp_server() as server:
        server.provider.lifetime = 3600
        await _signed_in(monkeypatch, server)
        # A long token, as hosted services give: kept in parts.
        mcp_oauth._save(server.url, {**mcp_oauth._document(server.url), "padding": "x" * 4000})
        assert store.values[mcp_oauth.secret_name(server.url)].startswith("parts:")
        assert all(len(value) <= WINDOWS_LIMIT for value in store.values.values())
        assert _service(server.url)["signed_in"]


def _real_store() -> Any:
    import importlib.util

    script = Path(__file__).resolve().parents[2] / "scripts" / "aehub.py"
    spec = importlib.util.spec_from_file_location("aehub_launcher_mcp_test", script)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    try:
        return module.open_store()
    except Exception as exc:  # noqa: BLE001 - no key store on this system: said in the skip
        pytest.skip(f"No key store on this system: {exc}")


async def test_the_sign_in_in_this_systems_real_key_store(desktop, monkeypatch):
    """Windows Credential Manager on Windows; the Secret Service on Linux, when there is one."""
    store = _real_store()
    monkeypatch.setattr("app.core.vault.key_store", lambda: store)
    with mcp_server() as server:
        try:
            await _signed_in(monkeypatch, server)
            mcp_oauth._save(server.url, {**mcp_oauth._document(server.url), "padding": "x" * 3000})
            _restart()
            assert mcp_oauth.signed_in(server.url)
            await mcp_bridge.refresh_mcp_servers()
            assert _service(server.url)["status"] == "connected"
        finally:
            mcp_oauth.forget(server.url)
        assert store.get(mcp_oauth.secret_name(server.url)) in (None, "")


async def test_without_a_key_store_the_page_says_the_sign_in_will_not_last(desktop, monkeypatch):
    # Docker without a vault, or a browser install: memory only.
    monkeypatch.setattr("app.core.vault.key_store", lambda: None)
    assert connect.services(CALLBACK)["storage"] == "memory"


# DISCONNECT, WHO AND FROM WHERE


async def test_disconnect_forgets_the_tokens_and_the_server(desktop, monkeypatch):
    with mcp_server() as server:
        await _signed_in(monkeypatch, server)
        assert await connect.disconnect_service(url=server.url, principal=OWNER) == {"disconnected": True}
        assert not mcp_oauth.signed_in(server.url)
        assert _allowlist() == []
        assert not any(
            name.startswith(mcp_oauth.SECRET_PREFIX) and value for name, value in desktop.store.values.items()
        )
        assert f"owner:sign_out:{server.url}" in desktop.audit
        assert not mcp_bridge.get_skill().get_tool_metadata()

        with pytest.raises(HTTPException) as gone:
            await connect.disconnect_service(url=server.url, principal=OWNER)
        assert gone.value.status_code == 404


async def test_only_the_owner_and_only_from_aehub(desktop, monkeypatch):
    with mcp_server() as server:
        service = _catalog(monkeypatch, server.url)
        with pytest.raises(HTTPException) as guest:
            await _connect(service, principal=GUEST)
        assert guest.value.status_code == 403
        with pytest.raises(HTTPException) as foreign:
            await _connect(service, origin="https://evil.example.com")
        assert foreign.value.status_code == 403
        with pytest.raises(HTTPException) as unknown:
            await _connect("no-such-service")
        assert unknown.value.status_code == 404
        for bad in (
            "ftp://x.example.com/mcp",
            "https://user@x.example.com/mcp",
            "http://x.example.com/mcp",
            "https://a.example.com/mcp,https://b.example.com",
        ):
            with pytest.raises(HTTPException) as refused:
                await _connect(url=bad)
            assert refused.value.status_code == 422, bad
        with pytest.raises(HTTPException) as cancel:
            await connect.cancel_service(connect.McpServiceRequest(url=server.url), principal=GUEST)
        assert cancel.value.status_code == 403
        with pytest.raises(HTTPException) as disconnect:
            await connect.disconnect_service(url=server.url, principal=GUEST)
        assert disconnect.value.status_code == 403
        assert _allowlist() == []


async def test_a_fixed_token_needs_no_sign_in(desktop, monkeypatch):
    with mcp_server() as server:
        monkeypatch.setenv("AEHUB_MCP_TOKENS", f"127.0.0.1:{server.port}=fixed")
        started = await _connect(url=server.url)
        assert started["sign_in"] is None
        assert _allowlist() == [server.url]
        assert not mcp_oauth._flows


# THE SPECIFICATION, AND WHERE THE TOKENS GO (roadmap point 9)


async def test_the_sign_in_follows_the_specification(desktop, monkeypatch):
    """
    MCP's authorization (2025-06-18 and later): the protected resource's
    metadata (RFC 9728) leads to the authorization server's (RFC 8414); the
    client registers itself (RFC 7591); the sign-in uses PKCE with S256
    (RFC 7636) and names the resource (RFC 8707).
    """
    with mcp_server() as server:
        started = await _connect(_catalog(monkeypatch, server.url))
        assert (
            "/.well-known/oauth-protected-resource/mcp" in server.paths
            or "/.well-known/oauth-protected-resource" in server.paths
        )
        assert any(path.startswith("/.well-known/oauth-authorization-server") for path in server.paths)
        assert "/register" in server.paths and server.provider.registrations == 1
        registered = next(iter(server.provider.clients.values()))
        assert [str(uri) for uri in registered.redirect_uris] == [CALLBACK]

        asked = {key: values[0] for key, values in parse_qs(urlsplit(started["sign_in"]).query).items()}
        assert asked["response_type"] == "code"
        assert asked["code_challenge_method"] == "S256"
        assert len(asked["code_challenge"]) == 43  # base64url of a SHA-256, unpadded
        assert asked["redirect_uri"] == CALLBACK
        assert asked["resource"] == server.url
        assert len(asked["state"]) >= 32

        # The authorization server checks the verifier against the challenge:
        # the sign-in ends only if PKCE was right.
        await _come_back(await _browser(started["sign_in"]))
        assert _service(server.url)["status"] == "connected"
        assert "/token" in server.paths


async def test_an_authorization_server_that_names_another_issuer_is_refused(desktop, monkeypatch):
    """RFC 8414 section 3.3: metadata for another issuer is not followed; nothing is kept."""
    with mcp_server(wrong_issuer=True) as server:
        service = _catalog(monkeypatch, server.url)
        with pytest.raises(HTTPException) as refused:
            await _connect(service)
        assert refused.value.status_code == 502
        assert "presented itself as another server" in str(refused.value.detail)
        await _cleanups()
        assert server.provider.sign_ins == 0
        assert not mcp_oauth.signed_in(server.url)
        kept = {
            name: value
            for name, value in desktop.store.values.items()
            if name.startswith(mcp_oauth.SECRET_PREFIX) and value
        }
        assert not kept, kept
        assert _allowlist() == []


async def test_a_reconnect_refused_by_the_issuer_check_keeps_the_sign_in_there_was(desktop, monkeypatch):
    with mcp_server() as server:
        await _signed_in(monkeypatch, server)
        kept = dict(desktop.store.values)
        # The service's metadata now names another issuer: the new sign-in is
        # refused, and the one there was stays as it was.
        server.recorder.wrong_issuer = True
        _restart()
        server.provider.revoke_all()
        with pytest.raises(HTTPException) as refused:
            await _connect(url=server.url)
        assert refused.value.status_code == 502
        assert desktop.store.values == kept
        assert mcp_oauth.signed_in(server.url)
        assert _allowlist() == [server.url]


async def test_the_tokens_never_leave_the_key_store(desktop, monkeypatch, caplog):
    """Not in a log, not in what the Tools page reads, not in a setting, not in what the model sees."""
    caplog.set_level("DEBUG")
    with mcp_server() as server:
        await _signed_in(monkeypatch, server)
        # A renewal too: the new tokens must not leak either.
        server.provider.expire_access()
        name = mcp_oauth.secret_name(server.url)
        document = json.loads(split_secret.read_secret(name) or "{}")
        document["expires_at"] = time.time() - 60
        split_secret.write_secret(name, json.dumps(document))
        _restart()
        await mcp_bridge.refresh_mcp_servers()
        assert server.provider.renewals == 1

        answer = await mcp_bridge.get_skill().tools[0]()
        assert "signed in" in str(answer)

        secrets_issued = [*server.provider.access, *server.provider.refresh]
        secrets_issued += [client.client_secret for client in server.provider.clients.values() if client.client_secret]
        assert secrets_issued
        places = {
            "log": caplog.text,
            "Tools page": json.dumps(connect.services(CALLBACK), default=str),
            "MCP status": json.dumps(mcp_bridge.get_skill().status(), default=str),
            "settings": json.dumps(stored_values()),
            "audit": json.dumps(desktop.audit),
            "model's tools": json.dumps(
                {
                    key: meta.model_dump() if hasattr(meta, "model_dump") else str(meta)
                    for key, meta in mcp_bridge.get_skill().get_tool_metadata().items()
                },
                default=str,
            ),
            "tool result": str(answer),
        }
        for place, text in places.items():
            for secret in secrets_issued:
                assert secret not in text, f"A token is in the {place}."
        # Where they are: the key store, under ÆHub's own names.
        kept = "".join(value for key, value in desktop.store.values.items() if key.startswith(mcp_oauth.SECRET_PREFIX))
        assert any(token in kept for token in server.provider.access)
