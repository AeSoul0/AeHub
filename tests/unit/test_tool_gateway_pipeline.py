"""
@file tests/unit/test_tool_gateway_pipeline.py
@description Unit tests for the secure ToolGateway execution pipeline.

Covers identity, guardrails, schema validation, idempotency, budget,
approval, executor success, and execution failure paths without requiring
a live PostgreSQL connection.
"""

import asyncio
from functools import partial
from unittest.mock import AsyncMock, patch

import pytest
from gateway_test_data import make_invocation as invocation
from gateway_test_data import make_spec, policy_allow

from app.agent_engine.timings import timing_command
from app.contracts.errors import ApprovalRequiredError
from app.core.security import Principal
from app.runtime.tool_gateway import ToolGateway, ToolInvocation

# TEST FIXTURES


make_invocation = partial(invocation, "tester", "ws-test")


authorize_allow = partial(policy_allow, reason="test")


def run_gateway(invocation: ToolInvocation, executor):
    """Run the async gateway entry point from synchronous pytest code."""
    return asyncio.run(ToolGateway.execute(invocation, executor))


# TESTS


@pytest.mark.parametrize("outcome", ["ALLOW", "ERROR", "CANCELLED"])
def test_each_tool_attempt_records_its_audited_duration_once(outcome):
    failures = {"ERROR": RuntimeError, "CANCELLED": asyncio.CancelledError}
    executor = AsyncMock(return_value="done", side_effect=failures.get(outcome))
    with (
        patch("app.runtime.tool_gateway.time") as clock,
        patch.object(ToolGateway, "_log_audit_async", return_value="audit-1") as audit,
        timing_command() as timing,
    ):
        clock.monotonic.side_effect = [1, 1.25]
        attempt = ToolGateway._run(make_invocation(), executor, None)
        if outcome == "CANCELLED":
            with pytest.raises(asyncio.CancelledError):
                asyncio.run(attempt)
        else:
            assert asyncio.run(attempt).success == (outcome == "ALLOW")

    audit.assert_awaited_once()
    assert audit.await_args.kwargs["decision"] == outcome
    assert audit.await_args.kwargs["duration"] == "250ms"
    assert timing.phases["tools"] == 0.25


def test_execute_success():
    """Verify a successful invocation crosses the complete gateway pipeline."""

    invocation = make_invocation()

    async def executor(**kwargs):
        return "success_output"

    with (
        patch("app.runtime.tool_gateway.PolicyEngine.authorize_tool", side_effect=authorize_allow),
        patch(
            "app.runtime.tool_gateway.ToolGuardrail.validate_pre_execution", side_effect=lambda name, args: args
        ) as pre_guard,
        patch(
            "app.runtime.tool_gateway.ToolGuardrail.validate_post_execution", side_effect=lambda name, value: value
        ) as post_guard,
        patch("app.runtime.tool_gateway.ToolGateway._log_audit", return_value="audit-1"),
    ):
        result = run_gateway(invocation, executor)

    assert result.success is True
    assert result.output == "success_output"
    assert result.audit_id == "audit-1"

    pre_guard.assert_called_once()
    post_guard.assert_called_once()


def test_execute_guardrail_denies_dangerous_input():
    """Verify dangerous tool parameters are denied before execution."""

    invocation = make_invocation(arguments={"cmd": "rm -rf /"})

    async def executor(**kwargs):
        raise AssertionError("Executor must not run")

    with (
        patch("app.runtime.tool_gateway.PolicyEngine.authorize_tool", side_effect=authorize_allow),
        patch(
            "app.runtime.tool_gateway.ToolGuardrail.validate_pre_execution", side_effect=ValueError("dangerous command")
        ),
        patch("app.runtime.tool_gateway.ToolGateway._log_audit", return_value="audit-deny"),
    ):
        result = run_gateway(invocation, executor)

    assert result.success is False
    assert "guardrail" in result.error.lower()
    assert result.audit_id == "audit-deny"


def test_execute_idempotency_returns_cached_result():
    """Verify a cached idempotent call never invokes the executor."""

    invocation = make_invocation(spec=make_spec(idempotent=True))

    async def executor(**kwargs):
        raise AssertionError("Cached invocation must not execute")

    with (
        patch("app.runtime.tool_gateway.PolicyEngine.authorize_tool", side_effect=authorize_allow),
        patch("app.runtime.tool_gateway.ToolGuardrail.validate_pre_execution", side_effect=lambda name, args: args),
        patch("app.runtime.tool_gateway.IdempotencyManager.get_result", return_value="cached-value"),
        patch("app.runtime.tool_gateway.ToolGateway._log_audit", return_value="audit-cache"),
    ):
        result = run_gateway(invocation, executor)

    assert result.success is True
    assert result.output == "cached-value"
    assert result.audit_id == "audit-cache"


def test_idempotency_key_is_scoped_to_execution_identity():
    """Verify distinct principals and tool calls cannot share a cache key."""

    first = make_invocation(spec=make_spec(idempotent=True))

    second = make_invocation(spec=make_spec(idempotent=True))

    second.principal = Principal(id="other-user", role="user", workspace_id="ws-test")

    second.tool_call_id = "call-other"

    assert ToolGateway._idempotency_key(first) != (ToolGateway._idempotency_key(second))


def test_execute_requires_approval():
    """Verify approval-gated tools pause before execution."""

    invocation = make_invocation(spec=make_spec(risk_level="HIGH", requires_approval=True))

    async def executor(**kwargs):
        raise AssertionError("Approval-gated executor must not run")

    check_approval = AsyncMock(return_value="NONE")
    request_approval = AsyncMock(return_value="approval-1")

    with (
        patch("app.runtime.tool_gateway.PolicyEngine.authorize_tool", side_effect=authorize_allow),
        patch("app.runtime.tool_gateway.ToolGuardrail.validate_pre_execution", side_effect=lambda name, args: args),
        patch("app.runtime.tool_gateway.ApprovalManager.check_approval_status", new=check_approval),
        patch("app.runtime.tool_gateway.ApprovalManager.request_approval", new=request_approval),
    ):
        try:
            run_gateway(invocation, executor)
            raise AssertionError("Expected approval pause")
        except ApprovalRequiredError as exc:
            assert "requires human approval" in str(exc)

    check_approval.assert_awaited_once_with(
        session_id="session-test",
        workspace_id="ws-test",
        principal_id="tester",
        run_id="run-test",
        tool_name="test_tool",
        arguments={"value": "hello"},
    )

    request_approval.assert_awaited_once_with(
        session_id="session-test",
        workspace_id="ws-test",
        principal_id="tester",
        run_id="run-test",
        tool_name="test_tool",
        arguments={"value": "hello"},
        risk="HIGH",
        requires_screen=False,
    )


def test_execute_approval_denied_before_side_effect():
    """Verify explicit approval denial never reaches the executor."""

    invocation = make_invocation(spec=make_spec(risk_level="HIGH", requires_approval=True))

    async def executor(**kwargs):
        raise AssertionError("Denied tool must not execute")

    with (
        patch("app.runtime.tool_gateway.PolicyEngine.authorize_tool", side_effect=authorize_allow),
        patch("app.runtime.tool_gateway.ToolGuardrail.validate_pre_execution", side_effect=lambda name, args: args),
        patch("app.runtime.tool_gateway.ApprovalManager.check_approval_status", new=AsyncMock(return_value="DENIED")),
        patch("app.runtime.tool_gateway.ToolGateway._log_audit", return_value="audit-deny"),
    ):
        result = run_gateway(invocation, executor)

    assert result.success is False
    assert result.error == "Tool approval was denied."
    assert result.audit_id == "audit-deny"


def test_execute_unknown_approval_state_fails_closed():
    """Verify malformed approval states cannot authorize execution."""

    invocation = make_invocation(spec=make_spec(risk_level="HIGH", requires_approval=True))

    async def executor(**kwargs):
        raise AssertionError("Invalid approval state must not execute")

    with (
        patch("app.runtime.tool_gateway.PolicyEngine.authorize_tool", side_effect=authorize_allow),
        patch("app.runtime.tool_gateway.ToolGuardrail.validate_pre_execution", side_effect=lambda name, args: args),
        patch("app.runtime.tool_gateway.ApprovalManager.check_approval_status", new=AsyncMock(return_value="UNKNOWN")),
        patch("app.runtime.tool_gateway.ToolGateway._log_audit", return_value="audit-invalid"),
    ):
        result = run_gateway(invocation, executor)

    assert result.success is False
    assert "invalid or unresolved" in result.error.lower()


def test_execute_budget_denied_before_side_effect():
    """Verify insufficient budget prevents task creation and execution."""

    invocation = make_invocation(spec=make_spec(max_cost=100.0))

    async def executor(**kwargs):
        raise AssertionError("Budget-denied tool must not execute")

    with (
        patch("app.runtime.tool_gateway.PolicyEngine.authorize_tool", side_effect=authorize_allow),
        patch("app.runtime.tool_gateway.ToolGuardrail.validate_pre_execution", side_effect=lambda name, args: args),
        patch("app.runtime.tool_gateway.BudgetManager.check_budget", return_value=False) as check_budget,
        patch("app.runtime.tool_gateway.ToolGateway._log_audit", return_value="audit-budget"),
    ):
        result = run_gateway(invocation, executor)

    assert result.success is False
    assert result.error == "Budget exceeded for this principal."

    check_budget.assert_called_once_with("tester", 100.0)


def test_execute_budget_is_consumed_only_after_approval():
    """Verify a budgeted approved call consumes budget before execution."""

    invocation = make_invocation(spec=make_spec(risk_level="HIGH", max_cost=2.5, requires_approval=True))

    async def executor(**kwargs):
        return "executed"

    with (
        patch("app.runtime.tool_gateway.PolicyEngine.authorize_tool", side_effect=authorize_allow),
        patch("app.runtime.tool_gateway.ToolGuardrail.validate_pre_execution", side_effect=lambda name, args: args),
        patch("app.runtime.tool_gateway.BudgetManager.check_budget", return_value=True),
        patch("app.runtime.tool_gateway.ApprovalManager.check_approval_status", new=AsyncMock(return_value="APPROVED")),
        patch("app.runtime.tool_gateway.BudgetManager.consume", return_value=True) as consume_budget,
        patch("app.runtime.tool_gateway.ToolGuardrail.validate_post_execution", side_effect=lambda name, value: value),
        patch("app.runtime.tool_gateway.ToolGateway._log_audit", return_value="audit-approved"),
    ):
        result = run_gateway(invocation, executor)

    assert result.success is True
    assert result.output == "executed"

    consume_budget.assert_called_once_with("tester", 2.5)


def test_execute_refuses_an_invocation_without_principal():
    """The contract refuses a missing principal; one built without validation is refused by the gateway (fail closed)."""

    valid = make_invocation()
    invocation = ToolInvocation.model_construct(**{**valid.__dict__, "principal": None})

    async def executor(**kwargs):
        raise AssertionError("Executor must not run")

    with patch("app.runtime.tool_gateway.ToolGateway._log_audit", return_value="audit-deny") as log_audit:
        result = run_gateway(invocation, executor)

    assert result.success is False
    assert result.error == "Unauthorized: missing principal."
    assert result.audit_id == "audit-deny"
    assert log_audit.call_args.kwargs["decision"] == "DENY"
