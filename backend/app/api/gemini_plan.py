"""
@file backend/app/api/gemini_plan.py
@description The owner's Gemini plan through the Antigravity CLI (ADR-102),
from SETTINGS.

GET  /api/models/gemini-plan         installed or not, its version, with a
                                     sign-in cached or not, the plan's quota
                                     windows, the last refusal, and how to
                                     sign in (`refresh=true` asks the program
                                     again)
POST /api/models/gemini-plan/login   start provider-owned sign-in (agy login)
DELETE /api/models/gemini-plan       stop using the plan in ÆHub; Antigravity stays signed in
"""

from __future__ import annotations

import logging
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, Request

from app.api.plan_login import PlanDisconnected, PlanLimit, PlanLogin, PlanStatus, disconnect, plan_status, sign_in
from app.api.shapes import Shape
from app.core.security import Principal, resolve_principal
from app.llm_config import gemini_plan

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/models/gemini-plan", tags=["settings"])


class GeminiPlanCheck(Shape):
    installed: bool
    version: Optional[str]
    signed_in: Optional[bool]
    error: Optional[str]


class GeminiPlanWindow(Shape):
    name: str
    used_percent: float
    window_minutes: Optional[int]
    resets_in_seconds: Optional[float]


class GeminiPlanLimit(PlanLimit):
    pass


class GeminiPlanStatus(PlanStatus[GeminiPlanCheck, GeminiPlanWindow, GeminiPlanLimit]):
    pass


class GeminiPlanLogin(PlanLogin):
    pass


@router.get("", response_model=GeminiPlanStatus)
async def gemini_plan_status(
    refresh: bool = False, principal: Principal = Depends(resolve_principal)
) -> Dict[str, Any]:
    del principal
    return await plan_status(gemini_plan, refresh)


@router.post("/login", response_model=GeminiPlanLogin)
async def gemini_plan_login(request: Request, principal: Principal = Depends(resolve_principal)) -> Dict[str, Any]:
    return await sign_in(
        request,
        principal,
        gemini_plan,
        arguments=gemini_plan.LOGIN_COMMAND,
        label="the Gemini plan",
        forbidden="Only the owner can sign the Gemini plan in.",
        missing="The Antigravity CLI is not installed.",
        logger=logger,
    )


class GeminiPlanDisconnected(PlanDisconnected):
    pass


@router.delete("", response_model=GeminiPlanDisconnected)
async def gemini_plan_disconnect(principal: Principal = Depends(resolve_principal)) -> Dict[str, Any]:
    return await disconnect(principal, gemini_plan, forbidden="Only the owner can disconnect the plan.", logger=logger)


__all__ = ["router"]
