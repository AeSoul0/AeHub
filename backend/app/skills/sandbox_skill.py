"""
@file backend/app/skills/sandbox_skill.py
@description Native isolated execution skill for A.U.R.O.R.A.

Provides controlled Python and shell execution through the existing sandbox
manager. The skill exposes regular Python callables and does not depend on
an external tool-decorator framework.

Without Docker (ADR-094) the two tools are not offered: the model is never
handed a tool that cannot run, and the code never runs on the host instead.
With Docker installed but stopped they stay, and a call answers at once that
Docker must be started. Without Docker but with wasmtime (the desktop app,
ADR-095) Python is offered and runs in WebAssembly; the shell is not.
`sync_sandbox_tools` re-reads this when the Tools
page asks, so installing Docker needs no restart.
"""

from __future__ import annotations

import logging
import os
from typing import Any, Callable, Dict, List

from app.workers import sandbox as sandbox_worker
from app.workers import wasi_python
from app.workers.sandbox import sandbox_manager

from .base import BaseSkill, BuiltinSkill, RiskLevel, SkillMetadata, ToolMetadata, object_schema, tool_map

logger = logging.getLogger(__name__)


# PYTHON SANDBOX TOOL


async def execute_python_code(code: str) -> str:
    """
    Execute Python code inside the isolated sandbox.
    """
    result = await sandbox_manager.execute_python(code)

    if result.exit_code == 0:
        return f"Output:\n{result.stdout}"

    return f"Execution failed (exit code {result.exit_code}):\nStdout:\n{result.stdout}\nStderr:\n{result.stderr}"


# SHELL SANDBOX TOOL


async def execute_shell_script(command: str) -> str:
    """
    Execute a shell command inside the isolated sandbox.
    """
    result = await sandbox_manager.execute_shell(command)

    if result.exit_code == 0:
        return f"Output:\n{result.stdout}"

    return f"Command failed (exit code {result.exit_code}):\nStdout:\n{result.stdout}\nStderr:\n{result.stderr}"


# SANDBOX SKILL


def _sandbox_tool(
    *,
    name: str,
    description: str,
    examples: List[str],
    risk_level: RiskLevel,
    requires_approval: bool,
    sandbox_profile: str,
    field: str,
) -> ToolMetadata:
    return ToolMetadata(
        name=name,
        examples=examples,
        description=description,
        risk_level=risk_level,
        requires_approval=requires_approval,
        permissions_required=[],
        network_access=False,
        filesystem_access=False,
        max_runtime=30,
        max_output=10_000,
        max_cost=0.0,
        idempotent=False,
        input_schema=object_schema({field: {"type": "string"}}, [field]),
        output_schema={"type": "string"},
        sandbox_profile=sandbox_profile,
        audit_policy="standard",
    )


class SandboxSkill(BuiltinSkill):
    """
    Provides isolated code and shell execution capabilities.
    """

    _definition = SkillMetadata(
        name="sandbox",
        description="Provides isolated Python and shell execution through the A.U.R.O.R.A. sandbox manager.",
        version="1.0.0",
    )

    @property
    def tools(self) -> List[Callable[..., Any]]:
        """
        Return the executable sandbox tools.
        """
        if not os.getenv("AEHUB_SANDBOX_URL", "").strip():
            if os.getenv("AEHUB_IN_CONTAINER") == "1":
                return []
            if sandbox_worker.docker_cli() is None:
                # Python can still run in WebAssembly (ADR-095); a shell cannot.
                return [execute_python_code] if wasi_python.enabled() else []
        return [execute_python_code, execute_shell_script]

    def get_tool_metadata(self) -> Dict[str, ToolMetadata]:
        """
        Return security and execution metadata for sandbox tools.
        """
        offered = {tool.__name__ for tool in self.tools}
        if not offered:
            return {}
        python_description = "Execute Python code in an isolated sandbox."
        if "execute_shell_script" not in offered:
            # WebAssembly (ADR-095): the model should not reach for packages.
            python_description += (
                " Standard library only: no pip packages, no network, no files of the computer."
                " Files the code writes in /tmp/out become drafts of this conversation, which the owner"
                " previews and saves (charts, tables, exports)."
            )
        every = tool_map(
            _sandbox_tool(
                name="execute_python_code",
                description=python_description,
                examples=["calcola", "codice python", "script", "conto", "calculate", "compute", "python code", "math"],
                risk_level=RiskLevel.MEDIUM,
                requires_approval=False,
                sandbox_profile="python",
                field="code",
            ),
            _sandbox_tool(
                name="execute_shell_script",
                description="Execute a shell command in the isolated sandbox.",
                examples=["comando", "terminale", "shell", "bash", "command", "terminal"],
                risk_level=RiskLevel.HIGH,
                requires_approval=True,
                sandbox_profile="shell",
                field="command",
            ),
        )
        return {name: metadata for name, metadata in every.items() if name in offered}


def sync_sandbox_tools(state: str, registry: Any = None) -> None:
    """
    Offer or withdraw the sandbox tools after the sandbox's state changed
    (Docker installed or removed while ÆHub runs). Nothing changes when the
    registered tools already match.
    """
    from .registry import skill_registry

    registry = registry or skill_registry
    skill = registry.get_skill("sandbox")
    if skill is None:
        return
    offered = set(registry.get_skill_tool_names("sandbox"))
    wanted = {tool.__name__ for tool in skill.tools}
    if offered != wanted:
        registry.refresh_skill("sandbox")
        logger.info("Sandbox tools %s (Docker: %s).", "offered" if wanted else "withdrawn", state)


def get_skill() -> BaseSkill:
    """
    Create the sandbox skill instance.
    """
    return SandboxSkill()
