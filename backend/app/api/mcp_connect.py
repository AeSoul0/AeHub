"""
@file backend/app/api/mcp_connect.py
@description Connecting an MCP service in one step (ADR-097), from the Tools page.

GET    /api/tools/mcp/services          the known services and the servers
                                        already allowed, each with its state
POST   /api/tools/mcp/services/connect  "Connect": add the server to the
                                        allowlist and start the sign-in on
                                        the service's own site (owner only)
POST   /api/tools/mcp/services/cancel   stop waiting for a sign-in (owner only)
DELETE /api/tools/mcp/services          "Disconnect": forget the tokens and
                                        take the server out of the allowlist
                                        (owner only)
PUT    /api/tools/mcp/services/google-client   keep the owner's Google OAuth
DELETE /api/tools/mcp/services/google-client   client, or forget it (owner only):
                                        Google registers no client by itself

It joins two steps that already existed: the allowlist (a setting, validated
and audited by PUT /api/settings' own code) and the OAuth sign-in of ADR-086.
A server this route added leaves the allowlist again when its sign-in ends
without tokens: refused, cancelled, or never finished. Nothing else changes:
the tokens stay in the keyring or the vault, the tools start at high risk.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any, Dict, List, Literal, Optional, Set
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field

from app.api.callback_url import callback_url, return_origin
from app.api.guards import require_admin
from app.api.shapes import Shape
from app.core.security import Principal, resolve_principal
from app.skills import mcp_catalog, mcp_oauth

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/tools/mcp/services", tags=["tools"])
_ADMIN_ONLY = "Only the owner can connect MCP services."

RETURN_PATH = "/control-plane/tools"

ServiceStatus = Literal["off", "waiting", "pending", "login", "expired", "connected", "error"]


class McpService(Shape):
    # The catalog's id; None for a server the owner added by address.
    id: Optional[str]
    name: str
    url: str
    # "google": signs in with the owner's Google client; "" otherwise.
    client: str
    # off: not connected · pending: waiting for the sign-in in the browser ·
    # login: wants a sign-in · expired: signed in once, the service no longer
    # accepts it · connected · error · waiting: not reached yet.
    status: ServiceStatus
    signed_in: bool
    # A fixed token for its host (AEHUB_MCP_TOKENS).
    token: bool
    tools: int
    error: Optional[str]
    # When the owner signed in (seconds since 1970), if ÆHub knows it.
    signed_in_at: Optional[float]
    # ÆHub renews the access by itself (the service gave a refresh token).
    renews: bool
    # When the access stops working, for a sign-in ÆHub cannot renew.
    expires_at: Optional[float]
    # The MCP version agreed with the server, once connected (ADR-097).
    protocol: Optional[str]


class McpServices(Shape):
    # Where sign-ins are kept: keyring, vault, or memory (lost at the next start).
    storage: Literal["keyring", "vault", "memory"]
    # The owner's Google client: pasted here (stored), the GOOGLE_CLIENT_*
    # keys of ADR-046 (keys), or none yet.
    google_client: Literal["stored", "keys", "none"]
    # Where Google must send the browser back: register it in the client.
    redirect_uri: str
    # Google's page that creates a personal client in one step.
    google_setup: str
    services: List[McpService]


class McpGoogleClientRequest(BaseModel):
    client_id: str = Field(min_length=1, max_length=300)
    client_secret: str = Field(min_length=1, max_length=300)


class McpGoogleClient(Shape):
    google_client: Literal["stored", "keys", "none"]


class McpConnectRequest(BaseModel):
    id: str = Field(default="", max_length=64)
    url: str = Field(default="", max_length=2000)
    origin: str = Field(default="", max_length=300)


class McpConnect(Shape):
    url: str
    # The service's sign-in page, where the browser goes next; None when no
    # sign-in is needed (a fixed token, or a server open to all).
    sign_in: Optional[str]
    status: ServiceStatus


class McpServiceRequest(BaseModel):
    url: str = Field(min_length=1, max_length=2000)


class McpCancelled(Shape):
    cancelled: bool


class McpDisconnected(Shape):
    disconnected: bool


# THE ALLOWLIST


def _store_allowlist(value: str, principal_id: str, workspace_id: str) -> None:
    """Saved as PUT /api/settings saves it: validated, audited, then applied."""
    from app.core.db import SessionLocal
    from app.core.settings_service import save_settings

    with SessionLocal() as db:
        save_settings(
            db, {"AEHUB_MCP_ALLOWED_SERVERS": value or None}, principal_id=principal_id, workspace_id=workspace_id
        )


async def _set_allowlist(value: str, principal_id: str, workspace_id: str) -> None:
    from app.core.settings_service import SettingsValidationError
    from app.skills.mcp_bridge import refresh_mcp_risks

    try:
        await asyncio.to_thread(_store_allowlist, value, principal_id, workspace_id)
    except SettingsValidationError as exc:
        raise HTTPException(
            status_code=422, detail=str(exc.errors.get("AEHUB_MCP_ALLOWED_SERVERS") or exc.errors)
        ) from exc
    refresh_mcp_risks()


async def _add(url: str, principal: Principal) -> bool:
    """Add `url` to the allowlist; whether it was not there before."""
    from app.skills.mcp_bridge import configured_mcp_servers, is_mcp_server_allowed

    if is_mcp_server_allowed(url):
        return False
    await _set_allowlist(mcp_catalog.with_server(configured_mcp_servers(), url), principal.id, principal.workspace_id)
    return True


async def _remove(url: str, principal_id: str, workspace_id: str) -> None:
    from app.skills.mcp_bridge import configured_mcp_servers, is_mcp_server_allowed

    if not is_mcp_server_allowed(url) or mcp_oauth.signed_in(url):
        return
    await _set_allowlist(mcp_catalog.without_server(configured_mcp_servers(), url), principal_id, workspace_id)
    await _refresh()


# The clean-ups of abandoned sign-ins, kept so the loop does not drop them.
_cleanups: Set["asyncio.Task[Any]"] = set()


def _remove_later(url: str, principal_id: str, workspace_id: str) -> None:
    """For a sign-in that ends without tokens (called on the event loop)."""

    async def run() -> None:
        try:
            await _remove(url, principal_id, workspace_id)
        except Exception as exc:  # noqa: BLE001 - the server stays listed; the owner can disconnect it
            logger.warning("An abandoned MCP service was not taken out of the allowlist: %s", exc)

    task = asyncio.get_running_loop().create_task(run())
    _cleanups.add(task)
    task.add_done_callback(_cleanups.discard)


async def _refresh() -> None:
    from app.skills.mcp_bridge import refresh_mcp_servers

    try:
        await refresh_mcp_servers()
    except Exception as exc:  # noqa: BLE001 - the Tools page shows each server's own state
        logger.warning("MCP servers not refreshed after a connection change: %s", exc)


# STATES


def _status(entry: Optional[Dict[str, Any]], url: str) -> ServiceStatus:
    if mcp_oauth.pending(url):
        return "pending"
    if entry is None:
        return "off"
    state = entry.get("state")
    if state == "login":
        return "expired" if entry.get("signed_in") else "login"
    if state == "connected":
        return "connected"
    if state == "error":
        return "error"
    return "waiting"


def _service(id_: Optional[str], name: str, url: str, entry: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    from app.skills.mcp_servers import token_for

    return {
        "id": id_,
        "name": name,
        "url": url,
        "client": mcp_catalog.client_kind(url),
        "status": _status(entry, url),
        "signed_in": mcp_oauth.signed_in(url),
        "token": token_for(url) is not None,
        "tools": len((entry or {}).get("tools") or []),
        "error": (entry or {}).get("error"),
        "protocol": (entry or {}).get("protocol"),
        **mcp_oauth.sign_in_details(url),
    }


def services(redirect_uri: str = "") -> Dict[str, Any]:
    from app.skills.mcp_bridge import get_skill as mcp_skill
    from app.skills.mcp_servers import _normalize_server_url, server_name

    mcp_oauth.expire()
    allowed = {_normalize_server_url(entry["url"]): entry for entry in mcp_skill().status()}
    listed = [
        _service(known.id, known.name, known.url, allowed.pop(_normalize_server_url(known.url), None))
        for known in mcp_catalog.CATALOG
    ]
    # Servers the owner added by address, in allowlist order.
    custom = [
        _service(None, entry.get("name") or server_name(entry["url"]), entry["url"], entry)
        for entry in allowed.values()
    ]
    return {
        "storage": mcp_oauth.storage_place(),
        "google_client": mcp_catalog.google_client_source(),
        "redirect_uri": redirect_uri,
        "google_setup": mcp_catalog.google_setup_url(),
        "services": custom + listed,
    }


@router.get("", response_model=McpServices)
async def list_services(request: Request, principal: Principal = Depends(resolve_principal)) -> Dict[str, Any]:
    del principal
    redirect = callback_url(request, mcp_oauth.CALLBACK_PATH, "AEHUB_MCP_REDIRECT_URI", "MCP")
    return await asyncio.to_thread(services, redirect)


# CONNECT, CANCEL, DISCONNECT


def _target(body: McpConnectRequest) -> str:
    from app.skills.mcp_bridge import transport_problem

    if body.id:
        known = mcp_catalog.service(body.id)
        if known is None:
            raise HTTPException(status_code=404, detail="Unknown MCP service.")
        return known.url
    url = body.url.strip()
    parts = urlsplit(url)
    if not url or parts.scheme not in ("http", "https") or not parts.hostname:
        raise HTTPException(status_code=422, detail="Write the server's address, starting with https://.")
    if "@" in parts.netloc or "," in url or any(ch.isspace() for ch in url):
        raise HTTPException(status_code=422, detail="That address cannot be used for an MCP server.")
    problem = transport_problem(url)
    if problem:
        raise HTTPException(status_code=422, detail=problem)
    known = mcp_catalog.service_for_url(url)
    return known.url if known else url


def _status_now(url: str) -> ServiceStatus:
    from app.skills.mcp_bridge import get_skill as mcp_skill
    from app.skills.mcp_servers import _normalize_server_url

    key = _normalize_server_url(url)
    entry = next((entry for entry in mcp_skill().status() if _normalize_server_url(entry["url"]) == key), None)
    return _status(entry, url)


@router.post("/connect", response_model=McpConnect)
async def connect_service(
    body: McpConnectRequest, request: Request, principal: Principal = Depends(resolve_principal)
) -> Dict[str, Any]:
    from app.skills.mcp_servers import token_for

    require_admin(principal, _ADMIN_ONLY)
    url = _target(body)
    origin = return_origin(request, body.origin)
    redirect = callback_url(request, mcp_oauth.CALLBACK_PATH, "AEHUB_MCP_REDIRECT_URI", "MCP")

    client = mcp_catalog.preregistered_client(url, redirect)
    if mcp_catalog.client_kind(url) == mcp_catalog.GOOGLE and client is None:
        # Asked before anything changes: the page shows the guide instead.
        raise HTTPException(
            status_code=428, detail="Google needs your OAuth client first: Tools → Connections → Google."
        )

    added = await _add(url, principal)

    # A fixed token for the host wins (ADR-086): nothing to sign in to.
    if token_for(url) is not None:
        await _refresh()
        return {"url": url, "sign_in": None, "status": _status_now(url)}

    on_abandon = (lambda: _remove_later(url, principal.id, principal.workspace_id)) if added else None
    try:
        page = await mcp_oauth.start(
            url,
            redirect,
            origin + RETURN_PATH,
            principal.id,
            principal.workspace_id,
            on_abandon=on_abandon,
            client=client,
            page_params=mcp_catalog.authorize_params(url),
        )
    except mcp_oauth.OAuthFailed as exc:
        if added:
            await _remove(url, principal.id, principal.workspace_id)
        raise HTTPException(status_code=502, detail=f"The service's sign-in did not start: {exc}") from exc

    if page is None:
        # The server let ÆHub in without a sign-in.
        await _refresh()
    return {"url": url, "sign_in": page, "status": _status_now(url)}


@router.post("/cancel", response_model=McpCancelled)
async def cancel_service(body: McpServiceRequest, principal: Principal = Depends(resolve_principal)) -> Dict[str, Any]:
    require_admin(principal, _ADMIN_ONLY)
    cancelled = mcp_oauth.cancel(body.url.strip())
    # The clean-up of a server added by "Connect" runs now, not later.
    if _cleanups:
        await asyncio.gather(*list(_cleanups), return_exceptions=True)
    return {"cancelled": cancelled}


@router.delete("", response_model=McpDisconnected)
async def disconnect_service(
    url: str = Query(min_length=1, max_length=2000), principal: Principal = Depends(resolve_principal)
) -> Dict[str, Any]:
    from app.api.mcp_oauth import _audit
    from app.skills.mcp_bridge import configured_mcp_servers, is_mcp_server_allowed

    require_admin(principal, _ADMIN_ONLY)
    server = url.strip()
    signed_in = mcp_oauth.signed_in(server)
    if not signed_in and not is_mcp_server_allowed(server):
        raise HTTPException(status_code=404, detail="That service is not connected.")
    mcp_oauth.cancel(server)
    if signed_in:
        mcp_oauth.forget(server)
        await asyncio.to_thread(_audit, principal.id, principal.workspace_id, "sign_out", server)
    if is_mcp_server_allowed(server):
        await _set_allowlist(
            mcp_catalog.without_server(configured_mcp_servers(), server), principal.id, principal.workspace_id
        )
    await _refresh()
    return {"disconnected": True}


@router.put("/google-client", response_model=McpGoogleClient)
async def set_google_client(
    body: McpGoogleClientRequest, principal: Principal = Depends(resolve_principal)
) -> Dict[str, Any]:
    from app.api.mcp_oauth import _audit

    require_admin(principal, _ADMIN_ONLY)
    client_id, secret = body.client_id.strip(), body.client_secret.strip()
    if not client_id.endswith(".apps.googleusercontent.com") or any(ch.isspace() for ch in client_id + secret):
        raise HTTPException(
            status_code=422, detail="That is not a Google OAuth client id (…apps.googleusercontent.com)."
        )
    try:
        await asyncio.to_thread(mcp_catalog.set_google_client, client_id, secret)
    except Exception as exc:  # noqa: BLE001 - the key store refused: said without the secret
        kind = type(exc).__name__
        raise HTTPException(status_code=503, detail=f"The Google client could not be kept ({kind}).") from exc
    # The client's id names it; its secret is never written down.
    await asyncio.to_thread(_audit, principal.id, principal.workspace_id, "google_client", client_id)
    return {"google_client": mcp_catalog.google_client_source()}


@router.delete("/google-client", response_model=McpGoogleClient)
async def forget_google_client(principal: Principal = Depends(resolve_principal)) -> Dict[str, Any]:
    from app.api.mcp_oauth import _audit

    require_admin(principal, _ADMIN_ONLY)
    await asyncio.to_thread(mcp_catalog.set_google_client, "", None)
    await asyncio.to_thread(_audit, principal.id, principal.workspace_id, "google_client_forgotten", "")
    return {"google_client": mcp_catalog.google_client_source()}


__all__ = ["router", "services"]
