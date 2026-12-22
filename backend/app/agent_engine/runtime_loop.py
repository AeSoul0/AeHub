"""
@file backend/app/agent_engine/runtime_loop.py
@description Turn limits, the quick path for simple answers and draft state (ADR-081).
"""

from __future__ import annotations

import logging
from typing import Any, Dict

from app.agent_engine.classes import READ_ONLY_TOOLS, SIMPLE_ROLES
from app.agent_engine.resources import ResourceManager  # noqa: F401 - patched as runtime.ResourceManager by tests and evals
from app.agent_engine.routing import Role

# Keep the original imports available to callers of runtime_loop.
from app.agent_engine.runtime_execution import _Ended as _Ended
from app.agent_engine.runtime_execution import _RunLoop as _RunLoop
from app.agent_engine.runtime_limits import (
    _usd,  # noqa: F401 - re-exported, imported from here before Q1
    live_active_seconds,  # noqa: F401 - re-exported, imported from here before Q1
    live_usage,  # noqa: F401 - re-exported (api/runs.py)
)

logger = logging.getLogger(__name__)

# EXECUTION DEFAULTS

DEFAULT_MAX_ATTEMPTS = 3
DEFAULT_MAX_TURNS = 10
DEFAULT_MAX_TOOL_CALLS = 5
DEFAULT_MAX_TOTAL_TOOL_CALLS = 20
# How much of a Critic's instruction the timeline shows (F8).
VERDICT_CHARS = 500

# A run with a plan (N7) gets two more turns per step, up to this many in
# all: a long task is bounded by its cost and time limits, not by 10 turns.
PLAN_TOOLS = frozenset({"plan_steps", "plan_step"})
PLAN_TURNS_PER_STEP = 2
PLAN_MAX_TURNS = 30


def _turn_limit(worker_context: Dict[str, Any], max_turns: int) -> int:
    steps = len((worker_context.get("plan") or {}).get("steps") or [])
    if not steps:
        return max_turns
    return max(max_turns, min(PLAN_MAX_TURNS, max_turns + PLAN_TURNS_PER_STEP * steps))


# The classes of requests (simple roles, read-only tools) are in classes.py.


def _simple_answer(worker_context: Dict[str, Any]) -> bool:
    """
    Whether the Critic can be skipped: a simple request (triage or fast
    worker) answered with no tool call, or only read-only ones, on trusted
    context. Nothing was changed, so there is nothing to check but the text;
    on a slow model (a CPU) the Critic's call is a third of the wait.
    AEHUB_CRITIC_SIMPLE=check keeps the Critic for these too.
    """
    from app.core.runtime_config import config_value

    if (config_value("AEHUB_CRITIC_SIMPLE") or "skip").strip().lower() != "skip":
        return False
    return worker_context.get("worker_role") in SIMPLE_ROLES and _low_risk(worker_context)


def _low_risk(worker_context: Dict[str, Any]) -> bool:
    """Trusted context and only read-only tools: nothing was changed, nothing untrusted was read."""
    if worker_context.get("untrusted_context"):
        return False
    return all(tool in READ_ONLY_TOOLS for tool in worker_context.get("tools_used", []))


def _draft_state(worker: Any, worker_context: Dict[str, Any]) -> str:
    """
    The state of the text the worker is about to write (ADR-079): the
    Architect's is `processing`; an answer the Critic will skip cannot change,
    so it is `final` and is spoken while it is written; any other answer is
    `refining`, until the Critic accepts it.
    """
    from app.agent_engine.reply.streaming import FINAL, PROCESSING, REFINING

    provider_role = getattr(getattr(worker, "model_provider", None), "role", None)
    role = worker_context.get("worker_role") or getattr(provider_role, "value", provider_role)
    if role == Role.ARCHITECT.value:
        return PROCESSING
    return FINAL if _simple_answer({**worker_context, "worker_role": role}) else REFINING


async def _mark_draft(state: str) -> None:
    """Tell the open draft of the command (if any) its state."""
    from app.agent_engine.reply.streaming import current_draft

    draft = current_draft()
    if draft is not None:
        await draft.set_state(state)
