"""
@file backend/app/agent_engine/application.py
@description Public application facade for the native ÆHub Agent Engine.

This module is the canonical entrypoint for agent execution inside the
backend. It composes the deterministic AgentRuntime, Worker adapter, model
provider, and independent Checker into one framework-agnostic application
boundary.

Architectural ownership:
- AgentEngine owns engine composition and public invocation semantics.
- AgentRuntime owns deterministic execution and lifecycle orchestration.
- ToolGateway owns side-effect authorization and execution boundaries.
- AgentChecker owns independent result verification.
- Model adapters own provider-specific LLM communication.

This layer must remain independent from HTTP, WebSocket, FastAPI, frontend
state, and legacy Aurora naming. A command arrives as a typed Command
(app.agent_engine.command) and its outcome leaves as an EngineResult.
"""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Any, Dict, List, Optional
from uuid import uuid4

from app.agent_engine.adapters.base import ModelProvider
from app.agent_engine.adapters.pydantic_ai_adapter import PydanticAIAdapter
from app.agent_engine.checker import AgentChecker
from app.agent_engine.command import Command, EngineResult
from app.agent_engine.routing import ModelRouter, Role, command_model, command_role, ensure_distinct_models, triage_role
from app.agent_engine.runtime import AgentRuntime
from app.agent_engine.state.manager import AgentStateManager
from app.core.runtime_config import config_value
from app.core.security import Permission, Principal
from app.core.settings_service import on_engine_rebuild

# NATIVE WORKER


logger = logging.getLogger(__name__)


class NativeAgentWorker:
    """
    Native worker adapter used by AgentEngine.

    The worker receives a trusted execution context from AgentRuntime and
    forwards it to the configured framework-independent ModelProvider.

    No HTTP request state, browser session, or client-controlled identity is
    introduced here.
    """

    def __init__(self, model_provider: ModelProvider, system_prompt: str) -> None:
        """
        Initialize the worker with a model provider and fixed system contract.
        """
        self.model_provider = model_provider
        self.system_prompt = system_prompt

    def full_system_prompt(self) -> str:
        """
        The fixed contract, what Aurora knows about the app she runs in
        (its language, the voice; ADR-034), how she writes (ADR-087) and how
        to write the spoken version of an answer (Z2b), read on every turn.
        The same text on every turn of a run: the provider caches it.
        """
        from app.agent_engine.reply.spoken import SPOKEN_INSTRUCTION, reply_by_voice
        from app.agent_engine.reply.style import style_rules
        from app.core.interface import app_context

        # Voice off: no spoken version to write, fewer tokens out.
        spoken = SPOKEN_INSTRUCTION if reply_by_voice() else ""
        parts = [self.system_prompt, app_context(), style_rules(), spoken]
        return "\n\n".join(part for part in parts if part)

    async def generate(self, context: Dict[str, Any]) -> Dict[str, Any]:
        """
        Generate exactly one worker step through the model provider.
        """
        worker_context = dict(context)

        worker_context["system_prompt"] = self.full_system_prompt()
        if worker_context.get("subagents_requested"):
            # The owner asked for subagents: the same text on every turn
            # of the run, so the provider still caches it.
            from app.agent_engine.delegation_request import WORKER_INSTRUCTION

            worker_context["system_prompt"] += "\n\n" + WORKER_INSTRUCTION

        worker_context.setdefault("role", "agent")

        return await self.model_provider.generate(worker_context)


# AGENT ENGINE APPLICATION FACADE


class AgentEngine:
    """
    Canonical public facade for the native ÆHub Agent Engine.

    AgentEngine is deliberately small. It composes the engine components but
    does not duplicate their responsibilities.

    The important boundary is:

        caller
          -> AgentEngine
          -> AgentRuntime
          -> Worker / ToolGateway / Checker
          -> durable AgentRun state

    Callers must provide an authenticated Principal. The Principal remains
    trusted execution context and is propagated unchanged into AgentRuntime.
    """

    def __init__(
        self,
        model_name: str = "default",
        worker_system_prompt: Optional[str] = None,
        runtime: Optional[AgentRuntime] = None,
        checker_model_name: Optional[str] = None,
        model_provider: Optional[ModelProvider] = None,
        checker_provider: Optional[ModelProvider] = None,
        router: Optional[ModelRouter] = None,
    ) -> None:
        """
        Build one self-contained AgentEngine instance.

        By default every task is routed by role (spec 4.1): triage picks the
        implementer role, the ModelRouter supplies that role's failover
        chain, and the Critic uses its own, independent chain.

        Args:
            model_name:
                Legacy single-model mode: one OpenAI model for every task.
            worker_system_prompt:
                Optional fixed worker system contract.
            runtime:
                Optional preconfigured AgentRuntime, primarily useful for
                tests and controlled dependency injection.
            checker_model_name:
                Critic model in single-model mode. Falls back to
                AEHUB_CHECKER_MODEL, then to the worker model (rejected).
            model_provider / checker_provider:
                Optional preconfigured providers (dependency injection).
            router:
                Optional preconfigured ModelRouter.

        Raises:
            RoutingConfigError: when the Critic would share a model with an
            Implementer (fail closed).
        """
        self.worker_system_prompt = worker_system_prompt or (
            "You are the native ÆHub agent worker. "
            "Follow the task exactly, respect the trusted execution "
            "context, and return only the requested result."
        )

        if model_provider is None and model_name != "default":
            model_provider = PydanticAIAdapter.for_provider("openai", model_name)

        self.router: Optional[ModelRouter] = None
        self.model_provider = model_provider

        if model_provider is not None:
            checker_provider = checker_provider or PydanticAIAdapter.for_provider(
                "openai", (checker_model_name or config_value("AEHUB_CHECKER_MODEL") or model_provider.model_name)
            )
            ensure_distinct_models(model_provider, checker_provider)
        else:
            self.router = router or ModelRouter()
            checker_provider = checker_provider or self.router.provider_for(Role.CRITIC)

        self.worker = (
            NativeAgentWorker(model_provider=model_provider, system_prompt=self.worker_system_prompt)
            if model_provider is not None
            else None
        )

        self.checker = AgentChecker(model_provider=checker_provider)

        self.runtime = runtime or AgentRuntime()

        # delegate_task reaches the engine through the runtime (F8).
        self.runtime.delegator = self.delegate

    def worker_for(self, task: str, role: Optional[str] = None, model: Optional[str] = None) -> NativeAgentWorker:
        """
        Return the worker for a task: the fixed one in single-model mode,
        otherwise the failover chain of the role chosen for the command, or
        else of the role triage picks; a model chosen for the command
        (roadmap point 6) answers first.
        """
        if self.worker is not None:
            return self.worker
        if self.router is None:
            raise RuntimeError("No worker and no model router: the engine was built without models.")

        chosen_role = triage_role(task, role)
        first = command_model(model)
        return NativeAgentWorker(
            model_provider=(
                self.router.provider_for(chosen_role, first)
                if first is not None
                else self.router.provider_for(chosen_role)
            ),
            system_prompt=self.worker_system_prompt,
        )

    # ==========================================================================
    # PUBLIC INVOCATION
    # ==========================================================================

    async def execute(self, command: Command) -> EngineResult:
        """
        Run one command through the native AgentRuntime.

        Security requirements:
        - session_id must be explicitly supplied;
        - Principal must be a trusted Principal instance;
        - Principal must contain a workspace binding;
        - client-provided thread identifiers are never treated as authority.
        """
        if not command.session_id:
            raise ValueError("Agent invocation requires a valid session_id.")

        principal = command.principal

        if not isinstance(principal, Principal):
            raise ValueError("Agent invocation requires a valid Principal.")

        if not principal.workspace_id or not principal.workspace_id.strip():
            raise ValueError("Agent invocation requires a valid principal workspace.")

        if not command.text or not command.text.strip():
            raise ValueError("Agent invocation requires a non-empty task.")

        # "voice" only for a transcript from app.voice (ADR-021); anything
        # else is a typed task.
        input_channel = "voice" if command.input_channel == "voice" else "text"

        # A role chosen for this command (F8) is kept with the task, so a
        # resumed run goes back to the same role.
        chosen = command_role(command.role)

        task: Dict[str, Any] = {"description": command.text, "input_channel": input_channel}

        if chosen is not None:
            task["role"] = chosen.value
        # A model chosen for the command (roadmap point 6), kept with the
        # task like the role, so a resumed run goes back to it.
        if model := command_model(command.model):
            task["model"] = model.label
        if command.retry_of:
            task["retry_of"] = command.retry_of
            if command.recovery:
                task["recovery"] = command.recovery
        if command.attachments:
            task["attachments"] = list(command.attachments)

        result = await self.runtime.execute_task(
            task=task,
            orchestrator=None,
            worker=self.worker_for(command.text, chosen.value if chosen is not None else None, task.get("model")),
            checker=self.checker,
            run_id=command.run_id,
            session_id=command.session_id,
            workspace_id=principal.workspace_id,
            principal=principal,
        )

        return EngineResult(result=result, run_id=command.run_id)

    async def run(self, session_id: str, task: str, principal: Principal, input_channel: str = "text") -> EngineResult:
        """One new command with its own run id: the shortest way to run a task."""
        return await self.execute(
            Command(
                text=task,
                session_id=session_id,
                principal=principal,
                input_channel="voice" if input_channel == "voice" else "text",
                run_id=f"run_{uuid4().hex}",
            )
        )

    async def spawn_subagent(
        self,
        parent_run_id: Optional[str],
        session_id: str,
        task: str,
        role: str,
        budget: float,
        principal: Principal,
        allowed_tools: Optional[List[str]] = None,
        permissions: Optional[List[str]] = None,
        deadline: Optional[datetime] = None,
        result_schema: Optional[Dict[str, Any]] = None,
        child_run_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Delegate a task to a subagent of a running parent.

        The subagent uses the worker of `role` when it is an implementer
        role, otherwise the one triage picks for its task, and the same
        independent Critic as every run; the runtime narrows its tools,
        permissions and budget to what the parent may use.
        """
        if not isinstance(principal, Principal):
            raise ValueError("principal is required.")

        try:
            routed = command_role(role)
        except ValueError:
            routed = None

        return await self.runtime.spawn_agent(
            parent_run_id=parent_run_id,
            child_run_id=child_run_id or f"run_{uuid4().hex}",
            task={"description": task},
            role=role,
            budget=budget,
            permissions=(
                list(permissions) if permissions is not None else [permission.value for permission in Permission]
            ),
            deadline=deadline,
            result_schema=result_schema or {},
            worker_provider=self.worker_for(task, routed.value if routed is not None else None).model_provider,
            checker=self.checker,
            allowed_tools=allowed_tools,
            session_id=session_id,
            workspace_id=principal.workspace_id,
            principal=principal,
        )

    async def delegate(
        self,
        parent_run_id: str,
        session_id: str,
        task: str,
        principal: Principal,
        budget: float,
        role: Optional[str] = None,
        allowed_tools: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        """
        Run one subagent for delegate_task (F8, ADR-029) and report how it
        ended and what it cost, also when it failed: the cost is charged to
        the parent either way.
        """
        chosen = command_role(role) or triage_role(task)
        child_run_id = f"run_{uuid4().hex}"
        status = "COMPLETED"
        answer: Optional[str] = None
        error: Optional[str] = None

        try:
            spawned = await self.spawn_subagent(
                parent_run_id=parent_run_id,
                session_id=session_id,
                task=task,
                role=chosen.value,
                budget=budget,
                principal=principal,
                allowed_tools=allowed_tools,
                child_run_id=child_run_id,
            )
            result = spawned.get("result")

            if isinstance(result, dict):
                status = str(result.get("status") or "COMPLETED").upper()
                error = result.get("reason") or result.get("error")
            elif result is None:
                status = "FAILED"
                error = "The Critic rejected the result as unrecoverable."
            else:
                answer = str(result)

        except Exception as exc:  # noqa: BLE001 - a failed subagent is reported to its parent as data
            logger.warning("Subagent %s failed: %s", child_run_id, exc)
            status = "FAILED"
            error = str(exc)

        child = AgentStateManager.load_agent_run(
            child_run_id, session_id=session_id, workspace_id=principal.workspace_id, principal_id=principal.id
        )

        return {
            "child_run_id": child_run_id if child is not None else None,
            "role": chosen.value,
            "status": status,
            "answer": answer,
            "error": error,
            "cost": float((child.usage or {}).get("cost", 0.0)) if child is not None else 0.0,
        }

    async def resume(self, run_id: str, session_id: str, principal: Principal) -> Any:
        """
        Resume an existing run, typically after a human approval decision.

        The run must already exist for this session and Principal: resume
        never starts a new task. The persisted task and parked tool call are
        authoritative.
        """
        if not run_id or not session_id:
            raise ValueError("run_id and session_id are required.")

        if not isinstance(principal, Principal):
            raise ValueError("principal is required.")

        existing = AgentStateManager.load_agent_run(
            run_id, session_id=session_id, workspace_id=principal.workspace_id, principal_id=principal.id
        )

        if existing is None:
            raise LookupError(f"Run {run_id} does not exist.")

        # Triage is deterministic: the persisted task routes to the same role.
        persisted_task = (existing.current_state or {}).get("worker_context", {}).get("task") or {}

        return await self.runtime.execute_task(
            task={},
            orchestrator=None,
            worker=self.worker_for(
                str(persisted_task.get("description", "")) if isinstance(persisted_task, dict) else str(persisted_task),
                # The role chosen for the command, kept with the task (F8).
                persisted_task.get("role") if isinstance(persisted_task, dict) else None,
                # And the model chosen for it (roadmap point 6).
                persisted_task.get("model") if isinstance(persisted_task, dict) else None,
            ),
            checker=self.checker,
            run_id=run_id,
            session_id=session_id,
            workspace_id=principal.workspace_id,
            principal=principal,
        )


# SINGLETON ACCESSOR


_agent_engine: Optional[AgentEngine] = None


async def get_agent_engine() -> AgentEngine:
    """
    Return the process-local canonical AgentEngine instance.

    The engine is currently stateless at the object level; durable execution
    state belongs to AgentStateManager/PostgreSQL. The singleton therefore
    represents dependency composition rather than execution state.
    """
    global _agent_engine

    if _agent_engine is None:
        _agent_engine = AgentEngine()

    return _agent_engine


@on_engine_rebuild
def reset_agent_engine() -> None:
    """
    Drop the engine so the next request builds one from the current model
    settings (M12). Runs already started keep the engine they hold.
    """
    global _agent_engine
    _agent_engine = None


__all__ = ["AgentEngine", "NativeAgentWorker", "get_agent_engine", "reset_agent_engine"]
