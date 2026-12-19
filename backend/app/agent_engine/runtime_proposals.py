"""
@file backend/app/agent_engine/runtime_proposals.py
@description The tool calls of one worker turn (part of AgentRuntime, Q1):
in order, each checked against the run's limits before and after, run
through the Tool Gateway and saved; a call that needs an approval parks the
run with the rest of the turn.
"""

from __future__ import annotations

from typing import List, Optional

from app.agent_engine.control import RunLimits, run_interruptible
from app.agent_engine.runtime_execution import _Ended, _Execution, _RunLoop
from app.agent_engine.runtime_host import RuntimeHost
from app.contracts.errors import ApprovalRequiredError, RunInterrupted
from app.contracts.models import ToolProposal
from app.core.security import SubagentCapabilitySet


class ProposalsMixin(RuntimeHost):
    """The tool calls of a worker turn, through the Tool Gateway."""

    async def _run_proposals(
        self,
        loop: _RunLoop,
        run: _Execution,
        proposals: List[ToolProposal],
        *,
        capability_set: Optional[SubagentCapabilitySet],
        limits: RunLimits,
        resuming: bool = False,
    ) -> Optional[_Ended]:
        """
        The tool calls of one worker turn, in order: limits checked before and
        after each, each run through the Tool Gateway, the run saved after
        each. A call that needs an approval parks the run with the rest of
        the turn. Returns _Ended when the run ends here.
        """
        run_id, session_id, workspace_id = run.run_id, run.session_id, run.workspace_id
        principal = run.principal
        # The pending batch finishes under its original approval before regular turns resume.
        cancellation_token = None if resuming else run.cancellation_token
        context = loop.worker_context
        for index, proposal in enumerate(proposals):
            if not isinstance(proposal, ToolProposal):
                raise TypeError("Worker returned an invalid ToolProposal instance.")

            if proposal.run_id != run_id:
                self._fail(loop)
                raise PermissionError("Tool proposal run_id does not match the active execution run.")

            # The parked call already passed the limit check. The gateway still
            # verifies its approval, and queued calls get the normal checks.
            replay = resuming and index == 0
            if not replay:
                limit_stop = self._check_before_tool(loop.agent_run, proposal, limits)
                if limit_stop is not None:
                    return _Ended(self._stop_run(loop, limit_stop))

            if not resuming:
                await self._emit_state(
                    session_id, run_id, "tool_running", workspace_id=workspace_id, tool=proposal.tool_name
                )
                context.setdefault("tools_used", []).append(proposal.tool_name)

            try:
                observation = await run_interruptible(
                    self._execute_proposal(
                        proposal=proposal,
                        principal=principal,
                        session_id=session_id,
                        workspace_id=workspace_id,
                        run_id=run_id,
                        untrusted_context=bool(context.get("untrusted_context")),
                        capabilities=capability_set,
                        input_channel=self._input_channel(context),
                        exposed_tools=context.get("exposed_tools"),
                        delegation=self._delegation_scope(
                            loop.agent_run, principal, limits, capability_set, plan=context.setdefault("plan", {})
                        ),
                    ),
                    cancellation_token,
                )
            except RunInterrupted as exc:
                return _Ended(self._stop_run(loop, exc))
            except ApprovalRequiredError as exc:
                if replay:
                    raise
                return _Ended(await self._park(loop, proposal, exc.approval_id, proposals[index + 1 :]))

            self._record_observation(context, observation)
            limit_stop = self._record_effects(loop.agent_run, observation, limits)
            if limit_stop is not None:
                return _Ended(self._stop_run(loop, limit_stop))

            # A resumed batch is checkpointed once after all its calls finish.
            if not resuming:
                self._save(loop)

        if resuming:
            self._save(loop)
        return None


__all__ = ["ProposalsMixin"]
