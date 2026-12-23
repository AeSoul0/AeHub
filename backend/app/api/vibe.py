"""
@file backend/app/api/vibe.py
@description The owner's Mistral plan through the Vibe program (ADR-101),
from SETTINGS.

GET  /api/models/vibe         installed or not, its version, with a key to
                              answer with or not, the last refusal, and the
                              sign-in command (`refresh=true` asks Vibe
                              again)
POST /api/models/vibe/login   start provider-owned sign-in (vibe-acp browser-auth or vibe --setup)
DELETE /api/models/vibe       stop using the plan in ÆHub; Vibe stays signed in
"""

from __future__ import annotations

import logging
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, Request

from app.api.plan_login import PlanDisconnected, PlanLimit, PlanLogin, PlanStatus, disconnect, plan_status, sign_in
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


class VibeStatus(PlanStatus[VibeCheck, Any, VibeLimit]):
    pass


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


class VibeDisconnected(PlanDisconnected):
    pass


@router.delete("", response_model=VibeDisconnected)
async def vibe_disconnect(principal: Principal = Depends(resolve_principal)) -> Dict[str, Any]:
    return await disconnect(principal, vibe, forbidden="Only the owner can disconnect the plan.", logger=logger)


__all__ = ["router"]
