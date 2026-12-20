"""
@file tests/security/test_policy.py
@description Unit tests for the canonical PolicyEngine contract.
"""

from gateway_test_data import make_proposal, policy_tool

from app.core.security import BudgetState, PolicyEngine, Principal, TaskExecutionContext, WorkspacePolicy


def decide(tool, *, user="u1", role="user", context=None):
    return PolicyEngine.authorize_tool(
        Principal(id=user, role=role, workspace_id="w1"),
        tool,
        make_proposal(tool.name),
        WorkspacePolicy(workspace_id="w1"),
        BudgetState(remaining=10),
        context or TaskExecutionContext(workspace_id="w1"),
    )


def test_policy_engine_allow_safe_tool():
    assert decide(policy_tool()).decision == "ALLOW"


def test_policy_engine_deny_sensitive_tool_without_permission():
    decision = decide(policy_tool("dangerous_tool", "HIGH"))
    assert decision.decision == "DENY"
    assert "permission" in (decision.reason or "").lower()


def test_policy_engine_requires_approval_for_sensitive_tool_with_permission():
    tool = policy_tool("dangerous_tool", "HIGH", requires_approval=True)
    assert decide(tool, user="admin1", role="admin").decision == "REQUIRE_APPROVAL"


def test_missing_access_precedes_approval_and_reports_network_first():
    decision = decide(policy_tool(network=True, filesystem=True, requires_approval=True))
    assert decision.decision == "DENY"
    assert decision.reason == "Principal lacks NETWORK_ACCESS permission."


def test_untrusted_content_precedes_voice_for_high_risk_approval():
    context = TaskExecutionContext(workspace_id="w1", untrusted_context=True, input_channel="voice")
    decision = decide(policy_tool(risk="HIGH"), role="admin", context=context)
    assert decision.decision == "REQUIRE_APPROVAL"
    assert decision.reason == "HIGH-risk action proposed after untrusted content requires explicit approval."
