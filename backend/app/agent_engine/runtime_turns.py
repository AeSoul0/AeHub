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
from app.core.security import SubagentCapabilitySet

logger = logging.getLogger(__name__)


class TurnsMixin(RuntimeHost):
    """The worker's turns of one attempt of a run."""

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
        """
        One attempt: stop on cancellation or timeout, then the worker's turns,
        each through the spend check, the Context Manager, the model and the
        Tool Gateway, until the worker answers without tool calls or a limit
        ends the attempt.
        Returns _Ended when the run ends here.
        """
        run_id, session_id, workspace_id = run.run_id, run.session_id, run.workspace_id
        principal, worker, cancellation_token = run.principal, run.worker, run.cancellation_token
        if cancellation_token is not None and getattr(cancellation_token, "is_cancelled", False):
            return _Ended(
                self._stop_run(loop, RunCancelledError(getattr(cancellation_token, "reason", None) or "Run cancelled."))
            )

        if timeout is not None:
            elapsed = _active_seconds(loop.agent_run)

            if elapsed >= timeout:
                self._fail(loop)
                raise TaskTimeoutError("Task execution exceeded configured timeout.")

        loop.worker_completed = False
        loop.worker_result = None

        while loop.turn < _turn_limit(loop.worker_context, run.max_turns):
            loop.turn += 1

            loop.worker_context.update(run.identity(), tools=model_tools)

            # Messages the user wrote meanwhile (roadmap point 5).
            await read_steers(run_id, loop.worker_context)

            spend_stop = self._check_spend(loop.agent_run, principal.id, limits)

            if spend_stop is not None:
                return _Ended(self._stop_run(loop, spend_stop))

            await self._emit_state(session_id, run_id, "planning", workspace_id=workspace_id)

            model_context, context_report = self.context_manager.build(
                loop.worker_context,
                system_prompt=str(
                    worker.full_system_prompt()
                    if hasattr(worker, "full_system_prompt")
                    else getattr(worker, "system_prompt", "") or ""
                ),
            )

            loop.agent_run.usage["context_peak_tokens"] = max(
                int(loop.agent_run.usage.get("context_peak_tokens", 0)), context_report.total_tokens
            )

            await _mark_draft(_draft_state(worker, loop.worker_context))

            try:
                if timeout is not None:
                    elapsed = _active_seconds(loop.agent_run)

                    # Time already spent on tools counts too: past the
                    # limit no further model call starts.
                    if elapsed >= timeout:
                        raise asyncio.TimeoutError()

                    remaining = max(0.1, timeout - elapsed)

                    step_result = await asyncio.wait_for(
                        run_interruptible(worker.generate(model_context), cancellation_token), timeout=remaining
                    )
                else:
                    step_result = await run_interruptible(worker.generate(model_context), cancellation_token)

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

            loop.worker_context["resuming"] = False
            # The role that answered (for the quick path of simple requests).
            if step_result.get("role"):
                loop.worker_context["worker_role"] = str(step_result["role"])
            # The model that answered, "provider:model" (roadmap point 6): the
            # conversation shows where it changed.
            if step_result.get("provider"):
                loop.worker_context["worker_model"] = str(step_result["provider"])

            usage_stop = self._record_usage(
                loop.agent_run,
                step_result.get("usage"),
                role=str(step_result.get("role") or "worker"),
                principal_id=principal.id,
                limits=limits,
            )

            if usage_stop is not None:
                return _Ended(self._stop_run(loop, usage_stop))

            proposals = step_result.get("tool_proposals", [])

            if not proposals and has_unread(run_id) and loop.turn < _turn_limit(loop.worker_context, run.max_turns):
                # A message came while the answer was written: the answer
                # is written again with it.
                draft = current_draft()
                if draft is not None:
                    await draft.reset()
                continue

            if not proposals:
                loop.worker_result = step_result.get("output")
                loop.worker_completed = True

                self._save(loop)

                break

            # The plan's own calls (N7) count for no limit: only the work does.
            work = [proposal for proposal in proposals if proposal.tool_name not in PLAN_TOOLS]

            if len(work) > run.max_tool_calls:
                self._fail(loop, "Exceeded max tool calls per worker turn.")
                break

            tool_calls_used = int(loop.agent_run.usage.get("tool_calls", 0))

            if tool_calls_used + len(work) > run.max_total_tool_calls:
                self._fail(loop, "Exceeded max tool calls per run.")
                break

            loop.agent_run.usage["tool_calls"] = tool_calls_used + len(work)

            ended: Optional[_Ended] = await self._run_proposals(
                loop, run, proposals, capability_set=capability_set, limits=limits
            )
            if ended is not None:
                return ended

        return None


__all__ = ["TurnsMixin"]
