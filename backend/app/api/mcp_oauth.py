"""
@file backend/app/api/mcp_oauth.py
@description OAuth sign-in to an allowed MCP server (ADR-086), from the Tools page.

POST   /api/tools/mcp/oauth/connect    start a sign-in: the address of the
                                       server's sign-in page (owner only)
GET    /api/tools/mcp/oauth/callback   where that page sends the browser back
DELETE /api/tools/mcp/oauth            sign out of a server (owner only)

Only a server of the allowlist, and only one without a fixed token for its
host (AEHUB_MCP_TOKENS): the fixed token wins. Signing in and out are
written to the audit chain; the tokens never are.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from pydantic import BaseModel, Field

from app.api.callback_url import callback_url, return_origin, sign_in_error, sign_in_result
from app.api.connection_audit import audit_connection
from app.api.guards import require_admin
from app.api.shapes import Shape
from app.core.security import Principal, resolve_principal
from app.skills import mcp_oauth

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/tools/mcp/oauth", tags=["tools"])
_ADMIN_ONLY = "Only the owner can sign in to MCP servers."

RETURN_PATH = "/control-plane/tools"


class McpSignInRequest(BaseModel):
    url: str = Field(min_length=1, max_length=2000)
    origin: str = Field(default="", max_length=300)


class McpSignIn(Shape):
    # The server's sign-in page, where the browser goes next; None when the
    # server let ÆHub in without one.
    url: Optional[str]
    signed_in: bool


class McpSignedOut(Shape):
    signed_out: bool


def _allowed_server(url: str) -> str:
    from app.skills.mcp_bridge import configured_mcp_servers, is_mcp_server_allowed, transport_problem
    from app.skills.mcp_servers import token_for

    if not is_mcp_server_allowed(url):
        raise HTTPException(status_code=404, detail="That server is not in the MCP allowlist.")
    problem = transport_problem(url)
    if problem:
        raise HTTPException(status_code=422, detail=problem)
    if token_for(url) is not None:
        raise HTTPException(status_code=409, detail="This server already has a fixed token (AEHUB_MCP_TOKENS).")
    # The URL as the allowlist spells it.
    for configured in configured_mcp_servers():
        if configured.strip().rstrip("/").lower() == url.strip().rstrip("/").lower():
            return configured.strip()
    return url.strip()


def _audit(owner_id: str, workspace_id: str, action: str, server_url: str) -> None:
    audit_connection(owner_id, workspace_id, f"mcp.oauth.{action}", {"server": server_url})


async def _refresh() -> None:
    from app.skills.mcp_bridge import refresh_mcp_servers

    try:
        await refresh_mcp_servers()
    except Exception as exc:  # noqa: BLE001 - signed in all the same; the Tools page shows the server's state
        logger.warning("MCP servers not refreshed after a sign-in change: %s", exc)


@router.post("/connect", response_model=McpSignIn)
async def mcp_sign_in(
    body: McpSignInRequest, request: Request, principal: Principal = Depends(resolve_principal)
) -> Dict[str, Any]:
    require_admin(principal, _ADMIN_ONLY)
    server = _allowed_server(body.url)
    # The page's own origin (checked by the origin guard for this POST).
    origin = return_origin(request, body.origin)

    redirect = callback_url(request, mcp_oauth.CALLBACK_PATH, "AEHUB_MCP_REDIRECT_URI", "MCP")
    try:
        page = await mcp_oauth.start(server, redirect, origin + RETURN_PATH, principal.id, principal.workspace_id)
    except mcp_oauth.OAuthFailed as exc:
        raise HTTPException(status_code=502, detail=f"The server's sign-in did not start: {exc}") from exc

    if page is None:
        await _refresh()
    return {"url": page, "signed_in": mcp_oauth.signed_in(server)}


@router.get("/callback", response_model=None)
async def mcp_sign_in_callback(
    state: str = Query(default="", max_length=200),
    code: str = Query(default="", max_length=4000),
    error: str = Query(default="", max_length=200),
    iss: str = Query(default="", max_length=500),
) -> HTMLResponse | RedirectResponse:
    flow = mcp_oauth.flow_of(state)
    if flow is None:
        return sign_in_error("MCP", "This MCP sign-in has expired or was already used.")
    if error or not code:
        mcp_oauth.refuse(state)
        return sign_in_result("MCP", flow.return_to, "refused")
    try:
        used = await mcp_oauth.finish(state, code, iss or None)
    except mcp_oauth.OAuthFailed as exc:
        return sign_in_error("MCP", f"The MCP sign-in did not complete: {exc}")
    await asyncio.to_thread(_audit, used.owner_id, used.workspace_id, "sign_in", used.server_url)
    await _refresh()
    return sign_in_result("MCP", used.return_to, "signed_in")


@router.delete("", response_model=McpSignedOut)
async def mcp_sign_out(
    url: str = Query(min_length=1, max_length=2000), principal: Principal = Depends(resolve_principal)
) -> Dict[str, Any]:
    require_admin(principal, _ADMIN_ONLY)
    from app.skills.mcp_bridge import is_mcp_server_allowed

    # A server left out of the allowlist can still be signed out of.
    server = url.strip()
    if not mcp_oauth.signed_in(server) and not is_mcp_server_allowed(server):
        raise HTTPException(status_code=404, detail="Not signed in to that server.")
    mcp_oauth.forget(server)
    await asyncio.to_thread(_audit, principal.id, principal.workspace_id, "sign_out", server)
    await _refresh()
    return {"signed_out": True}


__all__ = ["router"]
