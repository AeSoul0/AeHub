"""
@file tests/agent_engine/test_mcp_client.py
@description The MCP client (ADR-033) against a real MCP server over
Streamable HTTP on this computer.

- the tools of an allowlisted server are listed as mcp_<server>_<tool>,
  HIGH risk, approval on every call, output untrusted;
- a call returns the server's text; a tool error is a failed call;
- the owner lowers the risk per tool (AEHUB_MCP_TOOL_RISK);
- the token of a host is sent to that host only;
- a server that does not answer shows its error and keeps no tool;
- plain http leaves this computer never;
- through the real engine an MCP tool parks the run on an approval, and the
  server is not called before it;
- limits (MCP-001, MCP-003, MCP-007, MCP-008): an answer past the byte limit
  fails while it is read, a long text stops at the output limit, a tool with
  an invalid or oversized schema is not listed, servers are listed at the
  same time, tokens can be given as JSON.
"""

from __future__ import annotations

import asyncio
import json
import socket
import time
from types import SimpleNamespace
from typing import Any, Dict, List

import pytest
from mcp_test_server import free_port, serve_mcp

from app.agent_engine.application import AgentEngine
from app.agent_engine.runtime import AgentRuntime
from app.core.runtime_config import replace_stored
from app.core.security import Principal, RoleEnum
from app.skills import mcp_bridge, mcp_connection
from app.skills.base import RiskLevel
from app.skills.registry import SkillRegistry

# A REAL MCP SERVER


class Recorder:
    """
    ASGI wrapper that keeps the Authorization header of every request.
    """

    def __init__(self, app: Any) -> None:
        self.app = app
        self.authorization: List[str] = []
        self.calls: List[Dict[str, Any]] = []

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http":
            headers = dict(scope.get("headers") or [])
            self.authorization.append(headers.get(b"authorization", b"").decode())
        await self.app(scope, receive, send)


@pytest.fixture
def mcp_server():
    from mcp.server.mcpserver import MCPServer
    from mcp.types import ToolAnnotations

    server = MCPServer("tickets")
    calls: List[Dict[str, Any]] = []

    @server.tool()
    def add(a: int, b: int) -> int:
        """Add two numbers."""
        calls.append({"a": a, "b": b})
        return a + b

    @server.tool(annotations=ToolAnnotations(read_only_hint=True))
    def get_status() -> str:
        return "open"

    @server.tool()
    def close_ticket(ticket_id: str) -> str:
        """Close a ticket."""
        calls.append({"ticket_id": ticket_id})
        return f"closed {ticket_id}"

    @server.tool()
    def broken() -> str:
        """Always fails."""
        raise ValueError("boom")

    @server.tool()
    def dump(size: int) -> str:
        """Return `size` characters."""
        return "x" * size

    app = Recorder(server.streamable_http_app())
    app.calls = calls
    port = free_port()
    with serve_mcp(app, port):
        app.url = f"http://127.0.0.1:{port}/mcp"
        app.port = port
        yield app


@pytest.fixture
def registry():
    """A fresh registry with the `mcp` skill, and a clean skill after."""
    registry = SkillRegistry()
    registry.register_skill(mcp_bridge.get_skill())
    yield registry
    mcp_bridge.get_skill().load([], {})
    replace_stored({})


def _allow(*urls: str, **settings: str) -> None:
    replace_stored({"AEHUB_MCP_ALLOWED_SERVERS": ",".join(urls), **settings})


# LISTING AND CALLING


async def test_tools_are_listed_high_risk_and_untrusted(mcp_server, registry):
    _allow(mcp_server.url)

    status = await mcp_bridge.refresh_mcp_servers(registry)

    prefix = f"mcp_local{mcp_server.port}_"
    assert status == [
        {
            "url": mcp_server.url,
            "name": f"local{mcp_server.port}",
            "state": "connected",
            "tools": [
                prefix + "add",
                prefix + "broken",
                prefix + "close_ticket",
                prefix + "dump",
                prefix + "get_status",
            ],
            "error": None,
            "checked_at": status[0]["checked_at"],
            # The MCP specification of July 2026: stateless, discovered (ADR-097).
            "protocol": "2026-07-28",
            "token": False,
            "signed_in": False,
        }
    ]
    assert registry.get_skill_tool_names("mcp") == status[0]["tools"]

    metadata = registry.get_tool_metadata(prefix + "add")
    assert metadata.risk_level == RiskLevel.HIGH
    assert metadata.requires_approval is True
    assert metadata.untrusted_output is True
    assert metadata.network_access is True
    assert metadata.input_schema["required"] == ["a", "b"]
    assert metadata.description.startswith(f"[MCP local{mcp_server.port}] Add two numbers.")


async def test_a_call_returns_the_text_and_an_error_fails(mcp_server, registry):
    _allow(mcp_server.url)
    await mcp_bridge.refresh_mcp_servers(registry)
    prefix = f"mcp_local{mcp_server.port}_"

    add = registry.get_tool(prefix + "add")
    assert await add(a=2, b=3) == "5"
    assert mcp_server.calls == [{"a": 2, "b": 3}]

    with pytest.raises(RuntimeError, match="broken"):
        await registry.get_tool(prefix + "broken")()


async def test_the_owner_lowers_the_risk_of_one_tool(mcp_server, registry):
    prefix = f"mcp_local{mcp_server.port}_"
    _allow(mcp_server.url, AEHUB_MCP_TOOL_RISK=f"{prefix}get_status=low,{prefix}close_ticket=medium")
    await mcp_bridge.refresh_mcp_servers(registry)

    assert registry.get_tool_metadata(prefix + "get_status").risk_level == RiskLevel.LOW
    assert registry.get_tool_metadata(prefix + "get_status").requires_approval is False
    assert registry.get_tool_metadata(prefix + "close_ticket").risk_level == RiskLevel.HIGH
    assert registry.get_tool_metadata(prefix + "broken").requires_approval is True
    # Lowered or not, what a server returns stays third-party content.
    assert registry.get_tool_metadata(prefix + "get_status").untrusted_output is True

    # Back to high without reconnecting.
    _allow(mcp_server.url)
    mcp_bridge.refresh_mcp_risks(registry)
    assert registry.get_tool_metadata(prefix + "add").requires_approval is True


async def test_the_token_goes_to_its_host_only(mcp_server, registry, monkeypatch):
    _allow(mcp_server.url)
    monkeypatch.setenv("AEHUB_MCP_TOKENS", f"mcp.notion.com=notion-token,127.0.0.1:{mcp_server.port}=local-token")

    status = await mcp_bridge.refresh_mcp_servers(registry)

    assert status[0]["token"] is True
    assert mcp_server.authorization
    assert set(mcp_server.authorization) == {"Bearer local-token"}


async def test_a_server_that_does_not_answer_keeps_no_tool(mcp_server, registry):
    silent = f"http://127.0.0.1:{free_port()}/mcp"
    _allow(silent, mcp_server.url)

    status = await mcp_bridge.refresh_mcp_servers(registry)

    assert status[0]["state"] == "error"
    assert status[0]["error"]
    assert status[0]["tools"] == []
    assert status[1]["state"] == "connected"
    assert all(name.startswith(f"mcp_local{mcp_server.port}_") for name in registry.get_skill_tool_names("mcp"))


async def test_a_server_left_out_of_the_allowlist_loses_its_tools(mcp_server, registry):
    _allow(mcp_server.url)
    await mcp_bridge.refresh_mcp_servers(registry)
    assert registry.get_skill_tool_names("mcp")

    _allow()
    mcp_bridge.refresh_mcp_risks(registry)

    assert registry.get_skill_tool_names("mcp") == []
    assert registry.get_tool(f"mcp_local{mcp_server.port}_add") is None


# LIMITS (MCP-001, MCP-003, MCP-007)


async def test_an_answer_past_the_byte_limit_fails_while_it_is_read(mcp_server, registry, monkeypatch):
    _allow(mcp_server.url)
    await mcp_bridge.refresh_mcp_servers(registry)
    dump = registry.get_tool(f"mcp_local{mcp_server.port}_dump")

    # Under the limit the answer arrives; past it the read stops, the whole
    # answer is never held, and the call fails instead of returning a part.
    # The cap is read while the answer streams, in mcp_connection now.
    monkeypatch.setattr(mcp_connection, "MAX_RESPONSE_BYTES", 64 * 1024)
    assert len(await dump(size=1000)) == 1000
    with pytest.raises(Exception) as caught:
        await asyncio.wait_for(dump(size=200_000), timeout=20)
    assert "ResponseTooLarge" in repr(caught.value) or "more than 64 KB" in str(caught.value)


async def test_a_long_text_stops_at_the_output_limit(mcp_server, registry):
    _allow(mcp_server.url)
    await mcp_bridge.refresh_mcp_servers(registry)

    text = await registry.get_tool(f"mcp_local{mcp_server.port}_dump")(size=100_000)

    assert len(text) <= mcp_bridge.MAX_OUTPUT_CHARS + 1


def test_the_text_of_many_parts_stops_at_the_output_limit():
    part = SimpleNamespace(type="text", text="y" * 3000)
    result = SimpleNamespace(content=[part] * 50, structured_content=None)

    text = mcp_bridge._result_text(result)

    assert len(text) < mcp_bridge.MAX_OUTPUT_CHARS + 3200
    assert text.endswith("[more content left out]")


def _tool(name: str, schema: Any) -> SimpleNamespace:
    return SimpleNamespace(name=name, description="A tool.", input_schema=schema)


def test_a_tool_with_a_bad_schema_is_not_listed():
    listed = [
        _tool("good", {"type": "object", "properties": {"q": {"type": "string"}}, "required": ["q"]}),
        _tool("no_schema", None),
        _tool("not_an_object", {"type": "string"}),
        _tool("invalid", {"type": "object", "properties": {"q": {"type": 12}}}),
        _tool(
            "huge",
            {
                "type": "object",
                "properties": {f"p{i}": {"type": "string", "description": "d" * 100} for i in range(400)},
            },
        ),
    ]

    names = [tool.remote_name for tool in mcp_bridge._unique_names(listed, "srv", set())]

    assert names == ["good", "no_schema"]
    assert mcp_bridge.schema_problem({"properties": {}}) is None
    assert "not an object" in mcp_bridge.schema_problem([1, 2])


async def test_servers_are_listed_at_the_same_time(registry, monkeypatch):
    # Two servers that accept the connection and never answer.
    silent = []
    for _ in range(2):
        listener = socket.socket()
        listener.bind(("127.0.0.1", 0))
        listener.listen(8)
        silent.append(listener)
    try:
        monkeypatch.setattr(mcp_bridge, "LIST_TIMEOUT_SECONDS", 1.5)
        _allow(*(f"http://127.0.0.1:{listener.getsockname()[1]}/mcp" for listener in silent))

        started = time.monotonic()
        status = await mcp_bridge.refresh_mcp_servers(registry)
        elapsed = time.monotonic() - started
    finally:
        for listener in silent:
            listener.close()

    assert [entry["state"] for entry in status] == ["error", "error"]
    # One after the other would take two timeouts.
    assert elapsed < 2.9


def test_tokens_can_be_given_as_json(monkeypatch):
    monkeypatch.setenv("AEHUB_MCP_TOKENS", json.dumps({"MCP.Example.com": "a,b=c", "bad": 3}))
    assert mcp_bridge.server_tokens() == {"mcp.example.com": "a,b=c"}
    assert mcp_bridge.token_for("https://mcp.example.com/mcp") == "a,b=c"

    monkeypatch.setenv("AEHUB_MCP_TOKENS", "{not json")
    assert mcp_bridge.server_tokens() == {}


async def test_plain_http_stays_on_this_computer(registry):
    _allow("http://mcp.example.com/mcp")

    status = await mcp_bridge.refresh_mcp_servers(registry)

    assert status[0]["state"] == "error"
    assert "https" in status[0]["error"]


# NAMES AND SETTINGS


@pytest.mark.parametrize(
    ("url", "name"),
    [
        ("https://mcp.notion.com/mcp", "notion"),
        ("https://api.github-mcp.example.com/sse", "example"),
        ("https://calendar.example.org", "example"),
        ("http://localhost:8931/mcp", "local8931"),
        ("http://127.0.0.1/mcp", "local"),
    ],
)
def test_server_names(url, name):
    assert mcp_bridge.server_name(url) == name


def test_tool_names_are_safe_and_short():
    assert mcp_bridge.tool_name("notion", "search-Pages") == "mcp_notion_search_pages"
    assert len(mcp_bridge.tool_name("notion", "x" * 200)) == 64


def test_risk_and_token_settings_are_parsed():
    replace_stored({"AEHUB_MCP_TOOL_RISK": "mcp_a_b=low,mcp_c_d=high"})
    try:
        assert mcp_bridge.risk_overrides() == {"mcp_a_b": RiskLevel.LOW, "mcp_c_d": RiskLevel.HIGH}
    finally:
        replace_stored({})


def test_the_risk_setting_is_validated():
    from app.core.settings_service import SettingsValidationError, validate_changes

    assert validate_changes({"AEHUB_MCP_TOOL_RISK": "mcp_notion_search=low"})
    for bad in ("search=low", "mcp_notion_search=none", "mcp_a=low, mcp_b=high"):
        with pytest.raises(SettingsValidationError):
            validate_changes({"AEHUB_MCP_TOOL_RISK": bad})


# THROUGH THE ENGINE


async def test_an_mcp_tool_waits_for_approval_in_a_run(mcp_server, agent_infrastructure, fake_model):
    _allow(mcp_server.url)
    registry = agent_infrastructure.use_skills(mcp_bridge.get_skill())
    try:
        await mcp_bridge.refresh_mcp_servers(registry)
        tool = f"mcp_local{mcp_server.port}_close_ticket"

        engine = AgentEngine(
            model_provider=fake_model.adapter([fake_model.function_call("call_close", tool, {"ticket_id": "T-1"})]),
            checker_provider=fake_model.checker([]),
            runtime=AgentRuntime(),
        )
        owner = Principal(id="owner", role=RoleEnum.ADMIN, workspace_id="workspace-mcp")

        result = await engine.run(session_id="session-mcp", task="Close ticket T-1 in tickets.", principal=owner)

        parked = result.result
        assert parked["status"] == "WAITING_APPROVAL"
        assert parked["approval_id"]
        assert mcp_server.calls == []
    finally:
        mcp_bridge.get_skill().load([], {})
        replace_stored({})
