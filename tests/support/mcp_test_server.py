"""
@file tests/support/mcp_test_server.py
@description In-memory provider and lifecycle of the local MCP test servers.
"""

from __future__ import annotations

import secrets
import socket
import threading
import time
from contextlib import contextmanager
from typing import Any, Dict, Iterator, List, Literal, Optional
from urllib.parse import parse_qs, urlsplit

import httpx
import uvicorn


class Provider:
    """The SDK's OAuthAuthorizationServerProvider, in memory; it approves every sign-in."""

    def __init__(self) -> None:
        self.clients: Dict[str, Any] = {}
        self.codes: Dict[str, Any] = {}
        self.access: Dict[str, Any] = {}
        self.refresh: Dict[str, Any] = {}
        self.sign_ins = 0
        self.renewals = 0
        self.registrations = 0
        self.lifetime = 3600

    async def get_client(self, client_id: str) -> Any:
        return self.clients.get(client_id)

    async def register_client(self, client_info: Any) -> None:
        self.registrations += 1
        self.clients[client_info.client_id] = client_info

    async def authorize(self, client: Any, params: Any) -> str:
        from mcp.server.auth.provider import AuthorizationCode, construct_redirect_uri

        self.sign_ins += 1
        code = secrets.token_urlsafe(16)
        self.codes[code] = AuthorizationCode(
            code=code,
            scopes=params.scopes or [],
            expires_at=time.time() + 300,
            client_id=client.client_id,
            code_challenge=params.code_challenge,
            redirect_uri=params.redirect_uri,
            redirect_uri_provided_explicitly=params.redirect_uri_provided_explicitly,
            resource=params.resource,
        )
        return construct_redirect_uri(str(params.redirect_uri), code=code, state=params.state)

    async def load_authorization_code(self, client: Any, authorization_code: str) -> Any:
        return self.codes.get(authorization_code)

    def _issue(self, client_id: str, scopes: List[str], resource: Optional[str]) -> Any:
        from mcp.server.auth.provider import AccessToken, RefreshToken
        from mcp.shared.auth import OAuthToken

        access, refresh = secrets.token_urlsafe(24), secrets.token_urlsafe(24)
        self.access[access] = AccessToken(
            token=access,
            client_id=client_id,
            scopes=scopes,
            expires_at=int(time.time()) + self.lifetime,
            resource=resource,
        )
        self.refresh[refresh] = RefreshToken(token=refresh, client_id=client_id, scopes=scopes, resource=resource)
        return OAuthToken(
            access_token=access,
            token_type="Bearer",
            expires_in=self.lifetime,
            refresh_token=refresh,
            scope=" ".join(scopes) or None,
        )

    async def exchange_authorization_code(self, client: Any, authorization_code: Any) -> Any:
        self.codes.pop(authorization_code.code, None)
        return self._issue(client.client_id, authorization_code.scopes, authorization_code.resource)

    async def load_refresh_token(self, client: Any, refresh_token: str) -> Any:
        return self.refresh.get(refresh_token)

    async def exchange_refresh_token(self, client: Any, refresh_token: Any, scopes: List[str]) -> Any:
        self.renewals += 1
        self.refresh.pop(refresh_token.token, None)
        return self._issue(client.client_id, scopes or refresh_token.scopes, refresh_token.resource)

    async def load_access_token(self, token: str) -> Any:
        return self.access.get(token)

    async def revoke_token(self, token: Any) -> None:
        self.access.pop(getattr(token, "token", ""), None)

    def expire_access(self) -> None:
        """Every access token stops working; the refresh tokens still do."""
        self.access.clear()

    def revoke_all(self) -> None:
        """The owner removed ÆHub from the service: nothing works any more."""
        self.access.clear()
        self.refresh.clear()


def free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def secure_server_app(base: str, provider: Provider, *, registration: bool = True):
    from mcp.server.auth.settings import AuthSettings, ClientRegistrationOptions
    from mcp.server.mcpserver import MCPServer

    return MCPServer(
        "secure",
        auth_server_provider=provider,
        auth=AuthSettings(
            issuer_url=base,
            resource_server_url=f"{base}/mcp",
            validate_token_resource=False,
            client_registration_options=ClientRegistrationOptions(enabled=registration),
        ),
    )


@contextmanager
def serve_mcp(app: Any, port: int, *, lifespan: Literal["auto", "on"] = "auto") -> Iterator[None]:
    """Wait for startup and stop the loopback server even if setup or a test fails."""
    runner = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning", lifespan=lifespan))
    thread = threading.Thread(target=runner.run, daemon=True)
    thread.start()
    try:
        deadline = time.monotonic() + 15
        while not runner.started:
            if time.monotonic() > deadline:
                raise RuntimeError("The test MCP server did not start.")
            time.sleep(0.05)
        yield
    finally:
        runner.should_exit = True
        thread.join(timeout=10)


async def approve_sign_in(page: str, callback: str) -> Dict[str, str]:
    """The system browser: the owner approves on the service's site, which sends it back to ÆHub."""
    async with httpx.AsyncClient() as browser:
        answer = await browser.get(page)
    assert answer.status_code in (302, 303, 307), answer.text
    location = answer.headers["location"]
    assert location.partition("?")[0] == callback
    return {key: values[0] for key, values in parse_qs(urlsplit(location).query).items()}
