"""
@file tests/security/test_mcp_hardening.py
@description The MCP client's network and discovery limits (ADR-088):
- every connection that leaves this computer goes through the pinned proxy,
  so a second DNS answer cannot move it to a private address, the server's
  own host included;
- the listing of one server has a budget over all its pages: bytes, tools,
  pages; past it the server keeps no tool;
- a tool schema that nests too deep or refers outside itself is refused.
"""

from __future__ import annotations

import asyncio
import socket
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace
from typing import Any, List

import pytest

from app.core import pinned_proxy
from app.core.ssrf_protector import SSRFProtector
from app.skills import mcp_bridge, mcp_connection


class _Recorder(BaseHTTPRequestHandler):
    hits: List[str] = []
    body = b"ok"

    def do_GET(self) -> None:  # noqa: N802 - the http.server name
        type(self).hits.append(self.path)
        self.send_response(200)
        self.send_header("Content-Length", str(len(self.body)))
        self.end_headers()
        self.wfile.write(self.body)

    def log_message(self, *args: Any) -> None:
        pass


def _serve(host: str, handler: type) -> ThreadingHTTPServer:
    server = ThreadingHTTPServer((host, 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


@pytest.fixture
def sites():
    public = type("Public", (_Recorder,), {"hits": []})
    private = type("Private", (_Recorder,), {"hits": [], "body": b"private secret"})
    servers = [_serve("127.0.0.1", public), _serve("127.0.0.2", private)]
    yield SimpleNamespace(
        public=public, private=private, port=servers[0].server_address[1], private_port=servers[1].server_address[1]
    )
    for server in servers:
        server.shutdown()
        server.server_close()


def _resolver(monkeypatch, answers: List[str]) -> List[str]:
    """`mcp.test` resolves to the next answer each time (the last one repeats)."""
    asked: List[str] = []
    real = socket.getaddrinfo

    def fake(host: Any, *args: Any, **kwargs: Any) -> Any:
        if host == "mcp.test":
            address = answers[min(len(asked), len(answers) - 1)]
            asked.append(address)
            return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (address, 0))]
        return real(host, *args, **kwargs)

    monkeypatch.setattr(socket, "getaddrinfo", fake)
    # Only 127.0.0.1 counts as public here; 127.0.0.2 stands for a private address.
    monkeypatch.setattr(SSRFProtector, "is_safe_ip", staticmethod(lambda ip: ip == "127.0.0.1"))
    # Plain http, so the test needs no certificate; the rule for https is
    # tested in test_mcp_client.py. The transport lives in mcp_connection
    # now, so that is the module the patch reaches it through.
    monkeypatch.setattr(mcp_connection, "transport_problem", lambda url: None)
    return asked


async def _get(url: str, server_url: str) -> Any:
    import httpx2

    async with pinned_proxy.PinnedProxy() as proxy:
        transport = mcp_bridge._capped_transport(mcp_bridge.MAX_RESPONSE_BYTES, server_url, proxy.url)
        async with httpx2.AsyncClient(transport=transport) as client:
            return await client.get(url)


def test_a_connection_goes_to_the_checked_address(sites, monkeypatch):
    asked = _resolver(monkeypatch, ["127.0.0.1"])
    server = f"http://mcp.test:{sites.port}/mcp"

    answer = asyncio.run(_get(f"http://mcp.test:{sites.port}/tools", server))

    assert answer.status_code == 200 and answer.text == "ok"
    assert sites.public.hits == ["/tools"]
    # The check before the request, and the proxy's own at connection time.
    assert len(asked) == 2


def test_a_second_dns_answer_cannot_reach_a_private_address(sites, monkeypatch):
    # DNS rebinding: public for the check, private for the connection.
    _resolver(monkeypatch, ["127.0.0.1", "127.0.0.2"])
    server = f"http://mcp.test:{sites.private_port}/mcp"

    answer = asyncio.run(_get(f"http://mcp.test:{sites.private_port}/secret", server))

    # The proxy refuses the private address it was given at connection time.
    assert answer.status_code == 403
    assert "private secret" not in answer.text
    assert sites.private.hits == []


def test_the_servers_own_host_is_checked(monkeypatch):
    # Allowlisting a name does not make every address it resolves to safe.
    def private(host: str) -> str:
        from app.core.ssrf_protector import SSRFError

        raise SSRFError(f"{host} resolves to 10.0.0.5")

    monkeypatch.setattr(SSRFProtector, "resolve_and_validate", staticmethod(private))
    with pytest.raises(PermissionError, match="not a public address"):
        mcp_bridge._check_host("https://mcp.example.com/mcp", "https://mcp.example.com/mcp")

    # A server on this computer still talks to this computer.
    mcp_bridge._check_host("http://127.0.0.1:9000/mcp", "http://localhost:9000/token")


def test_a_request_on_this_computer_goes_straight(monkeypatch):
    transport = mcp_bridge._capped_transport(1024, "http://127.0.0.1:9000/mcp", "http://127.0.0.1:1")
    local = SimpleNamespace(url=SimpleNamespace(host="localhost"))
    remote = SimpleNamespace(url=SimpleNamespace(host="auth.example.com"))
    assert transport._route(local) is transport._inner
    assert transport._route(remote) is transport._pinned
    asyncio.run(transport.aclose())


# THE DISCOVERY BUDGET


def test_many_small_answers_stop_at_the_whole_budget(monkeypatch):
    big = type("Big", (_Recorder,), {"hits": [], "body": b"x" * 600})
    server = _serve("127.0.0.1", big)
    port = server.server_address[1]

    async def run() -> None:
        import httpx2

        budget = mcp_bridge._Budget(1000)
        transport = mcp_bridge._capped_transport(4096, "", None, budget)
        async with httpx2.AsyncClient(transport=transport) as client:
            # Each answer is under the per-answer limit...
            first = await client.get(f"http://127.0.0.1:{port}/page1")
            assert len(first.content) == 600
            # ...but two of them pass the budget of the whole listing.
            with pytest.raises(mcp_bridge.DiscoveryTooLarge):
                await client.get(f"http://127.0.0.1:{port}/page2")

    try:
        asyncio.run(run())
    finally:
        server.shutdown()
        server.server_close()


def _pages(pages: List[List[str]], last_cursor: bool = False) -> Any:
    class Client:
        def __init__(self) -> None:
            self.calls = 0

        async def list_tools(self, cursor: Any = None) -> Any:
            index = self.calls
            self.calls += 1
            tools = [SimpleNamespace(name=name) for name in pages[min(index, len(pages) - 1)]]
            more = last_cursor or index + 1 < len(pages)
            return SimpleNamespace(tools=tools, next_cursor=f"c{index}" if more else None)

    return Client()


def _listing(monkeypatch, client: Any) -> None:
    async def fake_with_client(server_url: str, action: Any, auth: Any = None, budget: Any = None) -> Any:
        assert budget is not None and budget.remaining == mcp_bridge.MAX_DISCOVERY_BYTES
        return await action(client)

    monkeypatch.setattr(mcp_connection, "_with_client", fake_with_client)


def test_a_listing_is_whole_or_refused(monkeypatch):
    _listing(monkeypatch, _pages([["a", "b"], ["c"]]))
    tools = asyncio.run(mcp_bridge._list_remote_tools("https://mcp.example.com/mcp"))
    assert [tool.name for tool in tools] == ["a", "b", "c"]

    monkeypatch.setattr(mcp_connection, "MAX_TOOLS_PER_SERVER", 2)
    _listing(monkeypatch, _pages([["a", "b"], ["c"]]))
    with pytest.raises(mcp_bridge.DiscoveryTooLarge, match="more than 2 tools"):
        asyncio.run(mcp_bridge._list_remote_tools("https://mcp.example.com/mcp"))

    # A server that pages forever is refused, not cut short.
    monkeypatch.setattr(mcp_connection, "MAX_TOOLS_PER_SERVER", 10_000)
    endless = _pages([["t"]], last_cursor=True)
    _listing(monkeypatch, endless)
    with pytest.raises(mcp_bridge.DiscoveryTooLarge, match="pages"):
        asyncio.run(mcp_bridge._list_remote_tools("https://mcp.example.com/mcp"))
    assert endless.calls == mcp_bridge.MAX_DISCOVERY_PAGES


# SCHEMAS


def _nested(depth: int) -> Any:
    schema: Any = {"type": "string"}
    for _ in range(depth):
        schema = {"type": "object", "properties": {"x": schema}}
    return schema


def test_a_schema_too_deep_or_pointing_outside_is_refused():
    assert mcp_bridge.schema_problem(_nested(5)) is None
    assert "deeper" in (mcp_bridge.schema_problem(_nested(40)) or "")
    # Deep enough to break a recursive walk, still small in bytes: refused
    # before json.dumps or the validator walk it.
    assert "deeper" in (mcp_bridge.schema_problem(_nested(5000)) or "")

    remote = {"type": "object", "properties": {"x": {"$ref": "https://evil.example/schema.json"}}}
    assert "outside" in (mcp_bridge.schema_problem(remote) or "")
    local = {"type": "object", "$defs": {"name": {"type": "string"}}, "properties": {"x": {"$ref": "#/$defs/name"}}}
    assert mcp_bridge.schema_problem(local) is None


def test_only_a_declared_read_with_a_read_name_may_go_below_high(monkeypatch):
    """ADR-091: the risk floor. The server's hint is needed, never enough alone."""
    from app.core.runtime_config import replace_stored
    from app.skills.base import RiskLevel

    url = "https://mcp.example.com/mcp"
    replace_stored({"AEHUB_MCP_ALLOWED_SERVERS": url})
    try:
        server = mcp_bridge.MCPSkillWrapper("example", url, "Example")
        cases = {
            # (remote name, server says read-only) -> floor
            ("get_status", True): RiskLevel.LOW,
            ("listIssues", True): RiskLevel.LOW,
            ("search_pages", True): RiskLevel.LOW,
            ("get_status", False): RiskLevel.HIGH,  # no hint: the name alone is not enough
            ("close_ticket", True): RiskLevel.HIGH,  # a hint on a name that is not a read
            ("get_password", True): RiskLevel.HIGH,  # a read of something sensitive
            ("readAndDeleteMail", True): RiskLevel.HIGH,  # camelCase is split
            ("list_export_jobs", True): RiskLevel.HIGH,
            ("getter", True): RiskLevel.HIGH,  # a whole word, not a prefix of one
        }
        for (remote_name, read_only), floor in cases.items():
            name = f"mcp_example_{remote_name}_{read_only}"
            server.bind_remote_tool(
                mcp_bridge.RemoteTool(
                    name=name, remote_name=remote_name, description="", explicitly_read_only=read_only
                )
            )
            assert server.risk_floors[name] == floor, (remote_name, read_only)
    finally:
        replace_stored({})


def test_a_destructive_hint_cancels_a_read_only_hint():
    listed = [
        SimpleNamespace(
            name="list_rows",
            description="",
            input_schema={"type": "object"},
            annotations=SimpleNamespace(read_only_hint=True, destructive_hint=hint),
        )
        for hint in (False, True)
    ]
    listed[1].name = "list_rows_too"
    tools = {tool.remote_name: tool for tool in mcp_bridge._unique_names(listed, "example", set())}
    assert tools["list_rows"].explicitly_read_only is True
    assert tools["list_rows_too"].explicitly_read_only is False
