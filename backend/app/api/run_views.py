"""
@file backend/app/api/run_views.py
@description What the Runs page reads of a run (roadmap M4, F2): the live
runs with their totals and limits, the history with its filters, one run
with its steps and observations, and its timeline from the flight
recorder. The endpoints are in runs.py.
"""

from __future__ import annotations

import json
import logging
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any, Dict, Iterator, List, Optional

from fastapi import HTTPException

from app.agent_engine.control import RunLimits, run_registry, usage_view
from app.agent_engine.events import EventDispatcher
from app.contracts.models import AgentRunStatus
from app.core.clock import utc_now
from app.core.messages import translate, translate_detail
from app.core.security import Principal
from app.skills.plan_skill import STATUSES as PLAN_STATUSES

if TYPE_CHECKING:
    from app.domain.models.runtime_state import AgentRun as DbAgentRun

logger = logging.getLogger(__name__)


RUN_STATUSES = {status.value for status in AgentRunStatus}


# The history and the live view show the start of the task, not all of it.
TASK_PREVIEW_CHARS = 200


# A timeline longer than this keeps its most recent events.
TIMELINE_LIMIT = 500


def limits_view(limits: RunLimits) -> Dict[str, Any]:
    """
    The per-run limits, next to which the interface shows a run's totals.
    A limit of 0 is disabled.
    """
    return {
        "max_run_cost": limits.max_run_cost,
        "max_run_seconds": limits.max_run_seconds,
        "max_failed_tool_calls": limits.max_failed_tool_calls,
        "max_files_modified": limits.max_files_modified,
        "max_subagents": limits.max_subagents,
        "monthly_budget": limits.monthly_budget,
    }


def _children(db: Any, row: Any, workspace_id: str) -> List[Dict[str, Any]]:
    """
    The subagents of a run, oldest first (the run tree, F8). A subagent
    shares its parent's session, so only that session is read.
    """
    from app.domain.models.runtime_state import AgentRun as DbAgentRun

    children: List[Dict[str, Any]] = []
    rows = (
        db.query(DbAgentRun)
        .filter(DbAgentRun.session_id == row.session_id, DbAgentRun.id != row.id)
        .order_by(DbAgentRun.created_at.asc())
        .yield_per(100)
    )

    for child in rows:
        snapshot = _snapshot(child)

        if snapshot is None or snapshot.get("parent_run_id") != row.id or snapshot.get("workspace_id") != workspace_id:
            continue

        task = worker_context(snapshot).get("task")
        usage = snapshot.get("usage") or {}

        children.append(
            {
                "run_id": child.id,
                "role": task.get("role") if isinstance(task, dict) else None,
                "status": str(child.status).lower(),
                "task": _task_preview(task),
                "cost": round(float(usage.get("cost") or 0.0), 6),
                "created_at": child.created_at.isoformat() if child.created_at else None,
            }
        )

    return children


def _snapshot(row: Any) -> Optional[Dict[str, Any]]:
    try:
        snapshot = json.loads(row.input_data)
    except (TypeError, ValueError):
        return None

    return snapshot if isinstance(snapshot, dict) else None


def run_result(row: Any) -> Any:
    """Older runs can store the answer as plain text instead of JSON."""
    try:
        return json.loads(row.result) if row.result is not None else None
    except (TypeError, ValueError):
        return row.result


def worker_context(snapshot: Dict[str, Any]) -> Dict[str, Any]:
    return (snapshot.get("current_state") or {}).get("worker_context") or {}


def _plan_of(plan: Dict[str, Any]) -> List[Dict[str, str]]:
    """The steps of the run's plan (N7), as saved with the run."""
    return [
        {
            "text": str(step.get("text", "")),
            # A status the plan skill does not know is shown as still to do.
            "status": str(step.get("status")) if step.get("status") in PLAN_STATUSES else "pending",
            "note": str(step.get("note", "")),
        }
        for step in plan.get("steps") or []
        if isinstance(step, dict)
    ]


def _estimate_of(plan: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """The estimate written with the run's first plan (Z4), when there is one."""
    estimate = plan.get("estimate")
    if not isinstance(estimate, dict):
        return None
    try:
        return {
            "cost_usd": float(estimate.get("cost_usd") or 0.0),
            "seconds": float(estimate.get("seconds") or 0.0),
            "steps": int(estimate.get("steps") or 0),
        }
    except (TypeError, ValueError):
        return None


def _task_preview(task: Any) -> Optional[str]:
    if isinstance(task, dict):
        task = task.get("description")
    return _preview(task, TASK_PREVIEW_CHARS) if isinstance(task, str) else None


def saved_snapshots(run_ids: List[str]) -> Dict[str, Dict[str, Any]]:
    """Read the persisted state in one query, without loading run results."""
    if not run_ids:
        return {}

    from app.core.db import SessionLocal
    from app.domain.models.runtime_state import AgentRun as Run

    with SessionLocal() as db:
        rows = db.query(Run.id, Run.input_data, Run.role, Run.status).filter(Run.id.in_(run_ids))
        return {
            row.id: {**snapshot, "role": row.role, "status": str(row.status).lower()}
            for row in rows.yield_per(100)
            if (snapshot := _snapshot(row)) is not None
        }


def workspace_runs_since(workspace_id: str, since: datetime) -> Iterator[tuple[DbAgentRun, Dict[str, Any]]]:
    """Stream valid snapshots newest first for both history and usage."""
    from sqlalchemy.orm import defer

    from app.core.db import SessionLocal
    from app.domain.models.runtime_state import AgentRun as Run

    with SessionLocal() as db:
        rows = db.query(Run).options(defer(Run.result)).filter(Run.created_at >= since).order_by(Run.created_at.desc())
        for row in rows.yield_per(100):
            snapshot = _snapshot(row)
            if snapshot is not None and snapshot.get("workspace_id") == workspace_id:
                yield row, snapshot


def live_view(principal: Principal) -> Dict[str, Any]:
    from sqlalchemy.exc import SQLAlchemyError

    from app.agent_engine.runtime_limits import live_usage

    active = run_registry.active(principal.workspace_id)
    try:
        snapshots = saved_snapshots([live.run_id for live in active])
    except SQLAlchemyError as exc:
        logger.warning("Live runs shown without their saved state: %s", exc)
        snapshots = {}
    runs = []

    for live in active:
        snapshot = snapshots.get(live.run_id) or {}
        context = worker_context(snapshot)
        plan = context.get("plan") or {}

        runs.append(
            {
                "run_id": live.run_id,
                "parent_run_id": snapshot.get("parent_run_id"),
                "session_id": live.session_id,
                "principal_id": live.principal_id,
                "role": snapshot.get("role"),
                "status": snapshot.get("status"),
                "task": _task_preview(context.get("task")),
                "plan": _plan_of(plan),
                "estimate": _estimate_of(plan),
                "started_at": live.started_at.isoformat(),
                "cancelling": bool(getattr(live.token, "is_cancelled", False)),
                "usage": live_usage(live.run_id, snapshot.get("usage") or {}),
            }
        )

    return {
        "halted": run_registry.halted,
        "halt_reason": run_registry.halt_reason,
        "limits": limits_view(RunLimits.from_env()),
        "runs": runs,
    }


def run_history(
    principal: Principal,
    days: int = 30,
    status: Optional[str] = None,
    query: Optional[str] = None,
    subagents: bool = True,
    limit: int = 50,
    offset: int = 0,
) -> Dict[str, Any]:
    """
    Runs of the workspace, newest first, filtered by status (comma
    separated) and text in the task or the run id; without `subagents`,
    only the runs the user started.
    """
    statuses = {item.strip().lower() for item in (status or "").split(",") if item.strip()}
    unknown = statuses - RUN_STATUSES

    if unknown:
        raise HTTPException(status_code=422, detail=f"Unknown run status: {', '.join(sorted(unknown))}.")

    needle = (query or "").strip().lower()
    since = utc_now() - timedelta(days=days)
    matches: List[Dict[str, Any]] = []

    total = 0
    for row, snapshot in workspace_runs_since(principal.workspace_id, since):
        row_status = str(row.status).lower()

        if statuses and row_status not in statuses:
            continue

        if not subagents and snapshot.get("parent_run_id"):
            continue

        task_data = worker_context(snapshot).get("task")
        task = _task_preview(task_data)

        if needle and needle not in row.id.lower() and needle not in (task or "").lower():
            continue

        total += 1
        if total <= offset or len(matches) >= limit:
            continue

        usage = snapshot.get("usage") or {}

        matches.append(
            {
                "run_id": row.id,
                "parent_run_id": snapshot.get("parent_run_id"),
                "session_id": row.session_id,
                "role": row.role,
                # The worker role chosen for the command or the subagent (F8).
                "chosen_role": task_data.get("role") if isinstance(task_data, dict) else None,
                "status": row_status,
                "task": task,
                "created_at": row.created_at.isoformat() if row.created_at else None,
                "updated_at": row.updated_at.isoformat() if row.updated_at else None,
                "error": translate(row.error),
                "usage": usage_view(usage, float(usage.get("active_seconds") or 0.0)),
            }
        )

    return {"total": total, "limit": limit, "offset": offset, "runs": matches}


# Observation contents can be whole web pages; the run view shows a preview.
OBSERVATION_PREVIEW_CHARS = 1000


def _preview(value: Any, limit: int = OBSERVATION_PREVIEW_CHARS) -> str:
    text = value if isinstance(value, str) else json.dumps(value, default=str)

    if len(text) <= limit:
        return text

    return text[:limit] + "…"


def run_detail(run_id: str, workspace_id: str) -> Dict[str, Any] | None:
    """
    Everything the Control Plane shows about one run of a workspace, or
    None when the run does not exist there.
    """
    from app.api.audit import audit_entry
    from app.core.db import SessionLocal
    from app.domain.models.audit import AuditLog
    from app.domain.models.runtime_state import AgentRun as DbAgentRun

    with SessionLocal() as db:
        row = db.query(DbAgentRun).filter(DbAgentRun.id == run_id).first()

        if row is None:
            return None
        snapshot = _snapshot(row)
        if snapshot is None or snapshot.get("workspace_id") != workspace_id:
            return None

        audit_rows = (
            db.query(AuditLog)
            .filter(AuditLog.run_id == run_id, AuditLog.workspace_id == workspace_id)
            .order_by(AuditLog.timestamp.asc())
            .all()
        )
        audit = [audit_entry(audit_row) for audit_row in audit_rows]

        state = snapshot.get("current_state") or {}
        context = state.get("worker_context") or {}
        plan = context.get("plan") or {}
        task = context.get("task")
        if isinstance(task, dict):
            task = {key: value for key, value in task.items() if key != "recovery"}
            if task.get("attachments"):
                task["attachments"] = [file["name"] for file in task["attachments"]]
        subagents = _children(db, row, workspace_id)

        return {
            "run_id": row.id,
            "parent_run_id": snapshot.get("parent_run_id"),
            "session_id": row.session_id,
            "principal_id": row.principal_id,
            "role": row.role,
            "status": str(row.status).lower(),
            "created_at": row.created_at.isoformat() if row.created_at else None,
            "updated_at": row.updated_at.isoformat() if row.updated_at else None,
            "task": task,
            "plan": _plan_of(plan),
            "estimate": _estimate_of(plan),
            "attempts": snapshot.get("task_attempts", 0),
            "turn": state.get("turn"),
            "result": run_result(row),
            "error": translate(row.error),
            "errors": translate_detail(snapshot.get("errors") or []),
            "usage": snapshot.get("usage") or {},
            "untrusted_context": bool(context.get("untrusted_context")),
            # The tools the skill index picked for the run; None: all (F5).
            "exposed_tools": context.get("exposed_tools"),
            "pending_tool_call": context.get("pending_tool_call"),
            "queued_tool_calls": context.get("queued_tool_calls") or [],
            "last_feedback": state.get("last_feedback"),
            "observations": [
                {
                    "tool_call_id": observation.get("tool_call_id"),
                    "tool_name": observation.get("tool_name"),
                    "arguments": observation.get("arguments") or {},
                    "trusted": bool(observation.get("trusted")),
                    "succeeded": observation.get("succeeded", True),
                    "modified_file": observation.get("modified_file"),
                    "content": _preview(observation.get("content", "")),
                }
                for observation in context.get("observations") or []
                if isinstance(observation, dict)
            ],
            "audit": audit,
            "subagents": subagents,
        }


def run_timeline(run_id: str, workspace_id: str) -> Dict[str, Any] | None:
    """
    The recorded events of one run of a workspace and the announcements of
    its subagents, oldest first; None when the run does not exist there.
    """
    from app.core.db import SessionLocal
    from app.domain.models.runtime_state import AgentRun as DbAgentRun

    with SessionLocal() as db:
        row = db.query(DbAgentRun).filter(DbAgentRun.id == run_id).first()
        snapshot = _snapshot(row) if row is not None else None

    # A run of another workspace does not exist for this caller.
    if snapshot is None or snapshot.get("workspace_id") != workspace_id:
        return None

    events = [
        event.model_dump()
        for event in EventDispatcher().get_events_for_run(run_id, include_children=True)
        if event.workspace_id == workspace_id
    ]

    return {
        "run_id": run_id,
        "truncated": len(events) > TIMELINE_LIMIT,
        "events": events[-TIMELINE_LIMIT:],
        "limits": limits_view(RunLimits.from_env()),
    }


__all__ = ["RUN_STATUSES", "limits_view", "live_view", "run_detail", "run_history", "run_timeline"]
