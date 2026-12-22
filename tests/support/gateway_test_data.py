"""
@file tests/support/gateway_test_data.py
@description Tool contracts and invocations shared by gateway and policy tests.
"""

from unittest.mock import MagicMock

from app.contracts.models import ToolProposal, ToolSpec
from app.core.security import Principal, RoleEnum
from app.runtime.tool_gateway import ToolInvocation


def make_spec(
    *,
    name: str = "test_tool",
    description: str = "Test tool",
    version: str = "1.0.0",
    audit_policy: str = "standard",
    permissions: list[str] | None = None,
    network: bool = False,
    filesystem: bool = False,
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
        version=version,
        description=description,
        input_schema={},
        output_schema={},
        risk_level=risk_level,
        permissions=permissions or [],
        network_access=network,
        filesystem_access=filesystem,
        max_runtime=10,
        max_output=max_output,
        max_cost=max_cost,
        idempotent=idempotent,
        requires_approval=requires_approval,
        sandbox_profile="default",
        audit_policy=audit_policy,
    )


def policy_tool(name: str = "safe_tool", risk: str = "LOW", **options) -> ToolSpec:
    return make_spec(
        name=name,
        risk_level=risk,
        version="1",
        description="test tool",
        max_output=1000,
        audit_policy="default",
        **options,
    )


def make_proposal(tool_name: str = "safe_tool") -> ToolProposal:
    return ToolProposal(tool_call_id="call-1", tool_name=tool_name, arguments={}, run_id="run-1")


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
