"""
@file backend/app/skills/memory_skill.py
@description Native memory skill for the A.U.R.O.R.A. Agent Engine.

This module exposes memory operations as framework-agnostic Python callables.
Execution context is supplied only by the trusted AgentRuntime and contains
the authenticated session and workspace boundaries.

No implicit default session is used.
"""

from __future__ import annotations

import contextvars
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional

from app.memory.store import MemoryKind, MemoryStore

from .base import BaseSkill, BuiltinSkill, RiskLevel, SkillMetadata, ToolMetadata, object_schema, tool_map

# TRUSTED EXECUTION CONTEXT


@dataclass(frozen=True)
class MemoryScope:
    """
    Trusted memory scope of the tool call in progress.

    trusted is False when the run context already holds untrusted content:
    whatever the model saves then may be attacker-influenced, so it is
    stored as untrusted and never becomes a preference or rule (M6).
    """

    session_id: str
    workspace_id: str
    principal_id: Optional[str] = None
    trusted: bool = True


_memory_context: contextvars.ContextVar[Optional[MemoryScope]] = contextvars.ContextVar(
    "aehub_memory_context", default=None
)


def set_memory_context(
    session_id: str, workspace_id: str, principal_id: Optional[str] = None, trusted: bool = True
) -> None:
    """
    Install the authenticated memory scope for the current execution context.

    This function is intended to be called only by trusted runtime code.
    """
    if not session_id:
        raise ValueError("Memory session_id is required.")

    if not workspace_id:
        raise ValueError("Memory workspace_id is required.")

    _memory_context.set(
        MemoryScope(session_id=session_id, workspace_id=workspace_id, principal_id=principal_id, trusted=trusted)
    )


def clear_memory_context() -> None:
    """
    Clear the current memory execution context.
    """
    _memory_context.set(None)


def _require_memory_scope() -> MemoryScope:
    """
    Return the authenticated memory scope or fail closed.
    """
    scope = _memory_context.get()

    if scope is None:
        raise PermissionError("Memory execution context is not available.")

    if not scope.session_id or not scope.workspace_id:
        raise PermissionError("Memory execution context is incomplete.")

    return scope


def current_memory_scope() -> MemoryScope:
    """
    The authenticated scope of the tool call in progress, for other native
    skills that need the caller's workspace (fails closed outside a call).
    """
    return _require_memory_scope()


def _same(left: str, right: str) -> bool:
    return " ".join(left.lower().split()) == " ".join(right.lower().split())


def _save(content: str, kind: MemoryKind, label: str, tool: str, replaces: str = "") -> str:
    """
    Persist content in the long-term store of the authenticated principal.

    Conflicting facts (Z7, ADR-072): when memories of the same kind look
    similar, nothing is saved until the model says what to do: `replaces`
    names the memory the new one makes out of date (by its text or id), or
    "none" keeps both. In doubt, it asks the user. Content from an untrusted
    source never replaces a trusted memory.
    """
    if not content or not content.strip():
        raise ValueError(f"{label} memory content cannot be empty: say what to remember.")

    scope = _require_memory_scope()

    if not scope.principal_id:
        raise PermissionError("Memory execution context has no principal.")

    content = content.strip()
    replaces = (replaces or "").strip()
    store = MemoryStore(workspace_id=scope.workspace_id, principal_id=scope.principal_id)
    similar = store.similar(content, kind)
    replaced = None

    if replaces.lower() != "none":
        if not replaces and similar:
            listed = "\n".join(f'- "{hit.content}" (id {hit.id})' for hit in similar)
            return (
                f"{label} memory not saved yet: similar memories exist.\n{listed}\n"
                f"If the new one makes one of them out of date, call {tool} again with "
                "replaces set to that memory's text. If both are true, call it with "
                'replaces="none". If you cannot tell which is right, ask the user first.'
            )

        if replaces:
            replaced = next((hit for hit in similar if hit.id == replaces or _same(hit.content, replaces)), None)

            if replaced is None:
                return (
                    f"{label} memory not saved: no similar memory matches replaces={replaces!r}. "
                    'Use the text of one of the similar memories, or "none".'
                )

            if replaced.trusted and not scope.trusted:
                return (
                    f"{label} memory not saved: content from an untrusted source cannot replace "
                    "a memory the user gave. Ask the user which is right."
                )

    if replaced is not None:
        store.delete(replaced.id)

    store.add(content, kind, trusted=scope.trusted, source="agent", session_id=scope.session_id)

    suffix = "" if scope.trusted else " (stored as untrusted)"

    if replaced is not None:
        return f"{label} memory saved{suffix}: {content} (it replaces: {replaced.content})"

    return f"{label} memory saved{suffix}: {content}"


# NATIVE MEMORY TOOLS


def save_semantic_memory(fact: str, replaces: str = "") -> str:
    """
    Persist a durable fact about the user or their projects.
    When similar memories exist it asks what to do: replaces is the text of
    the one this makes out of date, or "none" to keep both.
    """
    return _save(fact, MemoryKind.FACT, "Semantic", "save_semantic_memory", replaces)


def save_procedural_memory(rule: str, replaces: str = "") -> str:
    """
    Persist a durable procedure or working rule.
    When similar memories exist it asks what to do: replaces is the text of
    the one this makes out of date, or "none" to keep both.
    """
    return _save(rule, MemoryKind.RULE, "Procedural", "save_procedural_memory", replaces)


def save_user_preference(preference: str, replaces: str = "") -> str:
    """
    Persist a durable user preference (tone, language, habits).
    When similar memories exist it asks what to do: replaces is the text of
    the one this makes out of date, or "none" to keep both.
    """
    return _save(preference, MemoryKind.PREFERENCE, "Preference", "save_user_preference", replaces)


# SKILL DEFINITION


def _memory_tool(name: str, description: str, examples: List[str], field: str) -> ToolMetadata:
    """Each write gets its own schema, including the optional replacement."""
    return ToolMetadata(
        name=name,
        description=description,
        examples=examples,
        risk_level=RiskLevel.LOW,
        permissions_required=["memory:write"],
        input_schema=object_schema(
            {
                field: {"type": "string", "minLength": 1},
                "replaces": {
                    "type": "string",
                    "maxLength": 2000,
                    "description": 'Only after a reply that similar memories exist: the text of the one this makes out of date, or "none" to keep both.',
                },
            },
            [field],
        ),
        output_schema={"type": "string"},
        max_output=2000,
        idempotent=False,
        audit_policy="standard",
    )


class MemorySkill(BuiltinSkill):
    """
    Native A.U.R.O.R.A. memory skill.

    The skill only exposes explicitly registered callables and security
    metadata. Runtime identity is never inferred from a global default.
    """

    _definition = SkillMetadata(
        name="memory",
        description="Allows A.U.R.O.R.A. to persist facts, rules and user preferences that are recalled in later sessions.",
        version="1.1.0",
    )

    @property
    def tools(self) -> List[Callable[..., Any]]:
        """
        Return the native executable tools exposed by this skill.
        """
        return [save_semantic_memory, save_procedural_memory, save_user_preference]

    def get_tool_metadata(self) -> Dict[str, ToolMetadata]:
        """
        Return security and runtime metadata for each exposed tool.
        """
        return tool_map(
            _memory_tool(
                name="save_semantic_memory",
                description="Stores an authenticated semantic memory.",
                examples=[
                    "ricorda",
                    "ricordati",
                    "memorizza",
                    "fatto",
                    "aggiorna",
                    "ora è",
                    "è cambiato",
                    "non è più",
                    "remember",
                    "memorize",
                    "fact",
                    "note that",
                    "update it",
                    "is now",
                    "changed",
                    "no longer",
                ],
                field="fact",
            ),
            _memory_tool(
                name="save_procedural_memory",
                description="Stores an authenticated procedural memory.",
                examples=[
                    "ricorda come si fa",
                    "procedura",
                    "passaggi",
                    "remember how to",
                    "procedure",
                    "steps",
                    "workflow",
                ],
                field="rule",
            ),
            _memory_tool(
                name="save_user_preference",
                description="Stores a durable preference of the user.",
                examples=[
                    "d'ora in poi",
                    "preferisco",
                    "preferenza",
                    "rispondimi in",
                    "from now on",
                    "prefer",
                    "preference",
                    "answer me in",
                    "always",
                ],
                field="preference",
            ),
        )


def get_skill() -> BaseSkill:
    """
    Return the initialized MemorySkill instance.
    """
    return MemorySkill()


__all__ = [
    "MemorySkill",
    "clear_memory_context",
    "current_memory_scope",
    "get_skill",
    "save_procedural_memory",
    "save_semantic_memory",
    "set_memory_context",
]
