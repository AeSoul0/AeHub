"""
@file backend/app/api/runs.py
@description Run control and spend dashboard API (roadmap M4).

POST /api/runs/{run_id}/cancel   cancel one run, live or waiting for an
                                 approval (owner or admin)
POST /api/runs/stop-all          kill switch: cancel every live run, close
                                 the runs waiting for an approval, and
                                 refuse new ones until resumed (admin)
POST /api/runs/resume            lift the kill switch (admin)
GET  /api/runs/live              live runs of the workspace with their totals,
                                 the per-run limits and the kill switch state
GET  /api/runs                   run history with filters (F2)
GET  /api/runs/stats             spend dashboard of the workspace, with what
                                 the prompt cache saved and how full the
                                 context windows got (ADR-087)
GET  /api/runs/{run_id}          one run: task, steps, observations, audit
GET  /api/runs/{run_id}/events   the run timeline from the flight recorder (F2)

The endpoints are here; what they read is built in run_views.py (live
view, history, detail, timeline) and run_stats.py (spend dashboard), and
re-exported from here.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query

from app.agent_engine.approval.manager import ApprovalClosedError, ApprovalManager
from app.agent_engine.control import run_registry
from app.api.approvals import record_decision
from app.api.run_shapes import LiveView, Resumed, RunCancelled, RunDetail, RunHistory, RunStats, RunTimeline, StoppedAll
from app.api.run_stats import LONG_RUN_CALLS, build_stats, efficiency_of
from app.api.run_views import (
    RUN_STATUSES,
    TASK_PREVIEW_CHARS,
    TIMELINE_LIMIT,
    _snapshot,
    limits_view,
    live_view,
    run_detail,
    run_history,
    run_timeline,
)
from app.core.security import Principal, resolve_principal
from app.domain.models.identity import RoleEnum

router = APIRouter(prefix="/api/runs", tags=["runs"])

_CONTROL_ROLES = {RoleEnum.ADMIN, RoleEnum.SYSTEM}


def _require_admin(principal: Principal) -> None:
    if principal.role not in _CONTROL_ROLES:
        raise HTTPException(status_code=403, detail="Only an administrator can use the global kill switch.")


# KILL SWITCH


@router.post("/{run_id}/cancel", response_model=RunCancelled)
async def cancel_run(run_id: str, principal: Principal = Depends(resolve_principal)) -> Dict[str, Any]:
    """
    Cancel a run: a live one has its model call or tool interrupted; one
    parked on an approval has the approval denied, and closes as cancelled
    without running the parked call.
    """
    live = run_registry.get(run_id)

    if live is None or live.workspace_id != principal.workspace_id:
        parked = [
            approval
            for approval in await ApprovalManager.list_pending(principal.workspace_id)
            if approval.get("run_id") == run_id
        ]

        if not parked:
            raise HTTPException(status_code=404, detail="No live or waiting run with this id in your workspace.")

        if (
            any(approval.get("requested_by") != principal.id for approval in parked)
            and principal.role not in _CONTROL_ROLES
        ):
            raise HTTPException(status_code=403, detail="Only the run owner or an administrator can cancel it.")

        await _deny_all(parked, principal)

        return {"run_id": run_id, "status": "cancelled"}

    if live.principal_id != principal.id and principal.role not in _CONTROL_ROLES:
        raise HTTPException(status_code=403, detail="Only the run owner or an administrator can cancel it.")

    run_registry.cancel(run_id, reason=f"Cancelled by {principal.id}.")

    return {"run_id": run_id, "status": "cancelling"}


@router.post("/stop-all", response_model=StoppedAll)
async def stop_all_runs(principal: Principal = Depends(resolve_principal)) -> Dict[str, Any]:
    _require_admin(principal)

    cancelled = run_registry.stop_all(reason=f"Stopped by the global kill switch ({principal.id}).")

    # The runs parked on an approval are not live: their approvals are denied
    # now, and the engine, stopped, closes them as cancelled.
    parked = await ApprovalManager.list_pending(principal.workspace_id)
    closed = await _deny_all(parked, principal)

    return {"halted": True, "cancelled_runs": cancelled + closed}


async def _deny_all(approvals: List[Dict[str, Any]], principal: Principal) -> int:
    """
    Deny these pending approvals and wait for their runs to close. Returns
    how many runs were closed; one decided meanwhile is skipped.
    """
    runs = set()

    for approval in approvals:
        try:
            decided = await record_decision(approval["id"], "deny", principal, wait=True)
        except ApprovalClosedError:
            continue

        if decided is not None and decided.get("run_id"):
            runs.add(decided["run_id"])

    return len(runs)


@router.post("/resume", response_model=Resumed)
async def resume_runs(principal: Principal = Depends(resolve_principal)) -> Dict[str, Any]:
    _require_admin(principal)

    run_registry.resume()

    return {"halted": False}


@router.get("/live", response_model=LiveView)
async def live_runs(principal: Principal = Depends(resolve_principal)) -> Dict[str, Any]:
    return live_view(principal)


# DASHBOARD


@router.get("/stats", response_model=RunStats)
async def run_stats(
    days: int = Query(default=30, ge=1, le=366), principal: Principal = Depends(resolve_principal)
) -> Dict[str, Any]:
    return build_stats(principal, days)


# HISTORY


@router.get("", response_model=RunHistory)
async def list_runs(
    days: int = Query(default=30, ge=1, le=366),
    status: Optional[str] = Query(default=None, max_length=200),
    q: Optional[str] = Query(default=None, max_length=200),
    subagents: bool = Query(default=True),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    principal: Principal = Depends(resolve_principal),
) -> Dict[str, Any]:
    return run_history(principal, days, status, q, subagents, limit, offset)


# SINGLE RUN


@router.get("/{run_id}/events", response_model=RunTimeline)
async def get_run_timeline(run_id: str, principal: Principal = Depends(resolve_principal)) -> Dict[str, Any]:
    timeline = run_timeline(run_id, principal.workspace_id)

    if timeline is None:
        raise HTTPException(status_code=404, detail="No run with this id in your workspace.")

    return timeline


# Registered after /live and /stats so those paths are not read as run ids.
@router.get("/{run_id}", response_model=RunDetail)
async def get_run(run_id: str, principal: Principal = Depends(resolve_principal)) -> Dict[str, Any]:
    detail = run_detail(run_id, principal.workspace_id)

    if detail is None:
        raise HTTPException(status_code=404, detail="No run with this id in your workspace.")

    return detail


__all__ = [
    "LONG_RUN_CALLS",
    "RUN_STATUSES",
    "TASK_PREVIEW_CHARS",
    "TIMELINE_LIMIT",
    "_snapshot",
    "build_stats",
    "efficiency_of",
    "limits_view",
    "live_view",
    "router",
    "run_detail",
    "run_history",
    "run_timeline",
]
