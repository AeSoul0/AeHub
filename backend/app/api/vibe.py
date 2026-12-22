"""
@file backend/app/api/vibe.py
@description The owner's Mistral plan through the Vibe program (ADR-101),
from SETTINGS.

GET  /api/models/vibe         installed or not, its version, with a key to
                              answer with or not, the last refusal, and the
                              sign-in command (`refresh=true` asks Vibe
                              again)
POST /api/models/vibe/login   start provider-owned sign-in (vibe-acp browser-auth or vibe --setup)

Only the owner can start a local login. Remote clients receive the command
to run on the provider's host. Credentials stay with the official program.
"""

from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, Request

from app.api.plan_login import PlanLimit, PlanLogin, plan_status, sign_in
from app.api.shapes import Shape
from app.core.security import Principal, resolve_principal
from app.llm_config import vibe

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/models/vibe", tags=["settings"])


class VibeCheck(Shape):
    installed: bool
    version: Optional[str]
    signed_in: bool
    error: Optional[str]


class VibeLimit(PlanLimit):
    pass


class VibeStatus(Shape):
    check: VibeCheck
    windows: List[Any]
    windows_at: Optional[float]
    limit: Optional[VibeLimit]
    usage_page: str
    install_page: str
    login_command: str


class VibeLogin(PlanLogin):
    pass


@router.get("", response_model=VibeStatus)
async def vibe_status(refresh: bool = False, principal: Principal = Depends(resolve_principal)) -> Dict[str, Any]:
    del principal
    return await plan_status(vibe, refresh)


@router.post("/login", response_model=VibeLogin)
async def vibe_login(request: Request, principal: Principal = Depends(resolve_principal)) -> Dict[str, Any]:
    return await sign_in(
        request,
        principal,
        vibe,
        arguments=vibe.LOGIN_COMMAND,
        label="Vibe",
        forbidden="Only the owner can sign Vibe in.",
        missing="Vibe is not installed.",
        logger=logger,
    )


__all__ = ["router"]
