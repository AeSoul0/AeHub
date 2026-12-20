"""
@file backend/app/agent_engine/runtime_subagents.py
@description Subagents of a run (part of AgentRuntime, Q1): a child run
sized by the resources of its task, with at most the parent's capabilities,
started through `delegate_task` (ADR-029).
"""

from __future__ import annotations

import math
from datetime import datetime
from typing import Any, Dict, List, Optional

from app.agent_engine.adapters.base import ModelProvider
from app.agent_engine.control import RunLimits
from app.agent_engine.events import EventDispatcher
from app.agent_engine.resources import ResourceManager
from app.agent_engine.routing import IMPLEMENTER_ROLES
from app.agent_engine.runtime_host import RuntimeHost
from app.agent_engine.runtime_limits import (
    _usd,  # noqa: F401 - re-exported, imported from here before Q1
    live_active_seconds,  # noqa: F401 - re-exported, imported from here before Q1
    live_usage,  # noqa: F401 - re-exported (api/runs.py)
)
from app.agent_engine.state.manager import AgentStateManager
from app.agents.subagents.base import SubagentFactory
from app.contracts.errors import BudgetExceededError, TaskTimeoutError
from app.core.clock import utc_now
from app.core.security import ROLE_PERMISSIONS, Principal, SubagentCapabilitySet, workspace_policy


def _validate_request(
    principal: Optional[Principal], workspace_id: str, budget: float, session_id: str, child_run_id: str
) -> Principal:
    if principal is None:
        raise PermissionError("Authenticated Principal is required for subagent execution.")
    if not isinstance(principal, Principal):
        raise PermissionError("Subagent Principal is invalid.")
    if principal.workspace_id != workspace_id:
        raise PermissionError("Principal workspace does not match subagent workspace.")
    if budget <= 0:
        raise ValueError("Subagent budget must be greater than zero.")
    if not workspace_id:
        raise ValueError("workspace_id is required.")
    if not session_id:
        raise ValueError("session_id is required.")
    if not child_run_id:
        raise ValueError("child_run_id is required.")
    return principal


def _runtime_seconds(task: Dict[str, Any], deadline: Optional[datetime]) -> float:
    try:
        profile = ResourceManager.allocate(task.get("description", str(task)))
    except Exception as exc:
        raise RuntimeError(f"Unable to allocate resources for subagent execution: {exc}") from exc

    seconds: float = profile.max_runtime
    if deadline is not None:
        seconds = min(seconds, max(0.0, (deadline - utc_now()).total_seconds()))
    if seconds <= 0:
        raise TaskTimeoutError("Subagent deadline does not permit execution.")
    return seconds


def _child_capabilities(
    principal: Principal, budget: float, seconds: float, allowed_tools: Optional[List[str]], permissions: List[str]
) -> SubagentCapabilitySet:
    def capabilities(tools: List[str], grants: List[str]) -> SubagentCapabilitySet:
        return SubagentCapabilitySet(
            allowed_tools=tools,
            allowed_scopes=[],
            max_budget=budget,
            max_runtime=int(seconds),
            workspace=principal.workspace_id,
            permissions=grants,
        )

    role_permissions = [permission.value for permission in ROLE_PERMISSIONS.get(principal.role, [])]
    return SubagentCapabilitySet.intersect(
        parent=capabilities(["*"], role_permissions),
        delegated=capabilities(list(allowed_tools or ["*"]), list(permissions)),
        policy=workspace_policy(principal.workspace_id),
    )


class SubagentsMixin(RuntimeHost):
    """
    Native subagent creation for AgentRuntime.
    """

    def _inherit_task(
        self, task: Dict[str, Any], parent_run_id: Optional[str], session_id: str, principal: Principal, budget: float
    ) -> tuple[Dict[str, Any], float, bool]:
        """Inherit the parent's remaining budget, voice channel and untrusted provenance."""
        cap = RunLimits.from_env().max_run_cost
        spent = 0.0
        untrusted = False
        if parent_run_id:
            parent = AgentStateManager.load_agent_run(
                parent_run_id, session_id=session_id, workspace_id=principal.workspace_id, principal_id=principal.id
            )
            if parent is None or parent.principal_id != principal.id:
                raise PermissionError("Parent run does not belong to the authenticated Principal.")
            context = (parent.current_state or {}).get("worker_context") or {}
            untrusted = bool(context.get("untrusted_context"))
            if self._input_channel(context) == "voice":
                task = {**task, "input_channel": "voice"}
            cap = self._run_limits(context).max_run_cost
            if cap > 0:
                spent = float(parent.usage.get("cost", 0.0))

        # A zero run cap leaves the requested budget unchanged.
        remaining = cap - spent if cap > 0 else math.inf
        child_budget = min(budget, remaining)
        if child_budget <= 0:
            raise BudgetExceededError("The parent run has no budget left for a subagent.")
        return task, child_budget, untrusted

    async def spawn_agent(
        self,
        parent_run_id: Optional[str],
        child_run_id: str,
        task: Dict[str, Any],
        role: str,
        budget: float,
        permissions: List[str],
        deadline: Optional[datetime],
        result_schema: Dict[str, Any],
        worker_provider: ModelProvider,
        checker: Any,
        allowed_tools: Optional[List[str]] = None,
        session_id: str = "",
        workspace_id: str = "",
        principal: Optional[Principal] = None,
    ) -> Dict[str, Any]:
        """Run a child under the authenticated principal with an independently routed worker and Critic."""
        principal = _validate_request(principal, workspace_id, budget, session_id, child_run_id)
        task, child_budget, inherit_untrusted = self._inherit_task(task, parent_run_id, session_id, principal, budget)
        runtime_seconds = _runtime_seconds(task, deadline)
        capability_set = _child_capabilities(principal, child_budget, runtime_seconds, allowed_tools, permissions)

        # The role is kept with the task, so the run tree shows it and a
        # resumed subagent goes back to the same worker (F8).
        if role in {item.value for item in IMPLEMENTER_ROLES}:
            task = {**task, "role": role}

        worker = SubagentFactory.create_subagent(
            role_name=role,
            system_prompt=(
                f"You are a specialized ÆHub subagent for role '{role}'. "
                "Operate strictly within the delegated capability set."
            ),
            tools=[],
            adapter=worker_provider,
            capabilities=capability_set,
        )

        # Both events identify the same child in the Nucleo run tree.
        event: Dict[str, Any] = {
            "run_id": child_run_id,
            "parent_run_id": parent_run_id,
            "session_id": session_id,
            "workspace_id": workspace_id,
            "role": role,
        }
        EventDispatcher().dispatch("subagent.spawned", **event)

        from app.agent_engine.reply.streaming import streaming_answer

        # A subagent's words are never the user's answer: no draft (N1).
        with streaming_answer(None):
            result = await self.execute_task(
                task=task,
                orchestrator=None,
                worker=worker,
                checker=checker,
                timeout=runtime_seconds,
                run_id=child_run_id,
                session_id=session_id,
                workspace_id=workspace_id,
                principal=principal,
                capabilities=capability_set,
                max_cost=child_budget,
                inherit_untrusted=inherit_untrusted,
                parent_run_id=parent_run_id,
            )

        status = result.get("status") if isinstance(result, dict) else None
        EventDispatcher().dispatch("subagent.completed", **event, details={"status": status or "COMPLETED"})

        return {
            "parent_run_id": parent_run_id,
            "child_run_id": child_run_id,
            "role": role,
            "result_schema": result_schema,
            "result": result,
        }
