"""
@file backend/app/skills/base.py
@description Native skill and tool metadata contracts for A.U.R.O.R.A.

This module defines framework-agnostic skill metadata and executable tool
contracts. Skills expose regular Python callables; the AgentRuntime decides
how those callables are executed and does not require a specific LLM framework.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Any, Callable, ClassVar, Dict, List, Optional, Sequence

from pydantic import BaseModel, Field

# SKILL METADATA


class RiskLevel(str, Enum):
    """
    Defines the execution risk associated with a registered tool.
    """

    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class ToolMetadata(BaseModel):
    """
    Describes one executable tool exposed by a skill.

    Security-sensitive execution properties are part of the metadata contract
    so they can be propagated into the canonical ToolSpec without being lost.
    """

    name: str
    description: str

    risk_level: RiskLevel = RiskLevel.LOW
    requires_approval: bool = False

    permissions_required: List[str] = Field(default_factory=list)

    network_access: bool = False
    filesystem_access: bool = False

    # Whether the output carries third-party content (web pages, files, MCP
    # servers) that may hold injected instructions. None derives it from
    # network_access / filesystem_access.
    untrusted_output: Optional[bool] = None

    max_runtime: int = 30
    max_output: int = 4000
    max_cost: float = 0.0

    idempotent: bool = False

    # Successful calls change a file (the `path` or `file_path` argument);
    # counted against AEHUB_RUN_MAX_FILES_MODIFIED.
    modifies_files: bool = False

    input_schema: Dict[str, Any] = Field(default_factory=dict)
    output_schema: Dict[str, Any] = Field(default_factory=dict)

    sandbox_profile: str = "default"
    audit_policy: str = "standard"

    # Words a user may use to ask for this tool, in Italian and English. Only
    # the skill index reads them (M15): they pick the tools a run is shown,
    # they never reach the model.
    examples: List[str] = Field(default_factory=list)

    # Separate entries of the skill index for a tool that stands for many
    # things (use_skill: one entry per imported skill, ADR-109). Each entry
    # is found on its own, instead of one long text that ranks low and that
    # the embedder cuts. Only the skill index reads them.
    index_entries: List[str] = Field(default_factory=list)


def tool_map(*tools: ToolMetadata) -> Dict[str, ToolMetadata]:
    """Use each tool's declared name as its registry key."""
    return {tool.name: tool for tool in tools}


def object_schema(properties: Dict[str, Any], required: Optional[List[str]] = None) -> Dict[str, Any]:
    """Closed input object. An absent required list differs from an explicit empty one."""
    schema: Dict[str, Any] = {"type": "object", "properties": properties}
    if required is not None:
        schema["required"] = required
    schema["additionalProperties"] = False
    return schema


class SkillMetadata(BaseModel):
    """
    Describes an installed A.U.R.O.R.A. skill.
    """

    name: str = Field(..., description="Unique identifier for the skill.")

    description: str = Field(..., description="Human-readable description of the skill.")

    version: str = "1.0.0"
    author: str = "AeSoul"


@dataclass(frozen=True)
class ToolFactory:
    """Shared input and output contracts for a family of text-returning tools."""

    examples: Dict[str, List[str]]
    permission: str
    max_runtime: int
    max_output: int
    network_access: bool = False
    filesystem_access: bool = False

    def __call__(
        self,
        name: str,
        description: str,
        risk: RiskLevel,
        properties: Dict[str, Any],
        required: List[str],
        **extra: Any,
    ) -> ToolMetadata:
        extra.setdefault("idempotent", False)
        extra.setdefault("permissions_required", [self.permission])
        if self.network_access:
            extra.setdefault("network_access", True)
        if self.filesystem_access:
            extra.setdefault("filesystem_access", True)
        return ToolMetadata(
            name=name,
            examples=self.examples[name],
            description=description,
            risk_level=risk,
            max_runtime=self.max_runtime,
            max_output=self.max_output,
            input_schema=object_schema(properties, required),
            output_schema={"type": "string"},
            **extra,
        )


# BASE SKILL CONTRACT


class BaseSkill:
    """
    Framework-agnostic base class for A.U.R.O.R.A. skills.

    A skill may expose:
    - executable Python callables;
    - tool metadata used by authorization;
    - additional system instructions;
    - permission requirements.

    The callables are plain Python functions: no decorator of an external
    framework is needed.
    """

    @property
    def metadata(self) -> SkillMetadata:
        """
        Return the metadata describing this skill.
        """
        raise NotImplementedError("BaseSkill subclasses must implement the metadata property.")

    @property
    def tools(self) -> List[Callable[..., Any]]:
        """
        Return the executable Python callables exposed by this skill.
        """
        return []

    def get_tool_metadata(self) -> Dict[str, ToolMetadata]:
        """
        Return metadata for every executable tool exposed by the skill.

        The dictionary key must match the callable/tool name used by the
        SkillRegistry and AgentRuntime.
        """
        return {}


class BuiltinSkill(BaseSkill):
    """Skills with a fixed identity declare it once, independently of tool availability."""

    _definition: ClassVar[SkillMetadata]
    _fixed_tools: ClassVar[Sequence[Callable[..., Any]]] = ()

    @property
    def tools(self) -> List[Callable[..., Any]]:
        """Return a fresh list. Skills with runtime availability checks override this property."""
        return list(self._fixed_tools)

    @property
    def metadata(self) -> SkillMetadata:
        # Keep mutations local to the caller, as with dynamically generated metadata.
        return self._definition.model_copy()
