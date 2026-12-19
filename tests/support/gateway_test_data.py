"""
@file tests/support/gateway_test_data.py
@description Tool contracts and invocations shared by gateway tests.
"""

from unittest.mock import MagicMock

from app.contracts.models import ToolSpec
from app.core.security import Principal, RoleEnum
from app.runtime.tool_gateway import ToolInvocation


def make_spec(
    *,
    name: str = "test_tool",
    description: str = "Test tool",
    max_output: int = 4000,
    risk_level: str = "LOW",
    max_cost: float = 0.0,
    idempotent: bool = False,
    requires_approval: bool = False,
) -> ToolSpec:
    """
    Build a complete ToolSpec using the canonical runtime contract.
    """
    return ToolSpec(
        name=name,
        version="1.0.0",
        description=description,
        input_schema={},
        output_schema={},
        risk_level=risk_level,
        permissions=[],
        network_access=False,
        filesystem_access=False,
        max_runtime=10,
        max_output=max_output,
        max_cost=max_cost,
        idempotent=idempotent,
        requires_approval=requires_approval,
        sandbox_profile="default",
        audit_policy="standard",
    )


def make_invocation(
    principal_id: str = "principal-test",
    workspace_id: str = "workspace-test",
    *,
    spec: ToolSpec | None = None,
    arguments: dict | None = None,
) -> ToolInvocation:
    """
    Build an isolated ToolInvocation with complete security context.
    """
    principal = Principal(id=principal_id, role="user", workspace_id=workspace_id)

    return ToolInvocation(
        tool_name="test_tool",
        arguments=arguments or {"value": "hello"},
        principal=principal,
        session_id="session-test",
        spec=spec or make_spec(),
        tool_call_id="call-test",
        run_id="run-test",
    )


def audit_invocation(call: str = "call_1", *, max_output: int = 4000) -> ToolInvocation:
    spec = make_spec(name="write_note", description="Write a note.", max_output=max_output)
    return ToolInvocation(
        tool_name=spec.name,
        arguments={"text": "hello"},
        principal=Principal(id="u1", role=RoleEnum.USER, workspace_id="w1"),
        session_id="s1",
        spec=spec,
        tool_call_id=call,
        run_id="run_1",
    )


def policy_allow(*args, reason="Unit-test authorization granted.", **kwargs):
    return MagicMock(decision="ALLOW", reason=reason)
