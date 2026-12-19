"""
@file backend/app/agent_engine/runtime_execution.py
@description Validated inputs, mutable loop state and completion shared across runtime stages.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, Optional

from app.contracts.models import AgentRun
from app.core.security import Principal, SubagentCapabilitySet


def require_principal(principal: Optional[Principal]) -> Principal:
    if principal is None:
        raise PermissionError("Authenticated Principal is required for agent execution.")
    if not isinstance(principal, Principal):
        raise PermissionError("Execution Principal is invalid.")
    if not principal.id:
        raise PermissionError("Execution Principal is missing an identity.")
    return principal


def worker_identity(run_id: str, session_id: str, workspace_id: str, principal: Principal) -> Dict[str, str]:
    """Refresh these fields from the caller even when the worker context came from storage."""
    return {
        "run_id": run_id,
        "session_id": session_id,
        "workspace_id": workspace_id,
        "principal_id": principal.id,
        "principal_role": principal.role.value,
    }


@dataclass(frozen=True, kw_only=True)
class _Execution:
    """Inputs fixed at registration, shared by new and resumed runs."""

    task: Dict[str, Any]
    worker: Any
    checker: Any
    max_attempts: int
    max_turns: int
    max_tool_calls: int
    max_total_tool_calls: int
    timeout: Optional[float]
    cancellation_token: Any
    run_id: str
    session_id: str
    workspace_id: str
    principal: Principal
    capabilities: Optional[SubagentCapabilitySet]
    max_cost: Optional[float]
    inherit_untrusted: bool
    parent_run_id: Optional[str]

    def __post_init__(self) -> None:
        if not self.session_id:
            raise ValueError("session_id is required.")
        if not self.workspace_id:
            raise ValueError("workspace_id is required.")
        if self.principal.workspace_id != self.workspace_id:
            raise PermissionError("Principal workspace does not match execution workspace.")

        for name, value in (
            ("max_attempts", self.max_attempts),
            ("max_turns", self.max_turns),
            ("max_tool_calls", self.max_tool_calls),
            ("max_total_tool_calls", self.max_total_tool_calls),
        ):
            if value <= 0:
                raise ValueError(f"{name} must be greater than zero.")

    def identity(self) -> Dict[str, str]:
        return worker_identity(self.run_id, self.session_id, self.workspace_id, self.principal)


@dataclass
class _RunLoop:
    """
    What changes while one run executes, shared by the parts of
    `_execute_task`: the persisted run, its task and worker context, the
    attempt and turn, the Critic's last feedback, and the current attempt's
    answer.
    """

    agent_run: AgentRun
    task: Dict[str, Any]
    worker_context: Dict[str, Any] = field(default_factory=dict)
    current_attempt: int = 1
    turn: int = 0
    last_feedback: Optional[str] = None
    worker_completed: bool = False
    worker_result: Any = None


@dataclass
class _Ended:
    """A part of the run ended it: `_execute_task` returns `value`."""

    value: Any
