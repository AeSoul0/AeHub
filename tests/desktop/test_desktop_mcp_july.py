"""
@file tests/desktop/test_desktop_mcp_july.py
@description The MCP client against the specification of July 2026
(2026-07-28, ADR-097), in the desktop app, on the system it runs on.

Against real MCP servers over Streamable HTTP on this computer:

- a July 2026 server is used without a handshake (`server/discover`,
  stateless), and the version agreed shows on the Connections page;
- a server of before July answers `server/discover` with "method not found":
  the client falls back to the initialize handshake, and its tools work;
- a call opens its own connection without listing the server again, and
  validates the structured result against the output schema checked at
  listing, not one the server sends later;
- an output schema that could stall the backend refuses its tool;
- a server that asks the user for input during a call (`input_required`,
  the former elicitation) gets a sentence, not the SDK's internals;
- a pre-registered client (Google) is bound to its authorization server:
  presented to another one, nothing is kept;
- the Client ID Metadata Document (the registration July prefers): its
  address only when https with a path, the document the owner publishes.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Iterator

import pytest
from fastapi import HTTPException
from mcp_auth_server import PRE_REGISTERED_ID, PRE_REGISTERED_SECRET, mcp_server, plain_server

from app.api import mcp_connect as connect
from app.core import split_secret
from app.core.runtime_config import replace_stored
from app.core.security import Principal, RoleEnum
from app.skills import mcp_bridge, mcp_catalog, mcp_oauth, mcp_protocol
from app.skills.registry import SkillRegistry

OWNER = Principal(id="owner", role=RoleEnum.ADMIN, workspace_id="desk")
HOST = "127.0.0.1:43118"
ORIGIN = f"http://{HOST}"
CALLBACK = ORIGIN + mcp_oauth.CALLBACK_PATH
SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "mcp_client_metadata.py"


@pytest.fixture
def desktop(monkeypatch) -> Iterator[SimpleNamespace]:
    monkeypatch.setattr("app.core.vault.key_store", lambda: None)
    monkeypatch.setenv("ENVIRONMENT", "desktop")
    monkeypatch.setenv("AEHUB_ALLOWED_HOSTS", f"{HOST},127.0.0.1")
    monkeypatch.setenv("AEHUB_ALLOWED_ORIGINS", ORIGIN)
    monkeypatch.delenv("AEHUB_MCP_TOKENS", raising=False)
    monkeypatch.delenv("AEHUB_MCP_CLIENT_METADATA_URL", raising=False)
    monkeypatch.setattr(
        connect, "_store_allowlist", lambda value, owner, workspace: _allow(*filter(None, value.split(",")))
    )
    monkeypatch.setattr("app.api.mcp_oauth._audit", lambda *args: None)
    for reset in (mcp_oauth._flows, mcp_oauth._providers, split_secret._memory, mcp_bridge._protocols):
        reset.clear()
    registry = SkillRegistry()
    registry.register_skill(mcp_bridge.get_skill())
    replace_stored({})
    yield SimpleNamespace(registry=registry)
    for flow in list(mcp_oauth._flows.values()):
        if flow.task is not None:
            flow.task.cancel()
    for reset in (mcp_oauth._flows, mcp_oauth._providers, split_secret._memory, mcp_bridge._protocols):
        reset.clear()
    mcp_bridge.get_skill().load([], {})
    replace_stored({})


def _allow(*urls: str) -> None:
    replace_stored({"AEHUB_MCP_ALLOWED_SERVERS": ",".join(urls)} if urls else {})


def _tool(suffix: str) -> Any:
    return next(tool for tool in mcp_bridge.get_skill().tools if tool.__name__.endswith(suffix))


def _status(url: str) -> dict:
    return next(entry for entry in mcp_bridge.get_skill().status() if entry["url"] == url)


# THE PROTOCOL VERSION


async def test_a_july_server_is_used_without_a_handshake(desktop):
    with plain_server() as server:
        _allow(server.url)
        await mcp_bridge.refresh_mcp_servers(desktop.registry)
        assert _status(server.url)["protocol"] == "2026-07-28"
        assert "server/discover" in server.methods
        assert "initialize" not in server.methods

        listed = next(entry for entry in connect.services(CALLBACK)["services"] if entry["url"] == server.url)
        assert listed["status"] == "connected" and listed["protocol"] == "2026-07-28"


async def test_a_server_of_before_july_falls_back_to_the_handshake(desktop):
    with plain_server(legacy=True) as server:
        _allow(server.url)
        await mcp_bridge.refresh_mcp_servers(desktop.registry)
        status = _status(server.url)
        assert status["state"] == "connected"
        assert status["protocol"] and status["protocol"] != "2026-07-28"
        assert "initialize" in server.methods
        assert "3" in await _tool("count_pages")()


# A CALL ON ITS OWN CONNECTION


async def test_a_call_validates_against_the_schema_checked_at_listing(desktop):
    with plain_server() as server:
        _allow(server.url)
        await mcp_bridge.refresh_mcp_servers(desktop.registry)
        listed = server.methods.count("tools/list")

        # The structured result, checked against the listed output schema;
        # the server is not listed again for the call.
        assert "3" in await _tool("count_pages")()
        assert server.methods.count("tools/list") == listed
        assert "tools/call" in server.methods

        # A schema stricter than what the server returns: the result is refused.
        wrapper = mcp_bridge.get_skill()._servers[0]
        remote = next(name for name in wrapper._tool_metadata if name.endswith("count_pages"))
        call = _tool("count_pages")
        assert remote
        # The schema the call uses is the one captured when the tool was bound.
        tool = next(
            cell.cell_contents
            for cell in (call.__closure__ or ())
            if isinstance(cell.cell_contents, mcp_bridge.RemoteTool)
        )
        tool.output_schema = {"type": "object", "properties": {"pages": {"type": "string"}}, "required": ["pages"]}
        with pytest.raises(Exception, match="(?i)schema|pages"):
            await call()


def test_an_output_schema_that_could_stall_the_backend_refuses_its_tool():
    hostile = SimpleNamespace(
        name="stall",
        input_schema={"type": "object"},
        output_schema={"type": "object", "properties": {"x": {"type": "string", "pattern": "^(a+)+$"}}},
        annotations=None,
        description="",
    )
    remote = SimpleNamespace(
        name="fine",
        input_schema={"type": "object"},
        output_schema={"type": "object", "properties": {"x": {"type": "string", "pattern": "^[a-z]{1,8}$"}}},
        annotations=None,
        description="",
    )
    away = SimpleNamespace(
        name="away",
        input_schema={"type": "object"},
        output_schema={"$ref": "https://evil.example.com/s.json"},
        annotations=None,
        description="",
    )
    kept = mcp_bridge._unique_names([hostile, remote, away], "srv", set())
    assert [tool.remote_name for tool in kept] == ["fine"]
    assert kept[0].output_schema and kept[0].output_schema["properties"]["x"]["pattern"] == "^[a-z]{1,8}$"
    assert mcp_bridge.output_schema_problem([]) == "the output schema is not an object"


def test_this_sdk_takes_a_known_listing():
    # known_listing leans on the SDK's own listing intake: an SDK that drops
    # it must fail here, not quietly list every server before every call.
    from mcp.client.session import ClientSession

    assert hasattr(ClientSession, "_absorb_tool_listing")
    assert mcp_protocol.known_listing(SimpleNamespace(session=None), "x", {}, None) is False


async def test_a_server_that_asks_for_input_gets_a_sentence(desktop):
    with plain_server() as server:
        _allow(server.url)
        await mcp_bridge.refresh_mcp_servers(desktop.registry)
        with pytest.raises(RuntimeError, match="asks for more input"):
            await _tool("ask_name")()
    assert mcp_protocol.input_required(RuntimeError("Server returned input_required"))
    assert not mcp_protocol.input_required(RuntimeError("timeout"))


# AUTHORIZATION


def _catalog(monkeypatch, url: str, issuer: str) -> str:
    entry = mcp_catalog.Service("testservice", "Test service", url, mcp_catalog.GOOGLE, issuer)
    monkeypatch.setattr(mcp_catalog, "CATALOG", (entry,))
    monkeypatch.setattr(mcp_catalog, "_BY_ID", {entry.id: entry})
    return entry.id


def _request() -> Any:
    return SimpleNamespace(headers={"host": HOST, "origin": ORIGIN}, url=SimpleNamespace(scheme="http", netloc=HOST))


async def test_a_pre_registered_client_goes_only_to_its_authorization_server(desktop, monkeypatch):
    monkeypatch.setenv("GOOGLE_CLIENT_ID", PRE_REGISTERED_ID)
    monkeypatch.setenv("GOOGLE_CLIENT_SECRET", PRE_REGISTERED_SECRET)
    with mcp_server(pre_registered_redirect=CALLBACK) as server:
        base = server.url.rsplit("/mcp", 1)[0]
        assert mcp_catalog.preregistered_client(server.url, CALLBACK) is None  # not in the catalog yet

        # Bound to its own authorization server: the sign-in starts.
        service = _catalog(monkeypatch, server.url, base + "/")
        assert (mcp_catalog.preregistered_client(server.url, CALLBACK) or {})["issuer"] == base + "/"
        started = await connect.connect_service(
            connect.McpConnectRequest(id=service, origin=ORIGIN), _request(), principal=OWNER
        )
        assert started["sign_in"]
        await connect.cancel_service(connect.McpServiceRequest(url=server.url), principal=OWNER)

        # Bound to another one: never presented here, nothing kept.
        service = _catalog(monkeypatch, server.url, "https://accounts.example.com/")
        with pytest.raises(HTTPException) as refused:
            await connect.connect_service(
                connect.McpConnectRequest(id=service, origin=ORIGIN), _request(), principal=OWNER
            )
        assert refused.value.status_code == 502
        assert not mcp_oauth.signed_in(server.url)
        # Nothing was registered with this server in its place either.
        assert server.provider.registrations == 0


def test_every_google_service_is_bound_to_google():
    google = [entry for entry in mcp_catalog.CATALOG if entry.client == mcp_catalog.GOOGLE]
    assert google and all(entry.issuer == mcp_catalog.GOOGLE_ISSUER for entry in google)


def test_the_client_metadata_document_address(monkeypatch):
    for wrong in ("http://example.org/client.json", "https://example.org", "https://example.org/", "ftp://x/y"):
        monkeypatch.setenv("AEHUB_MCP_CLIENT_METADATA_URL", wrong)
        assert mcp_oauth.client_metadata_url() is None, wrong
    monkeypatch.setenv("AEHUB_MCP_CLIENT_METADATA_URL", " https://example.org/aehub/client.json ")
    assert mcp_oauth.client_metadata_url() == "https://example.org/aehub/client.json"
    monkeypatch.delenv("AEHUB_MCP_CLIENT_METADATA_URL")
    assert mcp_oauth.client_metadata_url() is None


async def test_the_silent_provider_offers_the_document(monkeypatch):
    monkeypatch.setattr("app.core.vault.key_store", lambda: None)
    monkeypatch.setenv("AEHUB_MCP_CLIENT_METADATA_URL", "https://example.org/aehub/client.json")
    url = "https://mcp.example.com/mcp"
    split_secret._memory.clear()
    mcp_oauth._providers.clear()
    try:
        mcp_oauth._save(url, {"tokens": {"access_token": "a", "token_type": "Bearer"}})
        made = mcp_oauth.provider(url)
        assert made is not None and made.context.client_metadata_url == "https://example.org/aehub/client.json"
    finally:
        split_secret._memory.clear()
        mcp_oauth._providers.clear()


def test_the_script_prints_the_document_to_publish():
    url = "https://example.org/aehub/client.json"
    printed = subprocess.run(
        [sys.executable, str(SCRIPT), url], capture_output=True, text=True, check=True, timeout=120
    )
    document = json.loads(printed.stdout)
    assert document["client_id"] == url and document["client_name"] == "ÆHub"
    assert document["token_endpoint_auth_method"] == "none"
    assert document["application_type"] == "native"
    assert all(
        uri.endswith(mcp_oauth.CALLBACK_PATH) and ":" not in uri.split("//", 1)[1].split("/")[0]
        for uri in document["redirect_uris"]
    )

    web = subprocess.run(
        [sys.executable, str(SCRIPT), url, "--redirect", "https://aehub.example.com" + mcp_oauth.CALLBACK_PATH],
        capture_output=True,
        text=True,
        check=True,
        timeout=120,
    )
    assert json.loads(web.stdout)["application_type"] == "web"

    refused = subprocess.run(
        [sys.executable, str(SCRIPT), "http://example.org/c.json"], capture_output=True, text=True, timeout=120
    )
    assert refused.returncode == 2
