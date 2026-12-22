"""
@file backend/app/agent_engine/context.py
@description ÆHub Context Manager: layered context under a token budget (M6).

Spec 4.2 splits the model context into six levels:

    L0 System          immutable constraints and safety policy (system
                       prompt and tool schemas)
    L1 Task            the goal of the current run and checker feedback
    L2 Project         stable guidelines: the user's trusted preferences
                       and rules from long-term memory
    L3 Working Set     the State Snapshot (Goal / Completed / Failed /
                       Pending) of the tool calls compacted out of L4
    L4 Recent          the most recent tool calls and their results
    L5 Historical      long-term memories recalled by hybrid retrieval

The whole request stays inside one budget (AEHUB_CONTEXT_BUDGET, default
~88k tokens, and never more than 85% of the smallest context window of the
models that answer runs: `context_window`, ADR-087). Each level has a share of it; the Recent level takes whatever
the others leave unused. Every AEHUB_SNAPSHOT_EVERY tool calls (10-20,
default 15) the older calls leave L4 and are summarized in the State
Snapshot, which is built deterministically from the observations: no model
call, no cost, and the same result on resume.

Each tool result in L4 loses its noise first (colour codes, redrawn
progress bars, repeated lines; a long one keeps its start, its problems and
its end: `output_compactor`, ADR-087), then is cut to its share.

The durable run state keeps every observation; only the model input is
compacted.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Tuple

from app.agent_engine.model_input import observation_to_input
from app.agent_engine.planning.plan_view import render as render_plan
from app.agent_engine.render import UNTRUSTED_MEMORY_NOTICE, render_block
from app.contracts.attachments import Attachment
from app.contracts.models import Observation
from app.contracts.recovery import RECOVERY_INSTRUCTIONS, RecoveryContext
from app.core.output_compactor import compact_output
from app.core.runtime_config import config_value

LEVELS = ("L0", "L1", "L2", "L3", "L4", "L5")

DEFAULT_CONTEXT_BUDGET = 88_000
MIN_CONTEXT_BUDGET = 2_000
DEFAULT_SNAPSHOT_EVERY = 15
SNAPSHOT_EVERY_RANGE = (10, 20)

# Share of the total budget per level. L4 also receives what the others
# leave unused.
LEVEL_SHARES: Dict[str, float] = {"L0": 0.05, "L1": 0.10, "L2": 0.05, "L3": 0.10, "L4": 0.55, "L5": 0.15}

# Conservative estimate: about 3 characters per token overestimates prose
# and stays close for code and JSON, so the real request is never larger
# than the estimate suggests.
CHARS_PER_TOKEN = 3

MIN_OBSERVATION_TOKENS = 200
SNAPSHOT_GOAL_CHARS = 400
SNAPSHOT_ARGUMENT_CHARS = 80
SNAPSHOT_RESULT_CHARS = 120


TRUNCATION_MARKER = "\n[... {omitted} characters omitted by the Context Manager ...]\n"


def estimate_tokens(text: str) -> int:
    """
    Conservative token estimate of a string.
    """
    if not text:
        return 0

    return (len(text) + CHARS_PER_TOKEN - 1) // CHARS_PER_TOKEN


def truncate_to_tokens(text: str, max_tokens: int) -> str:
    """
    Fit text into max_tokens, keeping its head and its tail.
    """
    text = str(text)

    if estimate_tokens(text) <= max_tokens:
        return text

    if max_tokens <= 0:
        return ""

    budget_chars = max_tokens * CHARS_PER_TOKEN
    marker_chars = len(TRUNCATION_MARKER) + 12
    keep = max(0, budget_chars - marker_chars)
    head = (keep * 7) // 10
    tail = keep - head
    omitted = len(text) - head - tail

    return text[:head] + TRUNCATION_MARKER.format(omitted=omitted) + (text[len(text) - tail :] if tail else "")


def fit_attachments(attachments: list[Attachment], max_tokens: int) -> list[Attachment]:
    allowance = max_tokens // max(1, len(attachments))
    return [
        {**file, "text": truncate_to_tokens(file["text"], max(1, allowance - 50))} if "text" in file else file
        for file in attachments
    ]


def recovery_evidence_block(recovery: RecoveryContext, max_tokens: int) -> dict[str, Any]:
    block = {"level": "L3", "title": "Evidence from the previous run", "content": "", "trusted": False}
    overhead = estimate_tokens(render_block(block))
    block["content"] = truncate_to_tokens(recovery["evidence"], max(0, max_tokens - overhead))
    return block


def _env_int(name: str, default: int) -> int:
    # Control Plane value first (F4), then the environment.
    try:
        return int(config_value(name) or default)
    except ValueError:
        return default


@dataclass(frozen=True)
class ContextBudget:
    """
    Token budget of one model request.
    """

    total: int = DEFAULT_CONTEXT_BUDGET
    snapshot_every: int = DEFAULT_SNAPSHOT_EVERY

    def __post_init__(self) -> None:
        if self.total < MIN_CONTEXT_BUDGET:
            raise ValueError(f"Context budget must be at least {MIN_CONTEXT_BUDGET} tokens.")

        if self.snapshot_every <= 0:
            raise ValueError("snapshot_every must be greater than zero.")

    @classmethod
    def from_env(cls) -> "ContextBudget":
        """
        AEHUB_CONTEXT_BUDGET (tokens), lowered to what the smallest model of
        the chains can read (ADR-087), and AEHUB_SNAPSHOT_EVERY (tool calls,
        clamped to the 10-20 range of the spec).
        """
        from app.llm_config.context_window import window_budget

        low, high = SNAPSHOT_EVERY_RANGE
        total = _env_int("AEHUB_CONTEXT_BUDGET", DEFAULT_CONTEXT_BUDGET)
        # Never more than the smallest model of the chains can read (ADR-087).
        fits = window_budget()
        if fits is not None:
            total = min(total, fits)

        return cls(
            total=max(MIN_CONTEXT_BUDGET, total),
            snapshot_every=min(high, max(low, _env_int("AEHUB_SNAPSHOT_EVERY", DEFAULT_SNAPSHOT_EVERY))),
        )

    def cap(self, level: str) -> int:
        return int(self.total * LEVEL_SHARES[level])

    def for_model(self, label: Any) -> "ContextBudget":
        """
        This budget, lowered to what a model chosen for the command can read
        (roadmap point 6): a conversation handed over to a model with a
        smaller window than the chains' fits it. Unchanged for no model or
        one that reads at least as much.
        """
        from app.llm_config.context_window import WINDOW_SHARE, context_window

        provider, separator, model = str(label or "").partition(":")
        if not separator or not model:
            return self
        fits = int(context_window(model, provider) * WINDOW_SHARE)
        if fits >= self.total:
            return self
        return ContextBudget(total=max(MIN_CONTEXT_BUDGET, fits), snapshot_every=self.snapshot_every)


@dataclass
class ContextReport:
    """
    How one model request was assembled.
    """

    budget: int
    tokens: Dict[str, int] = field(default_factory=lambda: {level: 0 for level in LEVELS})
    observations_total: int = 0
    observations_in_window: int = 0
    observations_compacted: int = 0
    recalled: int = 0
    preferences: int = 0

    @property
    def total_tokens(self) -> int:
        return sum(self.tokens.values())

    @property
    def snapshot(self) -> bool:
        return self.observations_compacted > 0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "budget": self.budget,
            "tokens": dict(self.tokens),
            "total_tokens": self.total_tokens,
            "observations_total": self.observations_total,
            "observations_in_window": self.observations_in_window,
            "observations_compacted": self.observations_compacted,
            "snapshot": self.snapshot,
            "recalled": self.recalled,
            "preferences": self.preferences,
        }


# RENDERING (shared with the model adapters)


def _as_observation(observation: Any) -> Observation:
    if isinstance(observation, Observation):
        return observation

    return Observation(**observation)


def observation_tokens(observation: Observation) -> int:
    """
    Tokens of one observation as the adapters render it (function call plus
    its output, untrusted fence included).
    """
    items = observation_to_input(observation)

    return estimate_tokens(json.dumps(items, ensure_ascii=False, default=str))


def _short(value: Any, limit: int) -> str:
    text = " ".join(str(value).split())

    return text if len(text) <= limit else text[: limit - 1] + "…"


def build_state_snapshot(
    goal: str, compacted: Sequence[Tuple[int, Observation]], total_calls: int, feedback: Optional[str], max_tokens: int
) -> str:
    """
    Deterministic State Snapshot of the compacted tool calls.

    Output of untrusted tools is never quoted here: the snapshot is trusted
    context, so external text must not be laundered into it.
    """
    completed: List[str] = []
    failed: List[str] = []

    for number, observation in compacted:
        arguments = _short(
            json.dumps(observation.arguments or {}, ensure_ascii=False, default=str), SNAPSHOT_ARGUMENT_CHARS
        )
        name = observation.tool_name or "tool"
        content = str(observation.content)

        if observation.trusted:
            outcome = _short(content, SNAPSHOT_RESULT_CHARS)
        else:
            outcome = f"(untrusted output, {len(content)} characters, withheld from the summary)"

        line = f"- #{number} {name} {arguments} → {outcome}"

        if observation.succeeded:
            completed.append(line)
        else:
            failed.append(line)

    pending = []

    if feedback:
        pending.append("- Address the checker feedback: " + _short(feedback, SNAPSHOT_RESULT_CHARS * 2))

    if failed:
        pending.append("- Decide whether the failed calls above must be retried.")

    pending.append("- Continue toward the goal; the most recent tool results follow.")

    def render(completed_lines: List[str], completed_omitted: int, failed_lines: List[str], failed_omitted: int) -> str:
        lines = [
            (f"STATE SNAPSHOT: {len(compacted)} earlier tool calls summarized ({total_calls} so far in this attempt)."),
            f"Goal: {_short(goal, SNAPSHOT_GOAL_CHARS)}",
            "Completed:",
        ]

        if completed_omitted:
            lines.append(f"- ({completed_omitted} earlier calls omitted)")

        lines.extend(completed_lines or ([] if completed_omitted else ["- (none)"]))

        if failed_lines or failed_omitted:
            lines.append("Failed:")

            if failed_omitted:
                lines.append(f"- ({failed_omitted} earlier failures omitted)")

            lines.extend(failed_lines)

        lines.append("Pending:")
        lines.extend(pending)

        return "\n".join(lines)

    # Keep the newest calls that fit, failures first: they are what the
    # model most needs to act on.
    remaining = max_tokens - estimate_tokens(render([], len(completed), [], len(failed)))
    kept: Dict[str, List[str]] = {"failed": [], "completed": []}

    for key, lines in (("failed", failed), ("completed", completed)):
        for line in reversed(lines):
            cost = estimate_tokens(line) + 1

            if cost > remaining:
                break

            kept[key].append(line)
            remaining -= cost

        kept[key].reverse()

    text = render(
        kept["completed"], len(completed) - len(kept["completed"]), kept["failed"], len(failed) - len(kept["failed"])
    )

    return truncate_to_tokens(text, max_tokens)


def _pack_lines(items: Sequence[str], max_tokens: int, item_cap: int) -> List[str]:
    """
    Take items in order while they fit; each one is truncated to item_cap.
    """
    packed: List[str] = []
    used = 0

    for item in items:
        line = "- " + truncate_to_tokens(item, item_cap)
        cost = estimate_tokens(line) + 1

        if used + cost > max_tokens:
            break

        packed.append(line)
        used += cost

    return packed


class _ContextBuilder:
    """One request owns its blocks and token counts. The durable input stays intact."""

    def __init__(self, source: Dict[str, Any], budget: ContextBudget) -> None:
        self.source = source
        self.context = dict(source)
        self.task = source.get("task") or {}
        fields = self.task if isinstance(self.task, dict) else {}
        # The snapshot uses the original goal even when the prompt has to trim it.
        self.goal = str(fields.get("description", self.task))
        self.recovery: Optional[RecoveryContext] = fields.get("recovery")
        self.budget = budget.for_model(fields.get("model"))
        self.report = ContextReport(budget=self.budget.total)
        self.blocks: List[Dict[str, Any]] = []

    def build(self, system_prompt: str) -> Tuple[Dict[str, Any], ContextReport]:
        tools = json.dumps(self.source.get("tools") or [], ensure_ascii=False, default=str)
        self.report.tokens["L0"] = estimate_tokens(system_prompt) + estimate_tokens(tools)

        # Append blocks in prompt order. Reserve L3 before filling the recent window.
        self._task()
        self._preferences()
        self._memories()
        compacted = self._recent_observations()
        self._snapshot(compacted)
        self.context["context_blocks"] = self.blocks
        return self.context, self.report

    def _add(self, block: Dict[str, Any]) -> int:
        cost = estimate_tokens(render_block(block))
        self.blocks.append(block)
        self.report.tokens[block["level"]] += cost
        return cost

    def _task(self) -> None:
        task = self.task
        cap = self.budget.cap("L1")
        attachments = task.get("attachments") if isinstance(task, dict) else None
        attachment_tokens = 0
        if attachments:
            fitted = fit_attachments(attachments, cap // 2)
            attachment_tokens = sum(estimate_tokens(file.get("text", "")) + 50 for file in fitted)
            cap = max(cap // 2, cap - attachment_tokens)
            task = {**task, "attachments": fitted}

        goal = truncate_to_tokens(self.goal, cap * 2 // 3)
        goal_tokens = estimate_tokens(goal)
        feedback = self.source.get("feedback")
        if feedback:
            feedback = truncate_to_tokens(str(feedback), cap - goal_tokens)
        self.context["task"] = {**task, "description": goal} if isinstance(task, dict) else goal
        self.context["feedback"] = feedback
        self.report.tokens["L1"] = attachment_tokens + goal_tokens + estimate_tokens(str(feedback or ""))

        if self.recovery:
            self._add(
                {
                    "level": "L1",
                    "title": "Recovery goal",
                    "content": RECOVERY_INSTRUCTIONS[self.recovery["mode"]],
                    "trusted": True,
                }
            )

        # The model writes the plan, so it inherits the trust of its inputs.
        plan = self.source.get("plan") or {}
        if plan.get("steps"):
            self._add(
                {
                    "level": "L1",
                    "title": "Your plan for this task (go on from the first step not done)",
                    "content": truncate_to_tokens(render_plan(plan), max(200, cap // 2)),
                    "trusted": not self.source.get("untrusted_context"),
                }
            )

    def _preferences(self) -> None:
        cap = self.budget.cap("L2")
        preferences = [
            str(item.get("content", "")) for item in self.source.get("preferences") or [] if item.get("trusted", False)
        ]
        lines = _pack_lines(preferences, cap - 30, max(50, cap // 4))
        if lines:
            self._add(
                {
                    "level": "L2",
                    "title": "User preferences and project rules",
                    "content": "\n".join(lines),
                    "trusted": True,
                }
            )
            self.report.preferences = len(lines)

    def _memories(self) -> None:
        recalled = self.source.get("recalled")
        if not recalled:
            return

        remaining = self.budget.cap("L5")
        item_cap = max(50, remaining // 3)
        # Trusted memories have first claim on the shared budget.
        for trusted, title in (
            (True, "Recalled memories (earlier sessions)"),
            (False, "Recalled memories from untrusted runs"),
        ):
            if remaining <= 80:
                break
            group = [
                f"[{item.get('kind', 'memory')}] {item.get('content', '')}"
                for item in recalled
                if bool(item.get("trusted", False)) is trusted
            ]
            lines = _pack_lines(group, remaining - 80, item_cap)
            if lines:
                remaining -= self._add({"level": "L5", "title": title, "content": "\n".join(lines), "trusted": trusted})
                self.report.recalled += len(lines)

    def _recent_observations(self) -> List[Tuple[int, Observation]]:
        """Keep a contiguous suffix in L4 and return the numbered prefix for L3."""
        observations = [_as_observation(item) for item in self.source.get("observations") or []]
        every = self.budget.snapshot_every
        boundary = max(0, len(observations) - 1) // every * every
        cap = self.budget.total - self.report.total_tokens - self.budget.cap("L3")
        per_item = max(MIN_OBSERVATION_TOKENS, self.budget.cap("L4") // 4)
        kept: List[Observation] = []
        used = 0
        for index in range(len(observations) - 1, boundary - 1, -1):
            observation = observations[index]
            text = compact_output(str(observation.content), per_item * CHARS_PER_TOKEN)
            bounded = observation.model_copy(update={"content": truncate_to_tokens(text, per_item)})
            cost = observation_tokens(bounded)
            # Even an over-budget request needs the result of its latest call.
            if kept and used + cost > cap:
                break
            kept.append(bounded)
            used += cost

        kept.reverse()
        self.context["observations"] = kept
        self.report.tokens["L4"] = used
        self.report.observations_total = len(observations)
        self.report.observations_in_window = len(kept)
        self.report.observations_compacted = len(observations) - len(kept)
        return list(enumerate(observations[: self.report.observations_compacted], start=1))

    def _snapshot(self, compacted: List[Tuple[int, Observation]]) -> None:
        cap = self.budget.cap("L3")
        previous_run = self.source.get("previous_run_summary")
        if previous_run:
            self._add(
                {"level": "L3", "title": "ÆHub run status from the backend", "content": previous_run, "trusted": True}
            )
        if self.recovery:
            self._add(recovery_evidence_block(self.recovery, cap // 2 if compacted else cap))
        if compacted:
            feedback = self.source.get("feedback")
            snapshot = build_state_snapshot(
                goal=self.goal,
                compacted=compacted,
                total_calls=self.report.observations_total,
                feedback=str(feedback) if feedback else None,
                max_tokens=cap - self.report.tokens["L3"] - 30,
            )
            self._add({"level": "L3", "title": "Working set", "content": snapshot, "trusted": True})


# CONTEXT MANAGER


class ContextManager:
    """
    Builds each model request from the durable worker context.
    """

    def __init__(self, budget: Optional[ContextBudget] = None) -> None:
        self.budget = budget or ContextBudget.from_env()

    def build(self, worker_context: Dict[str, Any], system_prompt: str = "") -> Tuple[Dict[str, Any], ContextReport]:
        """
        Return the model context (a shallow copy of worker_context with a
        bounded task, context blocks and the recent observation window) and
        a report of the tokens spent per level.
        """
        return _ContextBuilder(worker_context, self.budget).build(system_prompt)

    def fit_trace(self, trace: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """
        Bound the tool trace handed to the Critic: newest results first,
        within the Recent level budget.
        """
        cap = self.budget.cap("L4")
        per_item = max(MIN_OBSERVATION_TOKENS, cap // 8)
        kept: List[Dict[str, Any]] = []
        used = 0

        for item in reversed(trace):
            content = truncate_to_tokens(str(item.get("content", "")), per_item)
            cost = estimate_tokens(content) + 10

            if kept and used + cost > cap:
                break

            kept.append({**item, "content": content})
            used += cost

        kept.reverse()
        omitted = len(trace) - len(kept)

        if omitted:
            kept.insert(0, {"tool_call_id": "context-manager", "content": f"{omitted} earlier tool results omitted."})

        return kept


__all__ = [
    "DEFAULT_CONTEXT_BUDGET",
    "LEVELS",
    "LEVEL_SHARES",
    "ContextBudget",
    "ContextManager",
    "ContextReport",
    "UNTRUSTED_MEMORY_NOTICE",
    "build_state_snapshot",
    "estimate_tokens",
    "observation_tokens",
    "render_block",
    "truncate_to_tokens",
]
