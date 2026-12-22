"""
@file backend/app/api/google.py
@description The owner's Google account on STRUMENTI (N4, ADR-046).

GET    /api/google            whether the client keys are there, the account,
                              the redirect address to register at Google
                              (owner only)
POST   /api/google/connect    the URL of Google's consent page (owner only)
GET    /api/google/callback   where Google sends the browser back with a
                              one-time code; the state of the connection is
                              its proof, so it needs no session
DELETE /api/google            revoke the token and forget it (owner only)

Connecting and disconnecting are written to the audit chain. No tool runs
here: the agents use the account through the google skill and the Tool
Gateway.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any, Dict, List, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from pydantic import BaseModel

from app.api.callback_url import callback_url, desktop_done, return_origin, sign_in_error, sign_in_result
from app.api.connection_audit import audit_connection
from app.api.guards import require_admin
from app.api.shapes import Shape
from app.core.security import Principal, resolve_principal
from app.google import oauth

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/google", tags=["google"])
_ADMIN_ONLY = "Only the owner can manage the Google account."

RETURN_PATH = "/control-plane/tools"


def redirect_uri(request: Request) -> str:
    """The address Google sends the browser back to: AEHUB_GOOGLE_REDIRECT_URI, else this API's own."""
    return callback_url(request, oauth.CALLBACK_PATH, "AEHUB_GOOGLE_REDIRECT_URI", "Google")


def _audit(owner_id: str, workspace_id: str, action: str, detail: Dict[str, Any]) -> None:
    audit_connection(owner_id, workspace_id, f"google.{action}", detail)


class GoogleStatus(Shape):
    client_configured: bool
    connected: bool
    account: Optional[str]
    token_source: Optional[Literal["keyring", "environment", "memory"]]
    problem: Optional[str]
    redirect_uri: str
    scopes: List[str]
    # Only once, and only where no keyring keeps it: to save as GOOGLE_REFRESH_TOKEN.
    token_to_save: Optional[str]


class GoogleSignIn(Shape):
    # Google's consent page, where the browser goes next.
    url: str


class GoogleDisconnected(Shape):
    disconnected: bool
    # A codespace or launcher secret comes back at the next start: remove it there too.
    remove_secret: Optional[str]


@router.get("", response_model=GoogleStatus)
async def google_status(request: Request, principal: Principal = Depends(resolve_principal)) -> Dict[str, Any]:
    require_admin(principal, _ADMIN_ONLY)
    connected = bool(oauth.client_configured() and oauth.refresh_token())
    account = oauth.account()
    problem = None
    if connected and account is None:
        from app.google import api

        try:
            account = await api.profile()
        except (oauth.GoogleNotConnected, oauth.GoogleError) as exc:
            problem = str(exc)
        except Exception as exc:  # noqa: BLE001 - Google unreachable: the page says so
            problem = f"Google is not reachable: {exc}"
    return {
        "client_configured": oauth.client_configured(),
        "connected": connected,
        "account": account,
        "token_source": oauth.token_source(),
        "problem": problem,
        "redirect_uri": redirect_uri(request),
        "scopes": list(oauth.SCOPES),
        # Only once, and only where no keyring keeps it: to save as GOOGLE_REFRESH_TOKEN.
        "token_to_save": oauth.take_token_to_show(),
    }


class ConnectRequest(BaseModel):
    origin: str = ""


@router.post("/connect", response_model=GoogleSignIn)
async def google_connect(
    body: ConnectRequest, request: Request, principal: Principal = Depends(resolve_principal)
) -> Dict[str, str]:
    require_admin(principal, _ADMIN_ONLY)
    # The page's own origin (checked by the origin guard for this POST).
    origin = return_origin(request, body.origin)
    try:
        url = oauth.start(redirect_uri(request), origin + RETURN_PATH, principal.id, principal.workspace_id)
    except oauth.GoogleNotConnected as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return {"url": url}


@router.get("/callback", response_model=None)
async def google_callback(
    state: str = Query(default="", max_length=200),
    code: str = Query(default="", max_length=2000),
    error: str = Query(default="", max_length=200),
) -> HTMLResponse | RedirectResponse:
    flow = oauth.flow_of(state)
    if flow is None:
        return sign_in_error("Google", "This Google link has expired or was already used.")
    if error or not code:
        # Refused at Google: the flow expires by itself; Connect starts another.
        return sign_in_result("Google", flow.return_to, "refused")
    try:
        target, used = await oauth.finish(state, code)
    except (oauth.GoogleNotConnected, oauth.GoogleError) as exc:
        return sign_in_error("Google", str(exc))
    account = None
    try:
        from app.google import api

        account = await api.profile()
    except Exception as exc:  # noqa: BLE001 - connected all the same; the page shows the problem
        logger.warning("Google profile not read: %s", exc)
    await asyncio.to_thread(
        _audit, used.owner_id, used.workspace_id, "connect", {"account": account, "scopes": list(oauth.SCOPES)}
    )
    return desktop_done("Google", True) or RedirectResponse(target, status_code=303)


@router.delete("", response_model=GoogleDisconnected)
async def google_disconnect(principal: Principal = Depends(resolve_principal)) -> Dict[str, Any]:
    require_admin(principal, _ADMIN_ONLY)
    account = oauth.account()
    from_environment = oauth.token_source() == "environment"
    await oauth.disconnect()
    await asyncio.to_thread(_audit, principal.id, principal.workspace_id, "disconnect", {"account": account})
    return {
        "disconnected": True,
        # A codespace or launcher secret comes back at the next start: remove it there too.
        "remove_secret": oauth.REFRESH_TOKEN if from_environment else None,
    }


__all__ = ["router"]
