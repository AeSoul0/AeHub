"""
@file backend/app/agent_engine/runtime.py
@description Native A.U.R.O.R.A. Agent Execution Runtime: the loop.

`AgentRuntime` runs the deterministic Worker -> ToolGateway -> Checker loop;
no agent framework has authority over it. Since Q1 its parts live in their
own modules and the class inherits them:

- runtime_tools.py: the tools a run sees and the execution of a proposal
  through the Tool Gateway;
- runtime_limits.py: capabilities, run limits, spend and the stop of a run,
  plus the live usage the Runs page reads;
- runtime_resume.py: parking a run on an approval and resuming it;
- runtime_state.py: live state events, long-term memory and saving the run;
- runtime_subagents.py: starting a subagent (`spawn_agent`);
- runtime_execution.py holds the validated inputs shared across turns.
- runtime_start.py starts, restores and retries the worker context.
- runtime_turns.py: `_run_attempt`, the worker's turns of one attempt;
- runtime_proposals.py: `_run_proposals`, the tool calls of one turn;
- runtime_critic.py: `_end_incomplete_attempt` and `_critic_verdict`.

This module keeps the loop itself. `_execute_task` reads as the run's
outline, and each step is a method over one `_RunLoop` state:
`_start_run` or `_resume_run`, then for each attempt `_run_attempt` (the
worker's turns, with `_run_proposals` for the tool calls of a turn),
`_end_incomplete_attempt` and `_critic_verdict` (accept, fail, or retry
with `_retry_context`). A step that ends the run returns `_Ended`.

Security invariants enforced here include:

- explicit authenticated Principal;
- persisted run/session/workspace/principal consistency;
- explicit execution run IDs;
- trusted runtime context propagation;
- tool proposal/run consistency;
- durable execution state;
- bounded retries and turns;
- memory context scoped to the authenticated session and workspace;
- model input assembled by the Context Manager (levels L0-L5) inside a
  token budget, with cross-session recall and indexing (M6).
"""

from __future__ import annotations

import logging
import uuid
from typing import Any, Dict, Optional

from app.agent_engine.context import ContextManager
from app.agent_engine.control import run_registry
from app.agent_engine.delegation import Delegator
from app.agent_engine.resources import ResourceManager  # noqa: F401 - patched as runtime.ResourceManager by tests and evals
from app.agent_engine.runtime_execution import _Execution, _RunLoop, require_principal
from app.agent_engine.runtime_limits import (
    _ACTIVE_SEGMENTS,
    _LIVE_USAGE,
    LimitsMixin,
    _usd,  # noqa: F401 - re-exported, imported from here before Q1
    live_active_seconds,  # noqa: F401 - re-exported, imported from here before Q1
    live_usage,  # noqa: F401 - re-exported (api/runs.py)
)
from app.agent_engine.runtime_proposals import ProposalsMixin
from app.agent_engine.runtime_resume import ResumeMixin
from app.agent_engine.runtime_state import StateMixin
from app.agent_engine.runtime_subagents import SubagentsMixin
from app.agent_engine.runtime_tools import ToolsMixin
from app.agent_engine.runtime_turns import TurnsMixin
from app.agent_engine.state.manager import AgentStateManager
from app.contracts.errors import MaxTurnsReachedError
from app.core.security import Principal, SubagentCapabilitySet
from app.runtime.tool_gateway import ToolGateway

logger = logging.getLogger(__name__)

from app.agent_engine.runtime_critic import CriticMixin  # noqa: E402 - mixin split: the mixins compose after this module's setup
from app.agent_engine.runtime_loop import (  # noqa: E402 - mixin split: the mixins compose after this module's setup
    DEFAULT_MAX_ATTEMPTS,
    DEFAULT_MAX_TOOL_CALLS,
    DEFAULT_MAX_TOTAL_TOOL_CALLS,
    DEFAULT_MAX_TURNS,
    PLAN_TOOLS,  # noqa: F401 - re-exported, imported from here before the split
    _draft_state,  # noqa: F401 - re-exported (tests read runtime._draft_state)
    _Ended,  # noqa: F401 - re-exported, imported from here before the split
    _mark_draft,  # noqa: F401 - re-exported, imported from here before the split
    _turn_limit,  # noqa: F401 - re-exported, imported from here before the split
)
from app.agent_engine.runtime_start import StartMixin  # noqa: E402 - mixin split: the mixins compose after this module's setup

# AGENT RUNTIME


class AgentRuntime(
    CriticMixin,
    StartMixin,
    TurnsMixin,
    ProposalsMixin,
    ToolsMixin,
    LimitsMixin,
    ResumeMixin,
    StateMixin,
    SubagentsMixin,
):
    """
    Native deterministic execution kernel.

    The runtime owns orchestration state while the ToolGateway owns side
    effects and the independent Checker owns acceptance decisions.
    """

    def __init__(
        self,
        db_session: Any = None,
        tool_gateway: Optional[ToolGateway] = None,
        context_manager: Optional[ContextManager] = None,
    ) -> None:
        self.db = db_session
        self.tool_gateway = tool_gateway or ToolGateway()
        self._context_manager = context_manager
        # Set by the AgentEngine: how delegate_task starts a subagent (F8).
        self.delegator: Optional[Delegator] = None

    @property
    def context_manager(self) -> ContextManager:
        # Built on first use so AEHUB_CONTEXT_BUDGET is read at run time.
        if self._context_manager is None:
            self._context_manager = ContextManager()

        return self._context_manager

    # MAIN EXECUTION LOOP

    async def execute_task(
        self,
        task: Dict[str, Any],
        orchestrator: Any,
        worker: Any,
        checker: Any,
        max_attempts: int = DEFAULT_MAX_ATTEMPTS,
        max_turns: int = DEFAULT_MAX_TURNS,
        max_tool_calls: int = DEFAULT_MAX_TOOL_CALLS,
        max_total_tool_calls: int = DEFAULT_MAX_TOTAL_TOOL_CALLS,
        timeout: Optional[float] = None,
        cancellation_token: Optional[Any] = None,
        run_id: Optional[str] = None,
        session_id: str = "",
        workspace_id: str = "",
        principal: Optional[Principal] = None,
        capabilities: Optional[SubagentCapabilitySet] = None,
        max_cost: Optional[float] = None,
        inherit_untrusted: bool = False,
        parent_run_id: Optional[str] = None,
    ) -> Any:
        """
        Run a task under the kill switch and report its live state.

        `capabilities`, `max_cost`, `inherit_untrusted` and `parent_run_id`
        are set for a subagent: its delegated tools, the budget left by the
        parent run, the parent's untrusted taint and the parent itself.

        The run is registered for cancellation (per run or "stop all") for
        as long as it executes; while the global stop is active no new run
        starts.
        """
        del orchestrator
        run_id = run_id or str(uuid.uuid4())

        if run_registry.halted:
            reason = run_registry.halt_reason or "Agent runs are stopped."

            # A parked run resumed now (its approval decided, or denied by
            # STOP EVERYTHING) is closed instead of waiting for ever.
            if principal is not None:
                self._close_parked_run(
                    run_id, session_id=session_id, workspace_id=workspace_id, principal=principal, reason=reason
                )

            return {"status": "CANCELLED", "run_id": run_id, "reason": reason}

        token = run_registry.register(
            run_id,
            session_id=session_id,
            workspace_id=workspace_id,
            principal_id=getattr(principal, "id", "") or "",
            token=cancellation_token,
        )

        result: Any = None
        failed = False

        try:
            result = await self._execute_task(
                _Execution(
                    task=task,
                    worker=worker,
                    checker=checker,
                    max_attempts=max_attempts,
                    max_turns=max_turns,
                    max_tool_calls=max_tool_calls,
                    max_total_tool_calls=max_total_tool_calls,
                    timeout=timeout,
                    cancellation_token=token,
                    run_id=run_id,
                    session_id=session_id,
                    workspace_id=workspace_id,
                    principal=require_principal(principal),
                    capabilities=capabilities,
                    max_cost=max_cost,
                    inherit_untrusted=inherit_untrusted,
                    parent_run_id=parent_run_id,
                )
            )
            return result
        except Exception:
            failed = True
            raise
        finally:
            run_registry.unregister(run_id)
            _ACTIVE_SEGMENTS.pop(run_id, None)
            _LIVE_USAGE.pop(run_id, None)

            waiting = isinstance(result, dict) and result.get("status") == "WAITING_APPROVAL"

            await self._emit_state(
                session_id,
                run_id,
                "failed" if failed else "awaiting_approval" if waiting else "done",
                workspace_id=workspace_id,
            )

    async def _execute_task(self, run: _Execution) -> Any:
        """Validate ownership before starting or resuming a persisted run."""
        run_id, session_id, workspace_id = run.run_id, run.session_id, run.workspace_id
        timeout = run.timeout
        principal = run.principal

        agent_run = AgentStateManager.load_agent_run(
            run_id, session_id=session_id, workspace_id=workspace_id, principal_id=principal.id
        )

        if agent_run is None:
            loop = await self._start_run(run)
        else:
            loop = _RunLoop(agent_run=agent_run, task=run.task)
            ended = await self._resume_run(loop, run)
            if ended is not None:
                return ended.value

        capability_set = self._capabilities(loop.worker_context)

        model_tools = self._build_model_tools(principal, capability_set, loop.worker_context.get("exposed_tools"))

        limits = self._run_limits(loop.worker_context)

        # Every run has a time limit on active execution unless the caller
        # set its own (or AEHUB_RUN_TIMEOUT_SECONDS=0).
        if timeout is None and limits.max_run_seconds > 0:
            timeout = limits.max_run_seconds

        while loop.current_attempt <= run.max_attempts:
            ended = await self._run_attempt(
                loop, run, capability_set=capability_set, limits=limits, model_tools=model_tools, timeout=timeout
            )
            if ended is not None:
                return ended.value

            ended = self._end_incomplete_attempt(loop, run_id=run_id)

            if ended is not None:
                return ended.value

            ended = await self._critic_verdict(
                loop,
                cancellation_token=run.cancellation_token,
                checker=run.checker,
                limits=limits,
                max_attempts=run.max_attempts,
                principal=principal,
                run_id=run_id,
                session_id=session_id,
                workspace_id=workspace_id,
            )

            if ended is not None:
                return ended.value

        self._fail(loop)
        raise MaxTurnsReachedError(f"Task {run_id} failed after {run.max_attempts} attempts.")


__all__ = [
    "AgentRuntime",
    "DEFAULT_MAX_ATTEMPTS",
    "DEFAULT_MAX_TURNS",
    "DEFAULT_MAX_TOOL_CALLS",
    "DEFAULT_MAX_TOTAL_TOOL_CALLS",
]
