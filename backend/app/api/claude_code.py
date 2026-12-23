"""
@file backend/app/api/claude_code.py
@description The owner's Claude plan through Claude Code (ADR-100), from SETTINGS.

GET  /api/models/claude-code         installed or not, its version, signed in
                                     with a Claude plan or not, the plan's
                                     windows last reported, the last refusal,
                                     and the sign-in command (`refresh=true`
                                     asks Claude Code again)
POST /api/models/claude-code/login   start provider-owned sign-in (claude auth login --claudeai)
DELETE /api/models/claude-code       stop using the plan in ÆHub; Claude Code stays signed in
"""

from __future__ import annotations

import logging
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, Request

from app.api.plan_login import LINUX_TERMINALS as LINUX_TERMINALS
from app.api.plan_login import LOOPBACK_HOSTS as LOOPBACK_HOSTS
from app.api.plan_login import PlanDisconnected, PlanLimit, PlanLogin, PlanStatus, disconnect, plan_status, sign_in
from app.api.plan_login import terminal_command as terminal_command
from app.api.shapes import Shape
from app.core.security import Principal, resolve_principal
from app.llm_config import claude_code

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/models/claude-code", tags=["settings"])


class ClaudeCodeCheck(Shape):
    installed: bool
    version: Optional[str]
    signed_in: bool
    auth_method: Optional[str]
    plan: bool
    error: Optional[str]


class ClaudeCodeWindow(Shape):
    name: str
    used_percent: Optional[float]
    window_minutes: Optional[int]
    resets_in_seconds: Optional[int]
    status: str


class ClaudeCodeLimit(PlanLimit):
    pass


class ClaudeCodeStatus(PlanStatus[ClaudeCodeCheck, ClaudeCodeWindow, ClaudeCodeLimit]):
    pass


class ClaudeCodeLogin(PlanLogin):
    pass


@router.get("", response_model=ClaudeCodeStatus)
async def claude_code_status(
    refresh: bool = False, principal: Principal = Depends(resolve_principal)
) -> Dict[str, Any]:
    del principal
    return await plan_status(claude_code, refresh)


@router.post("/login", response_model=ClaudeCodeLogin)
async def claude_code_login(request: Request, principal: Principal = Depends(resolve_principal)) -> Dict[str, Any]:
    return await sign_in(
        request,
        principal,
        claude_code,
        arguments=claude_code.LOGIN_COMMAND,
        label="Claude Code",
        forbidden="Only the owner can sign Claude Code in.",
        missing="Claude Code is not installed.",
        logger=logger,
    )


class ClaudeCodeDisconnected(PlanDisconnected):
    pass


@router.delete("", response_model=ClaudeCodeDisconnected)
async def claude_code_disconnect(principal: Principal = Depends(resolve_principal)) -> Dict[str, Any]:
    return await disconnect(principal, claude_code, forbidden="Only the owner can disconnect the plan.", logger=logger)


__all__ = ["router", "terminal_command"]
