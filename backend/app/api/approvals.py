"""
@file backend/app/api/approvals.py
@description Human-in-the-loop approval API (spec 3.4).

GET  /api/approvals             pending requests of the caller's workspace,
                                with the arguments of the parked call
POST /api/approvals/{id}        decide one request: {"decision": "allow"|"deny"}

The decider is the authenticated Principal and must belong to the same
workspace as the request. A decided request cannot be decided again, and a
request left undecided past its TTL is denied by timeout.

After a decision the parked run is resumed in the background under the
identity of the run owner (loaded from durable state, never from the
request), so the ToolGateway re-checks the approval for the exact call.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any, Dict, List, Literal, Set

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from app.agent_engine.application import get_agent_engine
from app.agent_engine.approval.manager import ApprovalClosedError, ApprovalManager
from app.agent_engine.runtime import AgentRuntime
from app.agent_engine.state.manager import AgentStateManager
from app.api.run_shapes import ApprovalRequest, PendingApproval
from app.api.run_views import saved_snapshots, worker_context
from app.core.event_bus import event_bus
from app.core.messages import translate
from app.core.security import Principal, resolve_principal
from app.domain.models.identity import RoleEnum

router = APIRouter(prefix="/api/approvals", tags=["approvals"])

# Strong references keep background resumes alive until they finish.
_resume_tasks: Set[asyncio.Task[Any]] = set()


logger = logging.getLogger(__name__)


class ApprovalDecision(BaseModel):
    """
    Body of a decision request.
    """

    decision: Literal["allow", "deny", "ALLOW", "DENY"]


# BACKGROUND RESUME


async def resume_after_decision(approval: Dict[str, Any]) -> None:
    """
    Resume the run parked on this approval and publish the outcome.

    Failures are reported on the session's event stream; they never
    propagate into the HTTP request that recorded the decision.
    """
    session_id = approval["session_id"]
    run_id = approval["run_id"]

    try:
        run = AgentStateManager.load_agent_run(
            run_id, session_id=session_id, workspace_id=approval["workspace_id"], principal_id=approval["requested_by"]
        )

        if run is None:
            raise LookupError(f"Run {run_id} does not exist.")

        owner = Principal(id=approval["requested_by"], role=RoleEnum(run.role), workspace_id=approval["workspace_id"])

        engine = await get_agent_engine()

        result = await engine.resume(run_id=run_id, session_id=session_id, principal=owner)

        payload: Dict[str, Any] = {
            "run_id": run_id,
            "result": result,
            # A run asked by voice answers by voice once resumed too (F3).
            "input_channel": AgentRuntime._input_channel((run.current_state or {}).get("worker_context") or {}),
        }

    except Exception as exc:  # noqa: BLE001 - a failed resume is reported on the run.resumed event
        logger.exception("Resume of run %s failed", run_id)
        payload = {
            "run_id": run_id,
            # Shown in the conversation, in the language of the interface.
            "error": translate(f"Resume failed: {exc}"),
        }

    try:
        await event_bus.publish(session_id, "run.resumed", payload, workspace_id=approval["workspace_id"])
    except Exception as exc:  # noqa: BLE001 - the bus is best effort; the run state is already saved
        logger.warning("run.resumed for run %s not delivered: %s", run_id, exc)
        pass


def _schedule_resume(approval: Dict[str, Any]) -> None:
    task = asyncio.create_task(resume_after_decision(approval))
    _resume_tasks.add(task)
    task.add_done_callback(_resume_tasks.discard)


# ROUTES


def _parked_call(approval: Dict[str, Any], snapshots: Dict[str, Dict[str, Any]] | None = None) -> Dict[str, Any] | None:
    """
    The call parked on this approval, read from the run's durable state:
    its arguments and, for a plan (Z4), the estimate of the task.

    The request itself stores only the arguments' hash. They are returned
    only when the run is in the same workspace, is parked on this very
    approval and the arguments still hash to what was approved: the user
    decides on what will actually run.
    """
    run_id = approval.get("run_id")
    if not run_id:
        return None

    # Decisions must re-read durable state, never reuse the list view.
    if snapshots is None:
        snapshots = saved_snapshots([run_id])
    snapshot = snapshots.get(run_id)
    if snapshot is None or snapshot.get("workspace_id") != approval.get("workspace_id"):
        return None

    context = worker_context(snapshot)
    pending = context.get("pending_tool_call") or {}
    arguments = pending.get("arguments")

    if (
        pending.get("approval_id") != approval["id"]
        or not isinstance(arguments, dict)
        or ApprovalManager.argument_hash(arguments) != approval.get("arguments_hash")
    ):
        return None

    plan = context.get("plan") or {}
    estimate = plan.get("estimate") if approval.get("tool") == "plan_steps" else None

    return {"arguments": arguments, "estimate": estimate if isinstance(estimate, dict) else None}


@router.get("", response_model=List[PendingApproval])
async def list_pending_approvals(principal: Principal = Depends(resolve_principal)) -> List[Dict[str, Any]]:
    """
    Return the pending approval requests of the caller's workspace.
    """
    pending = await ApprovalManager.list_pending(principal.workspace_id)

    try:
        snapshots = saved_snapshots([item["run_id"] for item in pending if item.get("run_id")])
    except Exception as exc:  # noqa: BLE001 - fall back to reading each run independently
        logger.debug("Could not load pending runs together: %s", exc)
        snapshots = None

    for approval in pending:
        approval.setdefault("workspace_id", principal.workspace_id)

        try:
            parked = _parked_call(approval, snapshots) or {}
        except Exception as exc:  # noqa: BLE001 - arguments are shown only when the parked call can be read
            logger.debug("Arguments of approval %s not shown: %s", approval.get("id"), exc)
            parked = {}

        approval["arguments"] = parked.get("arguments")
        # The estimate of a plan waiting for the yes (Z4).
        approval["estimate"] = parked.get("estimate")

    return pending


async def record_decision(
    approval_id: str, decision: str, principal: Principal, *, wait: bool = False
) -> Dict[str, Any] | None:
    """
    Record an allow/deny decision of this Principal, publish it and resume
    the parked run. The approval button and a spoken or typed "sì"/"no"
    (app.instant.approvals) both decide through here, and so do STOP
    EVERYTHING and the stop of one parked run (app.api.runs), which deny.

    With `wait` the run is resumed before returning, so its new state is
    saved when the caller answers; otherwise it resumes in the background.

    Returns None when no request with this id exists in the workspace;
    raises ApprovalClosedError when it was already decided or has expired.
    """
    approval = await ApprovalManager.grant_approval(
        req_id=approval_id, decision=decision, decided_by=principal.id, workspace_id=principal.workspace_id
    )

    if approval is None:
        return None

    try:
        await event_bus.publish(
            approval["session_id"],
            "approval.decided",
            {"approval_id": approval["id"], "run_id": approval["run_id"], "decision": approval["decision"]},
            workspace_id=approval["workspace_id"],
        )
    except Exception as exc:  # noqa: BLE001 - the bus is best effort; the decision is already saved
        logger.warning("approval.decided for %s not delivered: %s", approval["id"], exc)

    if approval["run_id"]:
        if wait:
            await resume_after_decision(approval)
        else:
            _schedule_resume(approval)

    return approval


@router.post("/{approval_id}", response_model=ApprovalRequest)
async def decide_approval(
    approval_id: str, body: ApprovalDecision, principal: Principal = Depends(resolve_principal)
) -> Dict[str, Any]:
    """
    Record an allow/deny decision and resume the parked run.
    """
    if body.decision.lower() == "allow":
        pending = await ApprovalManager.list_pending(principal.workspace_id)
        candidate = next((item for item in pending if item["id"] == approval_id), None)
        if candidate and candidate.get("requires_screen") and _parked_call(candidate) is None:
            raise HTTPException(status_code=409, detail="The exact action is unavailable for review.")
    try:
        approval = await record_decision(approval_id, body.decision, principal)
    except ApprovalClosedError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc

    if approval is None:
        raise HTTPException(status_code=404, detail="Approval request not found.")

    return approval
