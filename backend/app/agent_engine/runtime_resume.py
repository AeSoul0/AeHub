"""
@file backend/app/agent_engine/runtime_resume.py
@description Approvals inside a run (part of AgentRuntime, Q1): parking a
run on WAITING_APPROVAL and resuming it with the same run_id after the
decision, without running a tool twice.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from app.agent_engine.approval.manager import ApprovalManager
from app.agent_engine.events import EventDispatcher
from app.agent_engine.planning.plan_estimate import PLAN_TOOL, not_confirmed
from app.agent_engine.runtime_execution import _Ended, _Execution, _RunLoop
from app.agent_engine.runtime_host import RuntimeHost
from app.agent_engine.state.manager import AgentStateManager
from app.contracts.models import AgentRunStatus, ToolProposal
from app.core.security import Principal


class ResumeMixin(RuntimeHost):
    """
    Human-in-the-loop for AgentRuntime: park the run with the pending call
    and the rest of its turn, then resume it once the approval is decided.
    """

    def _close_parked_run(
        self, run_id: str, session_id: str, workspace_id: str, principal: Principal, reason: str
    ) -> bool:
        """
        Close as CANCELLED a parked run that is resumed while every run is
        stopped (STOP EVERYTHING), so it does not wait for ever: neither the
        parked call nor the calls queued after it execute.

        Returns True when a parked run was closed; a new run, a foreign run or
        a run that is not parked is left alone.
        """
        try:
            agent_run = AgentStateManager.load_agent_run(
                run_id, session_id=session_id, workspace_id=workspace_id, principal_id=principal.id
            )
        except PermissionError:
            return False

        if agent_run is None or agent_run.status not in (AgentRunStatus.WAITING_APPROVAL, AgentRunStatus.WAITING_TOOL):
            return False

        state = agent_run.current_state or {}
        worker_context = dict(state.get("worker_context") or {})
        worker_context["pending_tool_call"] = None
        worker_context["queued_tool_calls"] = []
        agent_run.status = AgentRunStatus.CANCELLED
        agent_run.error = reason
        agent_run.errors.append(reason)

        self._save(
            _RunLoop(
                agent_run=agent_run,
                task=worker_context.get("task") or {},
                worker_context=worker_context,
                current_attempt=max(1, agent_run.task_attempts),
                turn=int(state.get("turn", 0)),
                last_feedback=state.get("last_feedback"),
            )
        )

        EventDispatcher().dispatch(
            "run.cancelled", run_id=run_id, session_id=session_id, workspace_id=workspace_id, reason=reason
        )

        return True

    async def _park(
        self, loop: _RunLoop, proposal: ToolProposal, approval_id: Optional[str], queued: List[ToolProposal]
    ) -> Dict[str, Any]:
        """
        Park a call that needs approval, with the calls of the same turn that
        come after it.

        The parked call is replayed through the ToolGateway on resume and the
        queued ones run after it; the model never sees a placeholder
        observation.
        """
        agent_run, worker_context = loop.agent_run, loop.worker_context
        agent_run.status = AgentRunStatus.WAITING_APPROVAL

        worker_context["pending_tool_call"] = {
            "tool_call_id": proposal.tool_call_id,
            "tool_name": proposal.tool_name,
            "arguments": dict(proposal.arguments),
            "approval_id": approval_id,
        }
        worker_context["queued_tool_calls"] = [
            {
                "tool_call_id": queued_proposal.tool_call_id,
                "tool_name": queued_proposal.tool_name,
                "arguments": dict(queued_proposal.arguments),
            }
            for queued_proposal in queued
        ]

        EventDispatcher().dispatch(
            "tool.approval_required",
            run_id=agent_run.run_id,
            session_id=agent_run.session_id,
            workspace_id=agent_run.workspace_id,
            tool=proposal.tool_name,
            details={"approval_id": approval_id},
        )

        # Saved first: whoever reacts to the event reads the parked call.
        self._save(loop)

        await self._notify(
            agent_run.session_id,
            "approval.requested",
            {"approval_id": approval_id, "run_id": agent_run.run_id, "tool": proposal.tool_name},
            workspace_id=agent_run.workspace_id,
        )

        return {"status": "WAITING_APPROVAL", "run_id": agent_run.run_id, "approval_id": approval_id}

    async def _resume_pending_tool_call(self, loop: _RunLoop, run: _Execution) -> Optional[_Ended]:
        """
        Resolve the call parked by a WAITING_APPROVAL run.

        - still pending: the run keeps waiting;
        - denied (explicitly or by timeout): the run is closed as CANCELLED
          and neither the tool nor the calls queued after it execute;
        - approved: the exact parked call is replayed through the
          ToolGateway, which re-checks the approval for the same arguments,
          then the calls queued after it run in order (one of them may park
          the run again).

        Returns a result to hand back to the caller, or None when the run
        should continue with the next Worker turn.
        """
        run_id, session_id, workspace_id = run.run_id, run.session_id, run.workspace_id
        agent_run, worker_context = loop.agent_run, loop.worker_context
        pending = worker_context.get("pending_tool_call")

        if not pending:
            agent_run.status = AgentRunStatus.RUNNING
            AgentStateManager.save_agent_run(agent_run)
            return None

        status = await ApprovalManager.check_approval_status(
            session_id=session_id,
            workspace_id=workspace_id,
            principal_id=run.principal.id,
            run_id=run_id,
            tool_name=pending["tool_name"],
            arguments=pending["arguments"],
        )

        if status == "WAITING_APPROVAL":
            return _Ended({"status": "WAITING_APPROVAL", "run_id": run_id, "approval_id": pending.get("approval_id")})

        if status != "APPROVED":
            worker_context["pending_tool_call"] = None
            worker_context["queued_tool_calls"] = []
            agent_run.status = AgentRunStatus.CANCELLED
            agent_run.error = f"Approval for tool '{pending['tool_name']}' was denied."
            if pending["tool_name"] == PLAN_TOOL and (worker_context.get("plan") or {}).get("estimate"):
                # A "no" to the estimate of a long task (Z4, ADR-054).
                agent_run.error = str(not_confirmed())
            agent_run.errors.append(agent_run.error)

            EventDispatcher().dispatch(
                "run.cancelled",
                run_id=run_id,
                session_id=session_id,
                workspace_id=workspace_id,
                tool=pending["tool_name"],
            )

            self._save(loop)

            return _Ended({"status": "DENIED", "run_id": run_id})

        agent_run.status = AgentRunStatus.RUNNING

        limits = self._run_limits(worker_context)
        capability_set = self._capabilities(worker_context)

        proposals = [
            ToolProposal(
                tool_call_id=call["tool_call_id"],
                tool_name=call["tool_name"],
                arguments=call["arguments"],
                run_id=run_id,
            )
            for call in [pending, *(worker_context.get("queued_tool_calls") or [])]
        ]
        worker_context["pending_tool_call"] = None
        worker_context["queued_tool_calls"] = []
        return await self._run_proposals(
            loop, run, proposals, capability_set=capability_set, limits=limits, resuming=True
        )
