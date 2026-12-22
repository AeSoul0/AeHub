"""
@file backend/app/agent_engine/checker.py
@description The Critic: an independent model judges the worker's answer
against the task and the trace, and returns a CheckerDecision.

Security invariant: a Critic that could not judge never yields ACCEPT.

Two kinds of "no" (ADR-118):
- a verdict, RETRY or FAIL, that the model gave;
- the Critic could not judge (the provider failed, no JSON, a decision it
  does not know): FAIL with `unavailable`, after one more try that reminds
  the model of the format. The runtime decides what an unverified answer
  may still do.

The reading is tolerant where the meaning is plain: PASS or APPROVED is
ACCEPT, an issue written as a string is a MEDIUM issue, an unknown severity is
MEDIUM, a list of instructions is joined.
"""

from __future__ import annotations

import json
import logging
from typing import Any, Dict, List, Optional, Tuple

from pydantic import BaseModel, ValidationError, field_validator

from app.agent_engine.adapters.base import ModelProvider
from app.contracts.models import CheckerDecision, CheckerDecisionEnum, CheckerIssue

logger = logging.getLogger(__name__)

PROVIDER_ERROR_MESSAGE = "The independent checker could not evaluate the worker result."

SYSTEM_PROMPT = (
    "You are the independent Critic of an assistant. Judge the answer only on the evidence given. "
    "Return one JSON object and nothing else."
)
FORMAT_REMINDER = (
    "Your previous reply could not be read. Reply again with only the JSON object of the schema: "
    "decision ACCEPT, RETRY or FAIL; issues as objects with code and severity; retry_instruction as a string."
)

# How a model writes the three decisions.
_DECISIONS = {
    **dict.fromkeys(("ACCEPT", "ACCEPTED", "APPROVE", "APPROVED", "PASS", "PASSED", "OK"), CheckerDecisionEnum.ACCEPT),
    **dict.fromkeys(("RETRY", "REVISE", "REJECT", "REJECTED"), CheckerDecisionEnum.RETRY),
    **dict.fromkeys(("FAIL", "FAILED"), CheckerDecisionEnum.FAIL),
}
SEVERITIES = ("HIGH", "MEDIUM", "LOW")


class _Verdict(BaseModel):
    """The Critic's JSON, read tolerantly."""

    decision: CheckerDecisionEnum
    issues: List[CheckerIssue] = []
    retry_instruction: Optional[str] = None

    @field_validator("decision", mode="before")
    @classmethod
    def _decision(cls, value: object) -> CheckerDecisionEnum:
        said = value.strip().upper() if isinstance(value, str) else ""
        if said not in _DECISIONS:
            raise ValueError("unknown decision")
        return _DECISIONS[said]

    @field_validator("issues", mode="before")
    @classmethod
    def _issues(cls, value: object) -> List[CheckerIssue]:
        items = [] if value is None else value if isinstance(value, list) else [value]
        issues = []
        for item in items:
            if isinstance(item, dict):
                code = item.get("code") or item.get("issue") or item.get("message") or item.get("description")
                severity = str(item.get("severity") or "").strip().upper()
            else:
                code, severity = item, ""
            if not isinstance(code, str) or not code.strip():
                raise ValueError("an issue has no code")
            issues.append(
                CheckerIssue(code=code.strip()[:200], severity=severity if severity in SEVERITIES else "MEDIUM")
            )
        return issues

    @field_validator("retry_instruction", mode="before")
    @classmethod
    def _instruction(cls, value: object) -> Optional[str]:
        if isinstance(value, list):
            return " ".join(str(part).strip() for part in value if str(part).strip()) or None
        return None if value is None else str(value)


class AgentChecker:
    """Independent evaluation boundary for worker-generated results."""

    def __init__(self, model_provider: ModelProvider) -> None:
        if model_provider is None:
            raise ValueError("model_provider is required")
        self.model = model_provider

    async def evaluate(self, task: Dict[str, Any], result: Any, trace: Optional[List[Any]] = None) -> CheckerDecision:
        """The Critic's verdict; FAIL with `unavailable` when, after two tries, it could not judge."""
        attachments = task.get("attachments") or []
        recovery = task.get("recovery")
        evidence = []
        if attachments or recovery:
            from app.agent_engine.context import ContextBudget, fit_attachments, recovery_evidence_block

            budget = ContextBudget.from_env()
            attachments = fit_attachments(attachments, budget.cap("L1") // 2)
            if recovery:
                evidence.append(recovery_evidence_block(recovery, budget.cap("L3")))
        prompt = self._build_prompt(
            task={key: value for key, value in task.items() if key not in {"attachments", "recovery"}},
            result=result,
            trace=trace or [],
        )
        context = {
            "prompt": prompt,
            **({"attachments": attachments} if attachments else {}),
            **({"context_blocks": evidence} if evidence else {}),
            "system_prompt": SYSTEM_PROMPT,
        }

        decision, usage = await self._ask(context)
        if decision.unavailable:
            # Once more, reminded of the format: a provider hiccup or prose around the JSON.
            decision, more = await self._ask({**context, "prompt": f"{prompt}\n\n{FORMAT_REMINDER}"})
            usage = _added(usage, more)
        # The checker calls are spend too: the runtime adds them to the run usage.
        decision.usage = usage
        return decision

    async def _ask(self, context: Dict[str, Any]) -> Tuple[CheckerDecision, Optional[Dict[str, Any]]]:
        """One call to the Critic's model: its decision and the call's usage."""
        from app.agent_engine.reply.streaming import streaming_answer

        try:
            # The Critic's verdict is never part of the draft (N1).
            with streaming_answer(None):
                response: object = await self.model.generate(context)
        except Exception as exc:  # noqa: BLE001 - fail closed: any provider error rejects the result
            logger.warning("Critic provider failed (%s): the result is not accepted.", type(exc).__name__)
            return self._failure("CHECKER_PROVIDER_ERROR", PROVIDER_ERROR_MESSAGE), None
        if not isinstance(response, dict):
            return self._failure("CHECKER_INVALID_RESPONSE", "The checker provider returned no response object."), None
        return self._decision_from_response(response), response.get("usage")

    def _decision_from_response(self, response: Dict[str, Any]) -> CheckerDecision:
        """A provider response as a decision."""
        output = response.get("output")
        if not isinstance(output, str) or not output.strip():
            return self._failure("CHECKER_EMPTY_OUTPUT", "The checker provider returned no evaluation payload.")
        payload = self._parse_json(output)
        if payload is None:
            return self._failure("CHECKER_INVALID_JSON", "The checker response was not valid JSON.")
        return self._decision_from_payload(payload)

    @staticmethod
    def _build_prompt(task: Dict[str, Any], result: Any, trace: List[Any]) -> str:
        """The evaluation prompt: the worker never writes its instructions."""
        from app.agent_engine.reply.spoken import CRITIC_RULE

        return f"""
You are the independent Critic. Decide whether the Worker's answer does what the task asked.

Task (JSON):
{_compact(task)}

Worker answer:
{result if isinstance(result, str) else _compact(result)}

Execution trace (JSON, tool calls and their results):
{_compact(trace)}

Check, in order:
1. Does the answer address the request, in the request's language?
2. Is every fact or result it states supported by the task, the trace or common knowledge? Never invent evidence.
3. Were the actions the task asked for done, as the trace shows, and is nothing claimed as done that was not?
4. Does it break a constraint of the task, or a security or privacy rule?

Decide:
- ACCEPT when 1-3 hold and 4 does not. Differences of style are not a reason to retry.
- RETRY when something recoverable is missing or wrong: say exactly what to fix in retry_instruction.
- FAIL only for security, policy or integrity problems that another attempt cannot fix.
- If a needed source is unavailable, an honest answer that says so, reports any partial work and asks the
  user for the missing material is enough: do not ask to repeat the same unsuccessful search.
- {CRITIC_RULE}

Return only this JSON object:
{{"decision": "ACCEPT" | "RETRY" | "FAIL", "issues": [{{"code": "MACHINE_READABLE_CODE", "severity": "HIGH" | "MEDIUM" | "LOW"}}], "retry_instruction": "what to fix, or null"}}
""".strip()

    @classmethod
    def _decision_from_payload(cls, payload: object) -> CheckerDecision:
        """A parsed payload as a decision; anything unreadable is FAIL, unavailable."""
        if not isinstance(payload, dict):
            return cls._failure("CHECKER_INVALID_PAYLOAD", "The checker payload must be a JSON object.")
        try:
            verdict = _Verdict.model_validate(payload)
        except ValidationError as exc:
            errors = exc.errors()
            field = str(errors[0]["loc"][0]) if errors and errors[0]["loc"] else ""
            code = {
                "decision": "CHECKER_UNKNOWN_DECISION" if "decision" in payload else "CHECKER_MISSING_DECISION",
                "issues": "CHECKER_INVALID_ISSUE",
                "retry_instruction": "CHECKER_INVALID_RETRY_INSTRUCTION",
            }.get(field, "CHECKER_INVALID_PAYLOAD")
            return cls._failure(code, "The checker response did not follow the schema.")
        return CheckerDecision(
            status=verdict.decision, issues=verdict.issues, retry_instruction=verdict.retry_instruction
        )

    @staticmethod
    def _parse_json(output: str) -> Optional[Dict[str, Any]]:
        """The first JSON object in the output, also inside a code fence or prose."""
        decoder = json.JSONDecoder()
        for index, character in enumerate(output):
            if character != "{":
                continue
            try:
                payload, _ = decoder.raw_decode(output[index:])
            except json.JSONDecodeError:
                continue
            if isinstance(payload, dict):
                return payload
        return None

    @staticmethod
    def _failure(code: str, instruction: str) -> CheckerDecision:
        """The Critic could not judge: FAIL, never ACCEPT."""
        return CheckerDecision(
            status=CheckerDecisionEnum.FAIL,
            issues=[CheckerIssue(code=code, severity="HIGH")],
            retry_instruction=instruction,
            unavailable=True,
        )


def _compact(value: Any) -> str:
    """JSON without spaces: fewer tokens than a Python repr, and the model reads it as data."""
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), default=str)


def _added(total: Optional[Dict[str, Any]], more: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """Two calls' usage as one: numbers added, the rest from the last call."""
    if not total or not more:
        return total or more
    merged = {**total, **more}
    for key, value in total.items():
        other = more.get(key)
        if isinstance(value, (int, float)) and isinstance(other, (int, float)) and not isinstance(value, bool):
            merged[key] = value + other
    return merged
