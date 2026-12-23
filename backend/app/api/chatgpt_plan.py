"""
@file backend/app/api/chatgpt_plan.py
@description The owner's ChatGPT plan as a model provider (ADR-092), from SETTINGS.

GET    /api/models/chatgpt          connected or not, the account, plan use,
                                    the last limit the plan reported
POST   /api/models/chatgpt/connect  start "Continue with ChatGPT": the
                                    address of OpenAI's page (owner only)
GET    /auth/callback               where OpenAI sends the browser back
DELETE /api/models/chatgpt          disconnect (owner only)

OpenAI only accepts a loopback callback, `http://127.0.0.1:<port>/auth/
callback`, so the sign-in works where the browser reaches this API on this
computer (the desktop app, Docker, or a Tailcat forward to 127.0.0.1); not
from a codespace's public address. The callback is outside /api/: the
session cookie belongs to `localhost`, and the browser comes back to
127.0.0.1. The one-time `state` of the attempt is what ties it to the
owner. Connecting and disconnecting are written to the audit chain; the
tokens never are.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from pydantic import BaseModel, Field

from app.api.callback_url import LOOPBACK_HOSTS, return_origin, sign_in_error, sign_in_result
from app.api.connection_audit import audit_connection
from app.api.guards import require_admin
from app.api.plan_login import PlanLimit
from app.api.shapes import Shape
from app.core.security import Principal, resolve_principal
from app.llm_config import chatgpt_plan

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/models/chatgpt", tags=["settings"])
_ADMIN_ONLY = "Only the owner can connect the ChatGPT plan."
callback_router = APIRouter(tags=["settings"])

RETURN_PATH = "/control-plane/settings"


class ChatGPTConnectRequest(BaseModel):
    origin: str = Field(default="", max_length=300)


class ChatGPTLimit(PlanLimit):
    pass


class ChatGPTUsageWindow(Shape):
    name: str
    used_percent: Optional[float]
    window_minutes: Optional[int]
    resets_in_seconds: Optional[int]


class ChatGPTPlan(Shape):
    connected: bool
    email: Optional[str]
    plan_usage: bool
    storage: str
    limit: Optional[ChatGPTLimit]
    windows: List[ChatGPTUsageWindow]
    windows_at: Optional[float]
    usage_page: str


class ChatGPTConnect(Shape):
    url: str


class ChatGPTDisconnected(Shape):
    disconnected: bool
    revoked: bool


def _audit(owner_id: str, workspace_id: str, action: str, detail: Dict[str, Any]) -> None:
    audit_connection(owner_id, workspace_id, f"chatgpt_plan.{action}", detail)


@router.get("", response_model=ChatGPTPlan)
async def chatgpt_plan_status(
    refresh: bool = False, principal: Principal = Depends(resolve_principal)
) -> Dict[str, Any]:
    del principal
    # The plan's windows, as the Codex CLI reads them (ADR-120); cached.
    if chatgpt_plan.signed_in():
        await chatgpt_plan.read_usage(refresh)
    return chatgpt_plan.status()


@router.post("/connect", response_model=ChatGPTConnect)
async def chatgpt_connect(
    body: ChatGPTConnectRequest, request: Request, principal: Principal = Depends(resolve_principal)
) -> Dict[str, Any]:
    require_admin(principal, _ADMIN_ONLY)
    # After the sign-in the browser goes back only to one of our pages (ADR-064).
    origin = return_origin(request, body.origin)

    # OpenAI sends the browser back to 127.0.0.1 on this API's own port.
    host = (request.url.hostname or "").lower()
    port = request.url.port or (443 if request.url.scheme == "https" else 80)
    if host not in LOOPBACK_HOSTS or request.url.scheme != "http":
        raise HTTPException(
            status_code=422,
            detail=(
                "Continue with ChatGPT needs ÆHub opened on this computer (or through a Tailcat forward): "
                "OpenAI sends the browser back only to 127.0.0.1."
            ),
        )
    url = chatgpt_plan.start(port, origin + RETURN_PATH, principal.id, principal.workspace_id)
    return {"url": url}


@router.delete("", response_model=ChatGPTDisconnected)
async def chatgpt_disconnect(principal: Principal = Depends(resolve_principal)) -> Dict[str, Any]:
    require_admin(principal, _ADMIN_ONLY)
    if not chatgpt_plan.signed_in():
        raise HTTPException(status_code=404, detail="The ChatGPT plan is not connected.")
    revoked = await chatgpt_plan.sign_out()
    await asyncio.to_thread(_audit, principal.id, principal.workspace_id, "disconnect", {"revoked": revoked})
    return {"disconnected": True, "revoked": revoked}


@callback_router.get(chatgpt_plan.CALLBACK_PATH, response_model=None, include_in_schema=False)
async def chatgpt_callback(
    state: str = Query(default="", max_length=200),
    code: str = Query(default="", max_length=4000),
    client_id: str = Query(default="", max_length=300),
    error: str = Query(default="", max_length=200),
) -> HTMLResponse | RedirectResponse:
    attempt = chatgpt_plan.flow_of(state)
    if attempt is None:
        return sign_in_error("ChatGPT", "This ChatGPT sign-in has expired or was already used.")
    if error or not code:
        chatgpt_plan.refuse(state)
        return sign_in_result("ChatGPT", attempt.return_to, "refused")
    try:
        used = await chatgpt_plan.finish(state, code, client_id or None)
    except chatgpt_plan.SignInFailed as exc:
        return sign_in_error("ChatGPT", f"The ChatGPT sign-in did not complete: {exc}")
    plan_usage = bool(chatgpt_plan.status()["plan_usage"])
    await asyncio.to_thread(_audit, used.owner_id, used.workspace_id, "connect", {"plan_usage": plan_usage})
    return sign_in_result("ChatGPT", used.return_to, "connected" if plan_usage else "no_plan_usage")


__all__ = ["callback_router", "router"]
