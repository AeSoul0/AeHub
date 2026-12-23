"""
@file backend/app/agent_engine/runtime_critic.py
@description The end of an attempt: the Critic's verdict on the answer, the output
guardrail and the spoken version (ADR-081).
"""

from __future__ import annotations

import logging
from typing import Optional

from app.agent_engine.app_access import APP_ACCESS_TOOLS
from app.agent_engine.control import RunLimits, run_interruptible
from app.agent_engine.events import EventDispatcher
from app.agent_engine.routing import Role
from app.agent_engine.runtime_execution import _Execution
from app.agent_engine.timings import timing_phase
from app.contracts.errors import MaxTurnsReachedError, RunInterrupted
from app.contracts.models import AgentRunStatus, CheckerDecision, CheckerDecisionEnum
from app.core.guardrails import OutputGuardrail

logger = logging.getLogger(__name__)

from app.agent_engine.runtime_host import RuntimeHost  # noqa: E402 - mixin split: the mixins compose after this module's setup
from app.agent_engine.runtime_loop import VERDICT_CHARS, _Ended, _low_risk, _mark_draft, _RunLoop, _simple_answer  # noqa: E402 - mixin split: the mixins compose after this module's setup


class CriticMixin(RuntimeHost):
    """Evaluate one attempt, then commit the answer, arrange a retry or record the failure."""

    def _end_incomplete_attempt(self, loop: _RunLoop, *, run_id: str) -> Optional[_Ended]:
        """
        An attempt that ended without an answer: the run waits on an approval,
        or it fails because the turns ran out.
        Returns _Ended when the run ends here.
        """
        if loop.worker_completed:
            return None
        state = loop.agent_run
        if state.status == AgentRunStatus.WAITING_APPROVAL:
            return _Ended({"status": "WAITING_APPROVAL", "run_id": run_id})

        # A recorded worker failure takes precedence over the turn limit.
        failed = state.status == AgentRunStatus.FAILED
        cause = state.errors[-1] if failed and state.errors else "maximum turns reached."
        self._fail(loop, None if failed else "Maximum turns reached.")
        raise MaxTurnsReachedError(f"Task {run_id} failed: {cause}")

    async def _critic_verdict(self, loop: _RunLoop, run: _Execution, limits: RunLimits) -> Optional[_Ended]:
        """Evaluate the answer or skip the check for a read-only diagnosis or simple response."""
        trace = self.context_manager.fit_trace(
            [
                {
                    "tool_call_id": observation.tool_call_id,
                    "tool_name": observation.tool_name,
                    "succeeded": observation.succeeded,
                    "content": observation.content,
                }
                for observation in loop.worker_context.get("observations", [])
            ]
        )

        spend_stop = self._check_spend(loop.agent_run, run.principal.id, limits)
        if spend_stop is not None:
            return _Ended(self._stop_run(loop, spend_stop))

        # A read-only diagnosis can explain a broken Critic without depending on it.
        # The source run keeps its own verdict and the diagnosis has no tools.
        analysis_only = (loop.task.get("recovery") or {}).get("mode") == "analyze"
        skipped = analysis_only or _simple_answer(loop.worker_context)
        if not skipped:
            # The Critic is checking the answer: it may still send it back.
            await _mark_draft("refining")

        try:
            # The Critic's model requests count as its own phase (Z1).
            with timing_phase("critic"):
                checker_decision = (
                    CheckerDecision(status=CheckerDecisionEnum.ACCEPT, issues=[], retry_instruction=None)
                    if skipped
                    else await run_interruptible(
                        run.checker.evaluate(task=loop.task, result=loop.worker_result, trace=trace),
                        run.cancellation_token,
                    )
                )
        except RunInterrupted as exc:
            return _Ended(self._stop_run(loop, exc))
        except Exception as exc:
            self._fail(loop, f"Checker failed: {exc}")
            raise MaxTurnsReachedError(
                f"Task {run.run_id} failed because the checker could not produce a trusted decision."
            ) from exc

        return await self._apply_verdict(
            loop, run, checker_decision, limits, skipped=skipped, analysis_only=analysis_only
        )

    async def _apply_verdict(
        self,
        loop: _RunLoop,
        run: _Execution,
        checker_decision: CheckerDecision,
        limits: RunLimits,
        *,
        skipped: bool,
        analysis_only: bool,
    ) -> Optional[_Ended]:
        """Record usage before applying the verdict, even when the Critic was skipped."""
        run_id, session_id, workspace_id = run.run_id, run.session_id, run.workspace_id
        max_attempts = run.max_attempts

        usage_stop = self._record_usage(
            loop.agent_run,
            getattr(checker_decision, "usage", None),
            role=Role.CRITIC.value,
            principal_id=run.principal.id,
            limits=limits,
        )
        if usage_stop is not None:
            return _Ended(self._stop_run(loop, usage_stop))

        unverified = _unverified_note(loop, checker_decision, max_attempts)
        if checker_decision.status == CheckerDecisionEnum.ACCEPT or unverified:
            guarded_result = OutputGuardrail.validate(str(loop.worker_result))

            # Asked for subagents and none started: the answer says why.
            guarded_result = _with_delegation_notice(loop, guarded_result)

            # Z2b: the full answer is the run's result, the spoken one goes
            # to the conversation and the voice.
            guarded_result = self._keep_spoken(loop, run_id, guarded_result, note=unverified)
            await _mark_draft("final")

            loop.agent_run.status = AgentRunStatus.COMPLETED
            loop.agent_run.result = guarded_result
            loop.agent_run.error = None
            if unverified:
                # Delivered without the Critic's yes (ADR-118): said in the answer, kept out of the memory.
                loop.agent_run.metadata["unverified"] = (
                    checker_decision.issues[0].code if checker_decision.issues else "RETRY"
                )

            if (
                not unverified
                and not loop.task.get("recovery")
                and not loop.worker_context.get("previous_run_summary")
                and APP_ACCESS_TOOLS.isdisjoint(loop.worker_context.get("tools_used") or [])
            ):
                await self._index_episode(
                    workspace_id=workspace_id,
                    principal_id=run.principal.id,
                    session_id=session_id,
                    run_id=run_id,
                    goal=str(loop.task.get("description", loop.task)),
                    result=guarded_result,
                    trusted=not loop.worker_context.get("untrusted_context"),
                    context_fill=float(loop.agent_run.usage.get("peak_context_fill", 0.0)),
                )

            # The Critic's verdicts in the timeline (F8): which attempt
            # out of how many.
            EventDispatcher().dispatch(
                "checker.skipped" if skipped else "checker.accepted",
                run_id=run_id,
                session_id=session_id,
                workspace_id=workspace_id,
                attempt=loop.current_attempt,
                details={
                    "max_attempts": max_attempts,
                    **({"reason": "diagnosis_only"} if analysis_only else {}),
                    **({"unverified": unverified.strip(" _\n")[:VERDICT_CHARS]} if unverified else {}),
                },
            )

            EventDispatcher().dispatch(
                "run.completed",
                run_id=run_id,
                session_id=session_id,
                workspace_id=workspace_id,
                tokens=int(loop.agent_run.usage.get("total_tokens", 0)),
                cost=float(loop.agent_run.usage.get("cost", 0.0)),
            )

            self._save(loop)

            return _Ended(guarded_result)

        return await self._reject_answer(loop, run, checker_decision)

    async def _reject_answer(
        self, loop: _RunLoop, run: _Execution, checker_decision: CheckerDecision
    ) -> Optional[_Ended]:
        max_attempts = run.max_attempts

        def dispatch(event: str, attempt: int, **details: str) -> None:
            EventDispatcher().dispatch(
                event,
                run_id=run.run_id,
                session_id=run.session_id,
                workspace_id=run.workspace_id,
                attempt=attempt,
                details={"max_attempts": max_attempts, **details},
            )

        # Not accepted: the draft of this attempt leaves the Nucleo (N1).
        from app.agent_engine.reply.streaming import current_draft

        draft = current_draft()
        if draft is not None:
            await draft.reset()

        retry = checker_decision.status == CheckerDecisionEnum.RETRY
        if not retry or loop.current_attempt >= max_attempts:
            loop.agent_run.status = AgentRunStatus.FAILED
            loop.agent_run.metadata["checker_failed"] = True
            loop.agent_run.error = (
                "The Critic could not judge the answer, and this run read untrusted content or changed something: "
                "it is not delivered unverified."
                if checker_decision.unavailable
                else checker_decision.retry_instruction
                or (
                    "The checker rejected the final attempt."
                    if retry
                    else "Checker rejected the result as unrecoverable."
                )
            )

            loop.agent_run.errors.append(loop.agent_run.error)

            dispatch("checker.failed", loop.current_attempt, reason=loop.agent_run.error[:VERDICT_CHARS])
            self._save(loop)

            if retry:
                raise MaxTurnsReachedError(
                    f"Task {run.run_id} failed after {max_attempts} attempts. {loop.agent_run.error[:VERDICT_CHARS]}"
                )
            return _Ended(None)

        loop.last_feedback = checker_decision.retry_instruction or (
            "The previous result did not satisfy the checker criteria."
        )

        dispatch("checker.rejected", loop.current_attempt, retry_instruction=loop.last_feedback[:VERDICT_CHARS])
        dispatch("retry.requested", loop.current_attempt + 1)
        loop.current_attempt += 1
        loop.turn = 0

        loop.worker_context = self._retry_context(
            loop.worker_context,
            task=loop.task,
            last_feedback=loop.last_feedback,
            principal=run.principal,
            session_id=run.session_id,
            workspace_id=run.workspace_id,
            run_id=run.run_id,
        )

        self._save(loop)

        return None

    @staticmethod
    def _keep_spoken(loop: _RunLoop, run_id: str, accepted: str, note: Optional[str] = None) -> str:
        """
        Split the accepted answer (Z2b): the full one is returned for the
        run's result; the spoken one is kept with the run and, for the
        command's own run (not a subagent), handed to the orchestrator.
        """
        from app.agent_engine.reply.spoken import current_slot, spoken_answer, spoken_by_rule
        from app.core.interface import interface_language

        full, spoken, more = spoken_answer(accepted, interface_language())
        # Both versions carry the same notice. Only the answer itself can
        # make the run history longer than the spoken version.
        notice = note or ""
        full += notice
        spoken += notice
        loop.worker_context["spoken"] = spoken

        slot = current_slot()
        if slot is not None and loop.agent_run.parent_run_id is None:
            slot.run_id = run_id
            slot.spoken = spoken
            slot.more = more
            slot.full = full
            slot.notice = notice
            slot.by_rule = spoken_by_rule(accepted)

        return full


def _with_delegation_notice(loop: _RunLoop, answer: str) -> str:
    """The accepted answer, and why no subagent ran when the owner asked for one."""
    if not loop.worker_context.get("subagents_requested"):
        return answer

    from app.agent_engine.control import RunLimits
    from app.agent_engine.delegation_request import with_delegation_notice
    from app.core.interface import interface_language

    return with_delegation_notice(
        answer,
        loop.worker_context,
        loop.agent_run.usage,
        max_subagents=RunLimits.from_env().max_subagents,
        language=interface_language(),
    )


UNVERIFIED = {
    "it": {
        "unavailable": "Nota: il Critic non ha potuto verificare questa risposta.",
        "retry": "Nota: il Critic non è convinto di questa risposta: {reason}",
    },
    "en": {
        "unavailable": "Note: the Critic could not check this answer.",
        "retry": "Note: the Critic is not convinced by this answer: {reason}",
    },
}


def _unverified_note(loop: _RunLoop, decision: CheckerDecision, max_attempts: int) -> Optional[str]:
    """
    The note of an answer delivered without the Critic's yes (ADR-118), or
    None. Only a low-risk run (trusted context, read-only tools) gets one:
    when the Critic could not judge, or still asked for a retry on the last
    attempt. A FAIL verdict, and any run that read untrusted content or
    changed something, stay closed.
    """
    if decision.status == CheckerDecisionEnum.ACCEPT or not _low_risk(loop.worker_context):
        return None
    from app.core.interface import interface_language

    words = UNVERIFIED.get(interface_language(), UNVERIFIED["en"])
    if decision.unavailable:
        return f"\n\n_{words['unavailable']}_"
    if decision.status == CheckerDecisionEnum.RETRY and loop.current_attempt >= max_attempts:
        reason = (decision.retry_instruction or "").strip() or ", ".join(issue.code for issue in decision.issues)
        # The Critic's feedback becomes user-visible after the answer was filtered.
        reason = OutputGuardrail.validate(reason)[:VERDICT_CHARS]
        return f"\n\n_{words['retry'].format(reason=reason)}_"
    return None
