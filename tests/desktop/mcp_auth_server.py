"""
@file tests/desktop/mcp_auth_server.py
@description A real MCP server over Streamable HTTP with its own OAuth
authorization server (the MCP SDK's), on this computer, for the desktop
tests of "Connect" (ADR-097).

Like the one of tests/agent_engine/test_mcp_oauth.py, plus what the edges
need: tokens that can be revoked, a short-lived access token, a count of
renewals, and a mode without client registration, where the client is
registered beforehand (as Google's authorization server wants).
"""

from __future__ import annotations

import json
from contextlib import contextmanager
from types import SimpleNamespace
from typing import Any, Dict, Iterator, List, Optional

from mcp.server.mcpserver import Context
from mcp_test_server import Provider, free_port, secure_server_app, serve_mcp
from pydantic import BaseModel

PRE_REGISTERED_ID = "aehub-test.apps.googleusercontent.com"
PRE_REGISTERED_SECRET = "pre-registered-secret"  # nosec B105 - a test value


class _Recorder:
    """
    ASGI around the server: the paths asked (to see the discovery), and with
    `wrong_issuer` an authorization server whose metadata names another
    issuer than the one it was fetched from (RFC 8414 section 3.3).
    """

    METADATA = "/.well-known/oauth-authorization-server"

    def __init__(self, app: Any, wrong_issuer: bool) -> None:
        self.app = app
        self.wrong_issuer = wrong_issuer
        self.paths: List[str] = []

    async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
        if scope.get("type") == "http":
            self.paths.append(scope["path"])
        if not (self.wrong_issuer and scope.get("type") == "http" and scope["path"].startswith(self.METADATA)):
            await self.app(scope, receive, send)
            return
        start: Dict[str, Any] = {}
        body: List[bytes] = []

        async def keep(message: Any) -> None:
            if message["type"] == "http.response.start":
                start.update(message)
                return
            body.append(message.get("body", b""))
            if message.get("more_body"):
                return
            data = json.loads(b"".join(body))
            data["issuer"] = "https://another-issuer.example/"
            raw = json.dumps(data).encode()
            headers = [(k, v) for k, v in start.get("headers", []) if k.lower() != b"content-length"]
            await send({**start, "headers": [*headers, (b"content-length", str(len(raw)).encode())]})
            await send({"type": "http.response.body", "body": raw})

        await self.app(scope, receive, keep)


@contextmanager
def mcp_server(pre_registered_redirect: Optional[str] = None, wrong_issuer: bool = False) -> Iterator[SimpleNamespace]:
    """
    The server, until the block ends. With `pre_registered_redirect` the
    authorization server registers no client: one is registered beforehand,
    with a secret, for that return address. With `wrong_issuer` its
    metadata names another issuer. `paths` are the addresses it was asked.
    """
    from mcp.shared.auth import OAuthClientInformationFull

    port = free_port()
    base = f"http://127.0.0.1:{port}"
    provider = Provider()
    if pre_registered_redirect:
        provider.clients[PRE_REGISTERED_ID] = OAuthClientInformationFull(
            client_id=PRE_REGISTERED_ID,
            client_secret=PRE_REGISTERED_SECRET,
            redirect_uris=[pre_registered_redirect],
            token_endpoint_auth_method="client_secret_post",
            grant_types=["authorization_code", "refresh_token"],
            response_types=["code"],
        )
    server = secure_server_app(base, provider, registration=not pre_registered_redirect)

    @server.tool()
    def list_pages() -> str:
        """The pages of the workspace."""
        return "signed in"

    recorder = _Recorder(server.streamable_http_app(), wrong_issuer)
    with serve_mcp(recorder, port):
        yield SimpleNamespace(url=f"{base}/mcp", port=port, provider=provider, paths=recorder.paths, recorder=recorder)


class Count(BaseModel):
    pages: int


class Name(BaseModel):
    name: str


class _Watched:
    """
    ASGI around an MCP app: counts the JSON-RPC methods it receives and,
    for a server of before July 2026, answers `server/discover` with
    "method not found", as such a server does.
    """

    def __init__(self, app: Any, legacy: bool) -> None:
        self.app = app
        self.legacy = legacy
        self.methods: List[str] = []

    async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
        if scope.get("type") != "http" or scope.get("method") != "POST":
            await self.app(scope, receive, send)
            return
        chunks: List[bytes] = []
        more = True
        while more:
            message = await receive()
            chunks.append(message.get("body", b""))
            more = message.get("more_body", False)
        body = b"".join(chunks)
        try:
            request = json.loads(body or b"{}")
        except ValueError:
            request = {}
        method = request.get("method", "") if isinstance(request, dict) else ""
        self.methods.append(method)
        if self.legacy and method == "server/discover":
            answer = json.dumps(
                {"jsonrpc": "2.0", "id": request.get("id"), "error": {"code": -32601, "message": "Method not found"}}
            ).encode()
            await send(
                {"type": "http.response.start", "status": 200, "headers": [(b"content-type", b"application/json")]}
            )
            await send({"type": "http.response.body", "body": answer})
            return
        sent = False

        async def replay() -> Any:
            nonlocal sent
            if sent:
                return await receive()
            sent = True
            return {"type": "http.request", "body": body, "more_body": False}

        await self.app(scope, replay, send)


@contextmanager
def plain_server(legacy: bool = False) -> Iterator[SimpleNamespace]:
    """
    An MCP server without a sign-in, with a tool that returns structured
    content and one that asks the user for input. `legacy`: it does not
    know the July 2026 protocol and wants the initialize handshake.
    """
    from mcp.server.mcpserver import MCPServer

    server = MCPServer("plain")

    @server.tool()
    def count_pages() -> Count:
        """How many pages there are."""
        return Count(pages=3)

    @server.tool()
    async def ask_name(ctx: Context) -> str:
        """Asks the user for a name."""
        answer = await ctx.elicit("Your name?", Name)
        return str(answer)

    port = free_port()
    watched = _Watched(server.streamable_http_app(), legacy)
    with serve_mcp(watched, port, lifespan="on"):
        yield SimpleNamespace(url=f"http://127.0.0.1:{port}/mcp", port=port, methods=watched.methods)


__all__ = ["PRE_REGISTERED_ID", "PRE_REGISTERED_SECRET", "Provider", "mcp_server", "plain_server"]
