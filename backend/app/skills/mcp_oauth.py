"""
@file backend/app/skills/mcp_oauth.py
@description OAuth sign-in to MCP servers (ADR-086).

Some MCP servers want an OAuth sign-in instead of a fixed token. The MCP
SDK runs the protocol (discovery of the authorization server, dynamic
client registration, PKCE, refresh); this module gives it what ÆHub owns:

- **Where the tokens live**: one secret per server, `AEHUB_MCP_OAUTH_<id>`,
  in the OS keyring (desktop app) or the encrypted vault (Docker, ADR-059);
  without either, in this process only, until it ends. A value longer than
  Windows Credential Manager holds is written in parts. Never in a file or
  in the database in clear.
- **The sign-in**: the owner presses "Sign in" on the Tools page. The SDK
  is started with a redirect handler that hands the authorization address
  to the page, and a callback handler that waits for the browser to come
  back to /api/tools/mcp/oauth/callback with the code. The `state` the SDK
  generated ties the two; it is checked again by the SDK.
- **Every other connection is silent**: with tokens stored, the SDK renews
  them by itself; without, or when the renewal fails, no browser is ever
  opened from a run: the call fails with LoginNeeded, and the Tools page
  shows "Sign in".
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import time
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Callable, Dict, List, Optional, Tuple
from urllib.parse import parse_qs, urlsplit

from app.core import split_secret

if TYPE_CHECKING:
    from mcp.client.auth import OAuthClientProvider
    from mcp.shared.auth import AuthorizationCodeResult, OAuthClientInformationFull, OAuthClientMetadata, OAuthToken


logger = logging.getLogger(__name__)

CALLBACK_PATH = "/api/tools/mcp/oauth/callback"
SECRET_PREFIX = "AEHUB_MCP_OAUTH_"
# Waiting for the owner on the server's sign-in page.
FLOW_SECONDS = 600
# Waiting for the server to start the sign-in, and to finish it.
STEP_SECONDS = 30.0


class LoginNeeded(Exception):
    """The server wants a sign-in, which only the owner can give."""

    def __init__(self, server_url: str) -> None:
        super().__init__(f"{server_url} wants a sign-in: Tools → MCP → Sign in.")


class OAuthFailed(Exception):
    """The sign-in did not complete."""


# WHERE THE TOKENS LIVE


def _normalized(server_url: str) -> str:
    return server_url.strip().rstrip("/").lower()


def secret_name(server_url: str) -> str:
    digest = hashlib.sha256(_normalized(server_url).encode("utf-8")).hexdigest()[:12].upper()
    return f"{SECRET_PREFIX}{digest}"


# The tokens are one secret of any length (app.core.split_secret); the
# names below are kept for the tests that look inside.
_memory = split_secret._memory
storage_place = split_secret.storage_place
_read = split_secret.read_secret


def _write(name: str, value: Optional[str]) -> None:
    try:
        split_secret.write_secret(name, value)
    except split_secret.SecretTooLong as exc:
        raise OAuthFailed("The tokens of this server are too long to keep.") from exc


def _document(server_url: str) -> Dict[str, Any]:
    try:
        raw = _read(secret_name(server_url))
        document = json.loads(raw) if raw else {}
    except Exception as exc:  # noqa: BLE001 - unreadable tokens mean signed out, logged without their content
        logger.warning("The MCP sign-in of %s cannot be read: %s", server_url, type(exc).__name__)
        return {}
    return document if isinstance(document, dict) else {}


def _save(server_url: str, document: Dict[str, Any]) -> None:
    _write(secret_name(server_url), json.dumps(document, separators=(",", ":"), sort_keys=True) if document else None)


def signed_in(server_url: str) -> bool:
    return bool(_document(server_url).get("tokens"))


def sign_in_details(server_url: str) -> Dict[str, Any]:
    """
    For the connections page: when the sign-in was given, whether ÆHub
    renews it by itself (a refresh token), and, when it cannot, when the
    access stops working. Never a token.
    """
    document = _document(server_url)
    tokens = document.get("tokens") or {}
    renews = bool(tokens.get("refresh_token"))
    expires_at = document.get("expires_at")
    return {
        "signed_in_at": document.get("signed_in_at") if tokens else None,
        "renews": renews,
        "expires_at": expires_at if tokens and not renews and isinstance(expires_at, (int, float)) else None,
    }


def forget(server_url: str) -> None:
    """Sign out: the tokens and the client registration of this server go."""
    _forget_providers(server_url)
    _save(server_url, {})


class SecretTokenStorage:
    """The SDK's TokenStorage, over the secret of one server."""

    def __init__(self, server_url: str) -> None:
        self._server_url = server_url

    async def get_tokens(self) -> Optional[OAuthToken]:
        from mcp.shared.auth import OAuthToken

        tokens = _document(self._server_url).get("tokens")
        return OAuthToken.model_validate(tokens) if tokens else None

    async def set_tokens(self, tokens: OAuthToken) -> None:
        document = _document(self._server_url)
        document["tokens"] = tokens.model_dump(mode="json", exclude_none=True)
        # When the access token stops working, as a time: `expires_in` alone
        # means nothing once ÆHub restarts (ADR-097).
        if tokens.expires_in is not None:
            document["expires_at"] = time.time() + int(tokens.expires_in)
        else:
            document.pop("expires_at", None)
        _save(self._server_url, document)

    def expires_at(self) -> Optional[float]:
        value = _document(self._server_url).get("expires_at")
        return float(value) if isinstance(value, (int, float)) else None

    async def get_client_info(self) -> Optional[OAuthClientInformationFull]:
        from mcp.shared.auth import OAuthClientInformationFull

        client = _document(self._server_url).get("client")
        return OAuthClientInformationFull.model_validate(client) if client else None

    async def set_client_info(self, client_info: OAuthClientInformationFull) -> None:
        document = _document(self._server_url)
        document["client"] = client_info.model_dump(mode="json", exclude_none=True)
        _save(self._server_url, document)


# THE PROVIDER OF A CONNECTION


def application_type(redirect_uri: str) -> str:
    """
    `native` when the browser comes back to this computer (the desktop app,
    a local install), `web` otherwise. The MCP specification asks a client
    to say it at registration: an OpenID provider assumes `web` and refuses
    a loopback return address for it.
    """
    host = (urlsplit(redirect_uri).hostname or "").lower()
    if host == "localhost":
        return "native"
    try:
        import ipaddress

        return "native" if ipaddress.ip_address(host).is_loopback else "web"
    except ValueError:
        return "web"


def client_metadata_url() -> Optional[str]:
    """
    ÆHub's Client ID Metadata Document, when the owner published one
    (AEHUB_MCP_CLIENT_METADATA_URL, ADR-097): the registration the MCP
    specification of July 2026 prefers. The SDK uses it with every
    authorization server that says it supports such documents, and
    registers dynamically (deprecated, still in force) with the others.
    """
    import os

    url = (os.getenv("AEHUB_MCP_CLIENT_METADATA_URL") or "").strip()
    parts = urlsplit(url)
    if not url:
        return None
    if parts.scheme != "https" or parts.path in ("", "/"):
        logger.warning("AEHUB_MCP_CLIENT_METADATA_URL is not an https address with a path: not used.")
        return None
    return url


def client_metadata_document(url: str, redirect_uris: List[str]) -> Dict[str, Any]:
    """The document to publish at `url` (scripts/mcp_client_metadata.py)."""
    return {
        "client_id": url,
        "client_name": "ÆHub",
        "redirect_uris": redirect_uris,
        "grant_types": ["authorization_code", "refresh_token"],
        "response_types": ["code"],
        "token_endpoint_auth_method": "none",
        "application_type": application_type(redirect_uris[0]) if redirect_uris else "native",
    }


def client_metadata(redirect_uri: str) -> OAuthClientMetadata:
    from mcp.shared.auth import OAuthClientMetadata

    # A public client: no secret to keep, PKCE protects the code.
    return OAuthClientMetadata.model_validate(
        {
            "client_name": "ÆHub",
            "redirect_uris": [redirect_uri],
            "grant_types": ["authorization_code", "refresh_token"],
            "response_types": ["code"],
            "token_endpoint_auth_method": "none",
            "application_type": application_type(redirect_uri),
        }
    )


def _silent_provider_class() -> "type[OAuthClientProvider]":
    from mcp.client.auth import OAuthClientProvider

    class SilentProvider(OAuthClientProvider):
        """
        The SDK's provider, which also knows when the stored access token
        expires. The SDK learns it only from a token it receives: after a
        restart it would send an expired token, take the 401 for a refused
        sign-in and ask for a new one, although the refresh token still
        works (ADR-097). Kept tokens without a time are renewed once.
        """

        async def _initialize(self) -> None:
            await super()._initialize()
            storage = self.context.storage
            if self.context.current_tokens is None or not isinstance(storage, SecretTokenStorage):
                return
            expires_at = storage.expires_at()
            if expires_at is not None:
                self.context.token_expiry_time = expires_at
            elif self.context.current_tokens.refresh_token:
                # 0 would read as "no expiry": any past time.
                self.context.token_expiry_time = 1.0

    return SilentProvider


# One silent provider per server (and event loop): the SDK renews the tokens
# under the provider's lock, so connections that share it cannot both spend
# the same refresh token. A provider per connection could, and with rotating
# refresh tokens the second renewal would sign the owner out.
_providers: Dict[Tuple[str, int], OAuthClientProvider] = {}


def _forget_providers(server_url: str) -> None:
    key = _normalized(server_url)
    for cached in [cached for cached in _providers if cached[0] == key]:
        _providers.pop(cached, None)


def provider(server_url: str) -> Optional[OAuthClientProvider]:
    """
    The silent provider of a signed-in server: it adds and renews the
    tokens, and never opens a sign-in page. None when not signed in.
    The same provider serves every connection to the server.
    """

    document = _document(server_url)
    if not document.get("tokens"):
        _forget_providers(server_url)
        return None

    try:
        loop = id(asyncio.get_running_loop())
    except RuntimeError:
        loop = 0
    key = (_normalized(server_url), loop)
    cached = _providers.get(key)
    if cached is not None:
        return cached

    async def no_page(_url: str) -> None:
        raise LoginNeeded(server_url)

    async def no_answer() -> AuthorizationCodeResult:
        raise LoginNeeded(server_url)

    made: OAuthClientProvider = _silent_provider_class()(
        server_url=server_url,
        client_metadata=client_metadata(str(document.get("redirect_uri") or "http://localhost" + CALLBACK_PATH)),
        storage=SecretTokenStorage(server_url),
        redirect_handler=no_page,
        callback_handler=no_answer,
        client_metadata_url=client_metadata_url(),
    )
    _providers[key] = made
    return made


def needs_login(exc: BaseException) -> bool:
    """Whether a connection failed for want of a sign-in (401, or LoginNeeded)."""
    seen: List[BaseException] = [exc]
    while seen:
        current = seen.pop()
        if isinstance(current, LoginNeeded):
            return True
        response = getattr(current, "response", None)
        if getattr(response, "status_code", None) == 401:
            return True
        if "401 Unauthorized" in str(current):
            return True
        seen.extend(getattr(current, "exceptions", ()) or ())
        for linked in (current.__cause__, current.__context__):
            if linked is not None and linked is not current:
                seen.append(linked)
        if len(seen) > 50:
            break
    return False


# THE SIGN-IN


@dataclass
class Flow:
    server_url: str
    return_to: str
    owner_id: str
    workspace_id: str
    created: float
    code: "asyncio.Future[AuthorizationCodeResult]"
    task: Optional["asyncio.Task[Any]"] = None
    finished: bool = field(default=False)
    # Called once when the sign-in ends without tokens: refused, cancelled
    # from the Tools page, or never finished (ADR-097: a server added by
    # "Connect" leaves the allowlist again).
    on_abandon: Optional[Callable[[], None]] = None


_flows: Dict[str, Flow] = {}


def _abandon(flow: Flow) -> None:
    if flow.task is not None and not flow.task.done():
        flow.task.cancel()
    callback, flow.on_abandon = flow.on_abandon, None
    if callback is not None and not flow.finished:
        try:
            callback()
        except Exception as exc:  # noqa: BLE001 - the sign-in is over all the same
            logger.warning("Clean-up after an abandoned MCP sign-in failed: %s", type(exc).__name__)


def _expire() -> None:
    now = time.monotonic()
    for state, flow in list(_flows.items()):
        if now - flow.created >= FLOW_SECONDS:
            _flows.pop(state, None)
            _abandon(flow)


def expire() -> None:
    """End the sign-ins nobody finished in FLOW_SECONDS."""
    _expire()


def pending(server_url: str) -> bool:
    """Whether a sign-in to this server waits for the browser."""
    _expire()
    key = _normalized(server_url)
    return any(_normalized(flow.server_url) == key for flow in _flows.values())


def _take_pending(server_url: str) -> List[Flow]:
    key = _normalized(server_url)
    taken: List[Flow] = []
    for state, flow in list(_flows.items()):
        if _normalized(flow.server_url) == key:
            _flows.pop(state, None)
            taken.append(flow)
    return taken


def cancel(server_url: str) -> bool:
    """
    The owner gave up waiting (the login was closed, or the browser never
    opened): the waiting sign-ins of this server end, and nothing is kept.
    """
    taken = _take_pending(server_url)
    for flow in taken:
        _abandon(flow)
    return bool(taken)


def flow_of(state: str) -> Optional[Flow]:
    _expire()
    return _flows.get(state)


def _describe(exc: BaseException) -> str:
    inner = getattr(exc, "exceptions", None)
    if inner:
        return _describe(inner[0])
    # A sign-in that failed behind a 401 is wrapped in LoginNeeded: the
    # reason is the error under it.
    if isinstance(exc, LoginNeeded) and exc.__cause__ is not None:
        return _describe(exc.__cause__)
    # RFC 8414 section 3.3, checked by the SDK: said in plain words.
    if "issuer mismatch" in str(exc):
        return "its sign-in server presented itself as another server (issuer mismatch), so ÆHub stopped"
    return f"{type(exc).__name__}: {exc}"[:300] if str(exc) else type(exc).__name__


async def start(
    server_url: str,
    redirect_uri: str,
    return_to: str,
    owner_id: str = "",
    workspace_id: str = "",
    on_abandon: Optional[Callable[[], None]] = None,
    client: Optional[Dict[str, Any]] = None,
    page_params: Optional[Dict[str, str]] = None,
) -> Optional[str]:
    """
    Start a sign-in. Returns the address of the server's sign-in page, where
    the browser goes next; None when the server let ÆHub in without one.

    A sign-in of the same server still waiting is replaced: its page stops
    working, and its clean-up passes to this one.

    `client` is the client information of a server that registers none by
    itself (pre-registration, ADR-097: Google); `page_params` are added to
    the sign-in page's address (Google's offline access).
    """
    from mcp.client.auth import OAuthClientProvider

    from .mcp_connection import _list_remote_tools

    _expire()
    for replaced in _take_pending(server_url):
        on_abandon = on_abandon or replaced.on_abandon
        replaced.on_abandon = None
        _abandon(replaced)
    loop = asyncio.get_running_loop()
    page: "asyncio.Future[str]" = loop.create_future()
    code: "asyncio.Future[AuthorizationCodeResult]" = loop.create_future()
    flow = Flow(server_url, return_to, owner_id, workspace_id, time.monotonic(), code, on_abandon=on_abandon)

    # A client registered for another return address cannot use this one.
    document = _document(server_url)
    # What was kept before: a start that fails leaves it as it was.
    before = json.loads(json.dumps(document))
    if document.get("redirect_uri") != redirect_uri:
        document.pop("client", None)
    if client is not None:
        document["client"] = dict(client)
    document["redirect_uri"] = redirect_uri
    _save(server_url, document)

    async def show_page(url: str) -> None:
        if page_params:
            from urllib.parse import urlencode

            url = f"{url}{'&' if urlsplit(url).query else '?'}{urlencode(page_params)}"
        state = (parse_qs(urlsplit(url).query).get("state") or [""])[0]
        if not state:
            raise OAuthFailed("The sign-in address has no state.")
        _flows[state] = flow
        if not page.done():
            page.set_result(url)

    async def wait_for_code() -> AuthorizationCodeResult:
        return await asyncio.wait_for(code, timeout=FLOW_SECONDS)

    interactive = OAuthClientProvider(
        server_url=server_url,
        client_metadata=client_metadata(redirect_uri),
        storage=SecretTokenStorage(server_url),
        redirect_handler=show_page,
        callback_handler=wait_for_code,
        client_metadata_url=None if client is not None else client_metadata_url(),
    )
    flow.task = asyncio.create_task(_list_remote_tools(server_url, auth=interactive))

    await asyncio.wait({page, flow.task}, timeout=STEP_SECONDS, return_when=asyncio.FIRST_COMPLETED)
    if page.done():
        return page.result()
    if flow.task.done():
        error = flow.task.exception()
        if error is not None:
            # Refused before any page (an unreachable server, metadata of
            # another issuer, a refused registration): nothing new is kept.
            _save(server_url, before)
            raise OAuthFailed(_describe(error))
        flow.finished = True
        return None
    flow.task.cancel()
    _save(server_url, before)
    raise OAuthFailed("The server did not start the sign-in in time.")


async def finish(state: str, code: str, issuer: Optional[str] = None) -> Flow:
    """The browser came back with a code: the SDK exchanges it for tokens."""
    from mcp.shared.auth import AuthorizationCodeResult

    flow = flow_of(state)
    if flow is None or flow.task is None:
        raise OAuthFailed("This sign-in has expired or was already used.")
    _flows.pop(state, None)
    flow.code.set_result(AuthorizationCodeResult(code=code, state=state, iss=issuer or None))
    try:
        await asyncio.wait_for(asyncio.shield(flow.task), timeout=STEP_SECONDS)
    except Exception as exc:  # noqa: BLE001 - the exchange failed: shown on the page, nothing kept
        _abandon(flow)
        raise OAuthFailed(_describe(exc)) from exc
    flow.finished = True
    flow.on_abandon = None
    document = _document(flow.server_url)
    if document.get("tokens"):
        document["signed_in_at"] = time.time()
        _save(flow.server_url, document)
    # New tokens: the next connection starts from them, not from a provider
    # that read the old ones.
    _forget_providers(flow.server_url)
    return flow


def refuse(state: str) -> Optional[Flow]:
    """The owner refused on the server's page: the waiting sign-in ends."""
    flow = _flows.pop(state, None)
    if flow is not None:
        _abandon(flow)
    return flow


__all__ = [
    "CALLBACK_PATH",
    "Flow",
    "application_type",
    "client_metadata_document",
    "client_metadata_url",
    "cancel",
    "expire",
    "pending",
    "LoginNeeded",
    "OAuthFailed",
    "SecretTokenStorage",
    "finish",
    "flow_of",
    "forget",
    "needs_login",
    "provider",
    "refuse",
    "secret_name",
    "sign_in_details",
    "signed_in",
    "start",
    "storage_place",
]
