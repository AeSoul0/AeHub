"""
@file backend/app/agent_engine/runtime_turns.py
@description One attempt of a run (part of AgentRuntime, Q1): the worker's
turns, each through the spend check, the Context Manager, the model and
the limits on tool calls, with the calls of a turn handed to
`_run_proposals` (runtime_proposals.py). Each turn first takes the
messages the user wrote meanwhile (steering, roadmap point 5).
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any, Dict, List, Optional

from app.agent_engine.control import RunLimits, run_interruptible
from app.agent_engine.reply.steering import has_unread, read_steers
from app.agent_engine.reply.streaming import current_draft
from app.agent_engine.runtime_execution import _Ended, _Execution, _RunLoop
from app.agent_engine.runtime_host import RuntimeHost
from app.agent_engine.runtime_limits import _active_seconds
from app.agent_engine.runtime_loop import PLAN_TOOLS, _draft_state, _mark_draft, _turn_limit
from app.contracts.errors import RunCancelledError, RunInterrupted, TaskTimeoutError
from app.contracts.models import ToolProposal
from app.core.security import SubagentCapabilitySet

logger = logging.getLogger(__name__)


async def _worker_step(loop: _RunLoop, run: _Execution, context: Dict[str, Any], timeout: Optional[float]) -> Any:
    # Tools also consume the deadline. Check it before creating the worker coroutine.
    remaining = None
    if timeout is not None:
        elapsed = _active_seconds(loop.agent_run)
        if elapsed >= timeout:
            raise asyncio.TimeoutError()
        remaining = max(0.1, timeout - elapsed)

    step = run_interruptible(run.worker.generate(context), run.cancellation_token)
    return await step if remaining is None else await asyncio.wait_for(step, timeout=remaining)


def _record_worker(loop: _RunLoop, result: Dict[str, Any]) -> None:
    """Keep the answering role for routing and the model for conversation history."""
    context = loop.worker_context
    context["resuming"] = False
    if result.get("role"):
        context["worker_role"] = str(result["role"])
    if result.get("provider"):
        context["worker_model"] = str(result["provider"])


class TurnsMixin(RuntimeHost):
    """The worker's turns of one attempt of a run."""

    def _model_context(self, loop: _RunLoop, worker: Any) -> Dict[str, Any]:
        prompt = (
            worker.full_system_prompt()
            if hasattr(worker, "full_system_prompt")
            else getattr(worker, "system_prompt", "") or ""
        )
        context: Dict[str, Any]
        context, report = self.context_manager.build(loop.worker_context, system_prompt=str(prompt))
        usage = loop.agent_run.usage
        usage["context_peak_tokens"] = max(int(usage.get("context_peak_tokens", 0)), report.total_tokens)
        return context

    def _count_tool_calls(self, loop: _RunLoop, run: _Execution, proposals: List[ToolProposal]) -> bool:
        # Plan bookkeeping is free. Charge work only when both limits permit the turn.
        count = sum(proposal.tool_name not in PLAN_TOOLS for proposal in proposals)
        if count > run.max_tool_calls:
            self._fail(loop, "Exceeded max tool calls per worker turn.")
            return False
        usage = loop.agent_run.usage
        total = int(usage.get("tool_calls", 0)) + count
        if total > run.max_total_tool_calls:
            self._fail(loop, "Exceeded max tool calls per run.")
            return False
        usage["tool_calls"] = total
        return True

    async def _run_attempt(
        self,
        loop: _RunLoop,
        run: _Execution,
        *,
        capability_set: Optional[SubagentCapabilitySet],
        limits: RunLimits,
        model_tools: List[Dict[str, Any]],
        timeout: Optional[float],
    ) -> Optional[_Ended]:
        """Run worker turns until an answer, a limit, or a terminal run outcome."""
        token = run.cancellation_token
        if token is not None and getattr(token, "is_cancelled", False):
            reason = getattr(token, "reason", None) or "Run cancelled."
            return _Ended(self._stop_run(loop, RunCancelledError(reason)))
        if timeout is not None and _active_seconds(loop.agent_run) >= timeout:
            self._fail(loop)
            raise TaskTimeoutError("Task execution exceeded configured timeout.")

        loop.worker_completed = False
        loop.worker_result = None
        run_id = run.run_id
        while loop.turn < _turn_limit(loop.worker_context, run.max_turns):
            loop.turn += 1
            loop.worker_context.update(run.identity(), tools=model_tools)
            await read_steers(run_id, loop.worker_context)
            spend_stop = self._check_spend(loop.agent_run, run.principal.id, limits)
            if spend_stop is not None:
                return _Ended(self._stop_run(loop, spend_stop))

            await self._emit_state(run.session_id, run_id, "planning", workspace_id=run.workspace_id)
            context = self._model_context(loop, run.worker)
            await _mark_draft(_draft_state(run.worker, loop.worker_context))
            try:
                step_result = await _worker_step(loop, run, context, timeout)
            except RunInterrupted as exc:
                return _Ended(self._stop_run(loop, exc))
            except asyncio.TimeoutError as exc:
                self._fail(loop, "TaskTimeoutError")
                raise TaskTimeoutError("Worker execution exceeded configured timeout.") from exc
            except Exception as exc:  # noqa: BLE001 - the run fails with the worker's error recorded
                logger.warning("Worker failed in run %s: %s", run_id, exc)
                self._fail(loop, f"Worker failed: {exc}")
                break

            if not isinstance(step_result, dict):
                self._fail(loop, "Worker returned an invalid execution payload.")
                break

            _record_worker(loop, step_result)
            usage_stop = self._record_usage(
                loop.agent_run,
                step_result.get("usage"),
                role=str(step_result.get("role") or "worker"),
                principal_id=run.principal.id,
                limits=limits,
            )
            if usage_stop is not None:
                return _Ended(self._stop_run(loop, usage_stop))

            proposals = step_result.get("tool_proposals", [])
            if not proposals:
                # Rewrite an answer if a note arrived during generation and another turn is available.
                if has_unread(run_id) and loop.turn < _turn_limit(loop.worker_context, run.max_turns):
                    draft = current_draft()
                    if draft is not None:
                        await draft.reset()
                    continue
                loop.worker_result = step_result.get("output")
                loop.worker_completed = True
                self._save(loop)
                break

            if not self._count_tool_calls(loop, run, proposals):
                break
            ended: Optional[_Ended] = await self._run_proposals(
                loop, run, proposals, capability_set=capability_set, limits=limits
            )
            if ended is not None:
                return ended

        return None


__all__ = ["TurnsMixin"]
