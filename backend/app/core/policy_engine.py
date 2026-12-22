"""
@file backend/app/core/policy_engine.py
@description The authorization boundary of tool calls: the tools switched
off from the Control Plane, the workspace policy as configured now, and the
policy engine that allows, denies or asks approval for a proposal.
Re-exported by app.core.security, where it was defined before.
"""

from typing import Collection, FrozenSet, Optional

from app.contracts.models import PolicyDecision, PolicyDecisionEnum, ToolProposal, ToolSpec
from app.core.principal import (
    ROLE_PERMISSIONS,
    BudgetState,
    Permission,
    Principal,
    SubagentCapabilitySet,
    TaskExecutionContext,
    WorkspacePolicy,
)
from app.core.runtime_config import config_value


def disabled_tools() -> FrozenSet[str]:
    """
    Tool names in AEHUB_DISABLED_TOOLS (Control Plane, then environment).
    """
    configured = config_value("AEHUB_DISABLED_TOOLS", "") or ""

    return frozenset(name.strip() for name in configured.split(",") if name.strip())


def workspace_policy(workspace_id: Optional[str] = None) -> WorkspacePolicy:
    """
    The policy of the workspace as configured now.
    """
    return WorkspacePolicy(denied_tools=sorted(disabled_tools()), workspace_id=workspace_id)


def _deny(reason: str) -> PolicyDecision:
    return PolicyDecision(decision=PolicyDecisionEnum.DENY, reason=reason)


def _require_approval(reason: str) -> PolicyDecision:
    return PolicyDecision(decision=PolicyDecisionEnum.REQUIRE_APPROVAL, reason=reason)


def _access_denial(tool: ToolSpec, permissions: Collection[str], actor: str) -> Optional[str]:
    if tool.network_access and Permission.NETWORK_ACCESS.value not in permissions:
        return f"{actor} lacks NETWORK_ACCESS permission."
    if tool.filesystem_access and Permission.FILESYSTEM_ACCESS.value not in permissions:
        return f"{actor} lacks FILESYSTEM_ACCESS permission."
    return None


def _delegation_denial(
    tool: ToolSpec, required: Permission, workspace: str, capabilities: Optional[SubagentCapabilitySet]
) -> Optional[str]:
    # Delegations carry explicit permission names. Never fall back to the parent's role.
    if capabilities is None:
        return "Subagent lacks explicit capability set."
    if capabilities.workspace != workspace:
        return "Subagent capability workspace mismatch."
    if "*" not in capabilities.allowed_tools and tool.name not in capabilities.allowed_tools:
        return f"Tool {tool.name} is not delegated."
    permissions = capabilities.permissions
    if required.value not in permissions:
        return f"Subagent lacks permission '{required.value}'."
    for permission in tool.permissions:
        if permission not in permissions:
            return f"Subagent lacks tool permission '{permission}'."
    return _access_denial(tool, permissions, "Subagent")


def _role_denial(tool: ToolSpec, required: Permission, principal: Principal) -> Optional[str]:
    permissions = ROLE_PERMISSIONS.get(principal.role, [])
    if required not in permissions:
        return f"Principal role '{principal.role.value}' lacks permission '{required.value}'."
    for permission in tool.permissions:
        try:
            requested = Permission(permission)
        except ValueError:
            return f"Unknown tool permission '{permission}'."
        if requested not in permissions:
            return f"Principal lacks required tool permission '{permission}'."
    return _access_denial(tool, permissions, "Principal")


class PolicyEngine:
    """
    Central authorization boundary.

    No LLM output is trusted directly. Authorization is derived from:
    - principal RBAC;
    - workspace policy;
    - delegated subagent capabilities;
    - network/filesystem permissions;
    - budget;
    - tool/proposal consistency.
    """

    @staticmethod
    def authorize_tool(
        principal: Optional[Principal],
        tool_spec: ToolSpec,
        tool_proposal: ToolProposal,
        workspace_policy: WorkspacePolicy,
        budget_state: BudgetState,
        task_context: TaskExecutionContext,
    ) -> PolicyDecision:
        # Stop at the first denial. Approval cannot grant missing permissions.
        if principal is None:
            return _deny("Missing principal.")
        name = tool_spec.name
        if name != tool_proposal.tool_name:
            return _deny("Tool proposal does not match ToolSpec.")
        if workspace_policy.workspace_id and principal.workspace_id != workspace_policy.workspace_id:
            return _deny("Principal workspace does not match policy workspace.")
        if task_context.workspace_id and principal.workspace_id != task_context.workspace_id:
            return _deny("Principal workspace does not match execution workspace.")
        if tool_spec.max_cost > 0 and budget_state.remaining < tool_spec.max_cost:
            return _deny("Insufficient execution budget.")
        if task_context.exposed_tools is not None and name not in task_context.exposed_tools:
            return _deny(f"Tool {name} is not among the tools picked for this task.")
        if name in workspace_policy.denied_tools:
            return _deny(f"Tool {name} is disabled in the Control Plane.")
        allowed = workspace_policy.allowed_tools
        if "*" not in allowed and name not in allowed:
            return _deny(f"Tool {name} denied by WorkspacePolicy.")

        high_risk = tool_spec.risk_level.upper() == "HIGH"
        required = Permission.EXECUTE_SENSITIVE_TOOL if high_risk else Permission.EXECUTE_SAFE_TOOL
        if task_context.is_subagent:
            denial = _delegation_denial(tool_spec, required, principal.workspace_id, task_context.subagent_capabilities)
        else:
            denial = _role_denial(tool_spec, required, principal)
        if denial:
            return _deny(denial)

        if tool_spec.requires_approval:
            return _require_approval("Tool requires explicit approval.")
        # Untrusted content can steer the next proposal even when the tool itself needs no approval.
        if task_context.untrusted_context and high_risk:
            return _require_approval("HIGH-risk action proposed after untrusted content requires explicit approval.")
        if task_context.input_channel == "voice" and high_risk:
            return _require_approval("HIGH-risk action asked by voice requires approval on screen.")
        return PolicyDecision(decision=PolicyDecisionEnum.ALLOW, reason="Permission granted by role and policies.")
