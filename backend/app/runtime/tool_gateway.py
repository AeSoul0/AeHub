"""
@file backend/app/runtime/tool_gateway.py
@description Secure side-effect gateway for A.U.R.O.R.A. tool execution.

All executable tools cross this boundary before any external side effect:
identity -> policy (tools disabled in the Control Plane included) -> guardrail (arguments, SSRF, paths) -> schema ->
idempotency -> budget -> approval -> audit (fail-closed) -> executor ->
post-guardrail (secret redaction) -> audit.

The gateway is intentionally framework-agnostic and receives an executor
callback from the native AgentRuntime.
"""

from __future__ import annotations

import asyncio
import logging
import time
from typing import Any, Callable, Dict, Optional, TypedDict

from pydantic import BaseModel, Field

from app.agent_engine.approval.manager import ApprovalManager
from app.agent_engine.budget import BudgetManager
from app.agent_engine.state.idempotency import BUSY, DONE, IdempotencyManager
from app.agent_engine.timings import tool_time
from app.contracts.errors import ApprovalRequiredError
from app.contracts.models import PolicyDecision, ToolProposal, ToolSpec
from app.core.checksum import canonical_sha256
from app.core.guardrails import ToolGuardrail, redact_secrets
from app.core.security import BudgetState, PolicyEngine, Principal, TaskExecutionContext, workspace_policy
from app.runtime.audit_chain import append_audit_record

logger = logging.getLogger(__name__)


# INVOCATION / RESULT CONTRACTS


class ToolInvocation(BaseModel):
    """
    Represents one fully identified tool execution request.
    """

    tool_name: str
    arguments: Dict[str, Any] = Field(default_factory=dict)
    principal: Principal
    session_id: str
    spec: ToolSpec
    tool_call_id: str = "tool_call"
    run_id: str = "run_unknown"


class ToolResult(BaseModel):
    """
    Normalized result returned by the ToolGateway.
    """

    success: bool
    output: Any = None
    error: Optional[str] = None
    audit_id: Optional[str] = None


class _ApprovalContext(TypedDict):
    """The same identity and sanitized arguments must reach both approval operations."""

    session_id: str
    workspace_id: str
    principal_id: str
    run_id: str
    tool_name: str
    arguments: Dict[str, Any]


# How long a call waits for the same call that another caller is running
# (ADR-064) before giving up.
IDEMPOTENT_WAIT_SECONDS = 60.0
IDEMPOTENT_POLL_SECONDS = 0.25


class ToolGateway:
    """
    Centralized policy and side-effect execution boundary.
    """

    @staticmethod
    def _idempotency_key(invocation: ToolInvocation) -> str:
        """
        Create a deterministic SHA-256 idempotency key scoped to the exact
        principal, workspace, run, and tool-call context.
        """
        payload = {
            "workspace_id": invocation.principal.workspace_id,
            "principal_id": invocation.principal.id,
            "run_id": invocation.run_id,
            "tool_call_id": invocation.tool_call_id,
            "tool": invocation.tool_name,
            "arguments": invocation.arguments,
        }

        return canonical_sha256(payload)

    @staticmethod
    async def _audit_and_fail(invocation: ToolInvocation, error_message: str, decision: str = "DENY") -> ToolResult:
        """
        Record a rejected invocation and return a normalized failure.
        """
        audit_id = await ToolGateway._log_audit_async(
            invocation=invocation, success=False, error=error_message, decision=decision
        )

        return ToolResult(success=False, output=None, error=error_message, audit_id=audit_id)

    @staticmethod
    def _log_audit(
        invocation: ToolInvocation,
        success: bool,
        error: Optional[str],
        decision: str = "ALLOW",
        execution_result: Optional[str] = None,
        duration: Optional[str] = None,
    ) -> Optional[str]:
        """
        Append a hash-chained audit record without storing raw arguments.

        Returns the audit id, or None when the record could not be written.
        """
        try:
            from app.core.db import SessionLocal

            arguments_hash = canonical_sha256(invocation.arguments)

            with SessionLocal() as db:
                return append_audit_record(
                    db,
                    session_id=invocation.session_id,
                    run_id=invocation.run_id,
                    tool_call_id=invocation.tool_call_id,
                    principal_id=invocation.principal.id,
                    workspace_id=invocation.principal.workspace_id,
                    tool_name=invocation.tool_name,
                    risk=invocation.spec.risk_level,
                    arguments_hash=arguments_hash,
                    decision=decision,
                    success=success,
                    execution_result=execution_result,
                    duration=duration,
                    error=error,
                )

        except Exception as exc:  # noqa: BLE001 - audit write failure is logged and fails the call
            # Audit persistence must never leak database internals.
            logger.error(
                "Audit write failed for tool %s (run %s): %s",
                invocation.tool_name,
                invocation.run_id,
                type(exc).__name__,
            )
            return None

    @staticmethod
    async def _log_audit_async(
        invocation: ToolInvocation,
        success: bool,
        error: Optional[str],
        decision: str = "ALLOW",
        execution_result: Optional[str] = None,
        duration: Optional[str] = None,
    ) -> Optional[str]:
        """
        `_log_audit` in a worker thread: the write is a synchronous database
        transaction under the chain's lock, and on the event loop it would
        stall every other run, the voice and the API while it waits for the
        database. The coroutine still waits for it, so the order of the
        records and fail-closed audit are unchanged. A cancellation while it
        waits does not stop the write: the thread finishes it.
        """
        return await asyncio.to_thread(
            ToolGateway._log_audit,
            invocation=invocation,
            success=success,
            error=error,
            decision=decision,
            execution_result=execution_result,
            duration=duration,
        )

    @staticmethod
    async def execute(
        invocation: ToolInvocation,
        executor_callback: Callable[..., Any],
        task_context: Optional[TaskExecutionContext] = None,
    ) -> ToolResult:
        """
        Execute a tool through the complete security pipeline.

        The executor is never called before policy, input guardrails,
        schema validation, budget checks, approval, and idempotency checks
        have completed successfully.
        """
        # The contract refuses an invocation without a principal; one built
        # without validation (model_construct) is refused here too.
        principal: object = invocation.principal
        if principal is None:
            return await ToolGateway._audit_and_fail(invocation, "Unauthorized: missing principal.")

        if not invocation.principal.workspace_id:
            return await ToolGateway._audit_and_fail(invocation, "Unauthorized: missing workspace binding.")

        if task_context is None:
            task_context = TaskExecutionContext()

        decision = ToolGateway._policy(invocation, task_context)
        action = decision.decision.value if hasattr(decision.decision, "value") else str(decision.decision)
        if action == "DENY":
            return await ToolGateway._audit_and_fail(invocation, f"Unauthorized: {decision.reason}")

        invalid = await ToolGateway._validate_input(invocation)
        if invalid is not None:
            return invalid

        # A replay still passes policy and input checks, but spends no budget.
        idem_key = ToolGateway._idempotency_key(invocation) if invocation.spec.idempotent else None
        if idem_key is not None:
            cached = IdempotencyManager.get_result(idem_key)
            if cached is not None:
                return await ToolGateway._cached(invocation, cached)

        cost = invocation.spec.max_cost
        if cost > 0 and not BudgetManager.check_budget(invocation.principal.id, cost):
            return await ToolGateway._audit_and_fail(invocation, "Budget exceeded for this principal.")

        if invocation.spec.requires_approval or action == "REQUIRE_APPROVAL":
            denied = await ToolGateway._approval(invocation, task_context)
            if denied is not None:
                return denied

        # Never hold a claim while waiting for the owner's decision.
        if idem_key is not None:
            replay = await ToolGateway._claim(invocation, idem_key)
            if replay is not None:
                return replay

        blocked = await ToolGateway._reserve(invocation, idem_key)
        if blocked is not None:
            return blocked
        return await ToolGateway._run(invocation, executor_callback, idem_key)

    @staticmethod
    def _policy(invocation: ToolInvocation, task_context: TaskExecutionContext) -> PolicyDecision:
        proposal = ToolProposal(
            tool_call_id=invocation.tool_call_id,
            tool_name=invocation.tool_name,
            arguments=dict(invocation.arguments),
            run_id=invocation.run_id,
        )

        return PolicyEngine.authorize_tool(
            principal=invocation.principal,
            tool_spec=invocation.spec,
            tool_proposal=proposal,
            workspace_policy=workspace_policy(),
            budget_state=BudgetState(),
            task_context=task_context,
        )

    @staticmethod
    async def _validate_input(invocation: ToolInvocation) -> Optional[ToolResult]:
        """Resource checks, the approval and the executor all see the sanitized arguments."""
        try:
            sanitized_arguments = ToolGuardrail.validate_pre_execution(invocation.tool_name, dict(invocation.arguments))
        except Exception as exc:  # noqa: BLE001 - any guardrail error denies the call, audited
            return await ToolGateway._audit_and_fail(invocation, f"Tool guardrail rejected invocation: {exc}")

        invocation.arguments = dict(sanitized_arguments)

        try:
            ToolGuardrail.validate_resource_access(invocation.spec, invocation.arguments)
        except Exception as exc:  # noqa: BLE001 - any guardrail error denies the call, audited
            return await ToolGateway._audit_and_fail(invocation, f"Tool guardrail rejected invocation: {exc}")

        if invocation.spec.input_schema:
            try:
                import jsonschema

                jsonschema.validate(instance=invocation.arguments, schema=invocation.spec.input_schema)
            except Exception as exc:  # noqa: BLE001 - any schema error denies the call, audited
                return await ToolGateway._audit_and_fail(invocation, f"Schema validation failed: {exc}")
        return None

    @staticmethod
    async def _approval(invocation: ToolInvocation, task_context: TaskExecutionContext) -> Optional[ToolResult]:
        context: _ApprovalContext = {
            "session_id": invocation.session_id,
            "workspace_id": invocation.principal.workspace_id,
            "principal_id": invocation.principal.id,
            "run_id": invocation.run_id,
            "tool_name": invocation.tool_name,
            "arguments": invocation.arguments,
        }
        status = await ApprovalManager.check_approval_status(**context)
        # Only a missing request can open a new one. Expiry never grants consent.
        if status == "NONE":
            approval_id = await ApprovalManager.request_approval(
                **context,
                risk=invocation.spec.risk_level,
                requires_screen=(
                    task_context.input_channel == "voice" and invocation.spec.risk_level.upper() == "HIGH"
                ),
            )

            raise ApprovalRequiredError(
                f"Tool '{invocation.tool_name}' requires human approval.", approval_id=approval_id
            )

        if status == "WAITING_APPROVAL":
            raise ApprovalRequiredError(f"Tool '{invocation.tool_name}' is waiting for human approval.")

        if status == "DENIED":
            return await ToolGateway._audit_and_fail(invocation, "Tool approval was denied.")

        if status != "APPROVED":
            return await ToolGateway._audit_and_fail(invocation, "Approval state is invalid or unresolved.")
        return None

    @staticmethod
    async def _cached(invocation: ToolInvocation, cached: Any) -> ToolResult:
        audit_id = await ToolGateway._log_audit_async(
            invocation=invocation, success=True, error=None, decision="CACHED", execution_result=str(cached)
        )
        return ToolResult(success=True, output=cached, audit_id=audit_id)

    @staticmethod
    async def _claim(invocation: ToolInvocation, idem_key: str) -> Optional[ToolResult]:
        """Another caller may have finished between the initial lookup and approval."""
        state, cached = IdempotencyManager.claim(idem_key)
        waited = 0.0
        while state == BUSY and waited < IDEMPOTENT_WAIT_SECONDS:
            await asyncio.sleep(IDEMPOTENT_POLL_SECONDS)
            waited += IDEMPOTENT_POLL_SECONDS
            state, cached = IdempotencyManager.claim(idem_key)

        if state == DONE:
            return await ToolGateway._cached(invocation, cached)
        if state == BUSY:
            return await ToolGateway._audit_and_fail(invocation, "The same call is still running elsewhere.")
        return None

    @staticmethod
    async def _reserve(invocation: ToolInvocation, idem_key: Optional[str]) -> Optional[ToolResult]:
        """Persist intent before debiting the budget. Either failure releases the claim."""
        intent_audit_id = await ToolGateway._log_audit_async(
            invocation=invocation, success=False, error=None, decision="EXECUTING"
        )

        if not intent_audit_id:
            if idem_key is not None:
                IdempotencyManager.release(idem_key)
            return ToolResult(
                success=False, output=None, error="Audit log unavailable: tool execution blocked.", audit_id=None
            )

        if invocation.spec.max_cost > 0:
            consumed = BudgetManager.consume(invocation.principal.id, invocation.spec.max_cost)

            if not consumed:
                if idem_key is not None:
                    IdempotencyManager.release(idem_key)
                return await ToolGateway._audit_and_fail(invocation, "Budget became unavailable before execution.")
        return None

    @staticmethod
    def _output(invocation: ToolInvocation, raw_result: Any) -> str:
        guarded_result = ToolGuardrail.validate_post_execution(invocation.tool_name, raw_result)

        normalized_output = str(guarded_result)

        if len(normalized_output) > invocation.spec.max_output:
            # Keep failures from the middle of long logs before truncation (ADR-087).
            from app.core.output_compactor import compact_output

            normalized_output = compact_output(normalized_output, invocation.spec.max_output)

        if len(normalized_output) > invocation.spec.max_output:
            normalized_output = normalized_output[: invocation.spec.max_output] + "... [TRUNCATED]"
        return normalized_output

    @staticmethod
    def _duration(start_time: float) -> str:
        milliseconds = int((time.monotonic() - start_time) * 1000)
        tool_time(milliseconds / 1000)
        return f"{milliseconds}ms"

    @staticmethod
    async def _run(
        invocation: ToolInvocation, executor_callback: Callable[..., Any], idem_key: Optional[str]
    ) -> ToolResult:
        """Save the result before the final audit. Cancellation must propagate to the runtime."""
        start_time = time.monotonic()

        try:
            if executor_callback is None:
                raise RuntimeError("Tool executor callback is required.")

            raw_result = await executor_callback(**invocation.arguments)

            normalized_output = ToolGateway._output(invocation, raw_result)

            if idem_key is not None:
                IdempotencyManager.save_result(idem_key, normalized_output)

            duration = ToolGateway._duration(start_time)

            audit_id = await ToolGateway._log_audit_async(
                invocation=invocation,
                success=True,
                error=None,
                decision="ALLOW",
                execution_result=normalized_output,
                duration=duration,
            )

            return ToolResult(success=True, output=normalized_output, audit_id=audit_id)

        except asyncio.CancelledError:
            # Kill switch: the run was cancelled while this tool ran.
            if idem_key is not None:
                IdempotencyManager.release(idem_key)
            duration = ToolGateway._duration(start_time)

            await ToolGateway._log_audit_async(
                invocation=invocation,
                success=False,
                error="Cancelled by the kill switch.",
                decision="CANCELLED",
                duration=duration,
            )

            raise

        except Exception as exc:  # noqa: BLE001 - any tool error fails the call, audited
            if idem_key is not None:
                IdempotencyManager.release(idem_key)
            duration = ToolGateway._duration(start_time)

            error_message = redact_secrets(str(exc))[0]

            audit_id = await ToolGateway._log_audit_async(
                invocation=invocation, success=False, error=error_message, decision="ERROR", duration=duration
            )

            return ToolResult(success=False, output=None, error=error_message, audit_id=audit_id)


__all__ = ["ToolGateway", "ToolInvocation", "ToolResult"]
