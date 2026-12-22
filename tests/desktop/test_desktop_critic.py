"""
@file tests/desktop/test_desktop_critic.py
@description PR 8 of the architecture plan: a Critic that fails less, and
never for the wrong reason (ADR-118), on the system the app runs on.

Where that goes wrong:

- a verdict written the way small or local models write it (PASS,
  "approved", issues as plain strings, no severity, an unknown severity, the
  instruction as a list, JSON inside a code fence or prose, accents and a
  Windows path in the answer) read as a broken Critic and the run failed;
- a Critic that could not judge (provider down, no JSON, a decision it does
  not know) treated like a rejection: one more try with a reminder of the
  format, and both calls counted in the run's cost; never ACCEPT;
- an answer the Critic could not check, or still wanted retried on the last
  attempt: delivered with a note in the owner's language only when the run
  read nothing untrusted and changed nothing (read-only tools); kept out of
  the memory; a FAIL verdict, an attachment, a web page or a tool that
  changes something keep the run closed;
- the prompt: the task and the trace as compact JSON (no Python repr), and
  no "when uncertain, reject".

Needs no PostgreSQL and no model: the providers are fakes.
"""

from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace
from typing import Any, Dict, List
from unittest.mock import AsyncMock, patch

import pytest

from app.agent_engine.checker import FORMAT_REMINDER, AgentChecker
from app.agent_engine.runtime import AgentRuntime
from app.agent_engine.runtime_critic import _unverified_note
from app.contracts.errors import MaxTurnsReachedError
from app.contracts.models import AgentRunStatus, CheckerDecision, CheckerDecisionEnum, CheckerIssue
from app.core.security import Principal, RoleEnum

ACCEPT, RETRY, FAIL = CheckerDecisionEnum.ACCEPT, CheckerDecisionEnum.RETRY, CheckerDecisionEnum.FAIL


class Critic:
    """A Critic model that replies in turn with these outputs (or raises an exception)."""

    def __init__(self, *replies: Any) -> None:
        self.replies = list(replies)
        self.contexts: List[Dict[str, Any]] = []

    async def generate(self, context: Dict[str, Any]) -> Dict[str, Any]:
        self.contexts.append(context)
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return {"output": reply, "usage": {"model": "critic", "total_tokens": 100, "input_tokens": 80, "cost": 0.01}}


def _judge(*replies: Any, task: Dict[str, Any] | None = None, result: Any = "answer", trace=None):
    critic = Critic(*replies)
    decision = asyncio.run(AgentChecker(critic).evaluate(task=task or {"description": "x"}, result=result, trace=trace))
    return decision, critic


# ==============================================================================
# 1. READING THE VERDICT
# ==============================================================================


@pytest.mark.parametrize(
    "output, status",
    [
        ('{"decision": "ACCEPT", "issues": []}', ACCEPT),
        ('{"decision": "pass"}', ACCEPT),
        ('{"decision": "Approved", "issues": []}', ACCEPT),
        ('{"decision": " OK "}', ACCEPT),
        ('{"decision": "revise", "retry_instruction": "add the source"}', RETRY),
        ('{"decision": "REJECT"}', RETRY),
        ('{"decision": "FAILED", "issues": [{"code": "PROMPT_INJECTION", "severity": "HIGH"}]}', FAIL),
        ('Here is my verdict:\n```json\n{"decision": "ACCEPT", "issues": []}\n```\nThanks.', ACCEPT),
        ('\ufeff{"decision": "ACCEPT", "retry_instruction": "nessun problema, è corretto"}', ACCEPT),
    ],
)
def test_verdicts_as_models_write_them(output, status):
    decision, critic = _judge(output)
    assert decision.status is status and not decision.unavailable
    assert len(critic.contexts) == 1, "A readable verdict was asked twice."


def test_issues_and_instructions_read_tolerantly():
    decision, _ = _judge(
        json.dumps(
            {
                "decision": "RETRY",
                "issues": [
                    "MISSING_SOURCE",
                    {"code": "WRONG_DATE"},
                    {"code": "TONE", "severity": "critical"},
                    {"issue": "TOO_LONG", "severity": "low"},
                ],
                "retry_instruction": ["Cita la fonte.", "  ", "Correggi la data."],
            }
        )
    )
    assert decision.status is RETRY
    assert [(issue.code, issue.severity) for issue in decision.issues] == [
        ("MISSING_SOURCE", "MEDIUM"),
        ("WRONG_DATE", "MEDIUM"),
        ("TONE", "MEDIUM"),
        ("TOO_LONG", "LOW"),
    ]
    assert decision.retry_instruction == "Cita la fonte. Correggi la data."


@pytest.mark.parametrize(
    "output, code",
    [
        ('{"decision": "MAYBE"}', "CHECKER_UNKNOWN_DECISION"),
        ('{"decision": 1}', "CHECKER_UNKNOWN_DECISION"),
        ('{"issues": []}', "CHECKER_MISSING_DECISION"),
        ('{"decision": "ACCEPT", "issues": [{"severity": "LOW"}]}', "CHECKER_INVALID_ISSUE"),
        ('{"decision": "ACCEPT", "issues": [42]}', "CHECKER_INVALID_ISSUE"),
        ("I think it is fine.", "CHECKER_INVALID_JSON"),
        ("   ", "CHECKER_EMPTY_OUTPUT"),
        ("[1, 2]", "CHECKER_INVALID_JSON"),
    ],
)
def test_an_unreadable_verdict_is_asked_again_and_never_accepted(output, code):
    decision, critic = _judge(output, output)
    assert decision.status is FAIL and decision.unavailable
    assert decision.issues[0].code == code
    assert len(critic.contexts) == 2
    assert FORMAT_REMINDER not in critic.contexts[0]["prompt"] and FORMAT_REMINDER in critic.contexts[1]["prompt"]
    # Both calls are spend.
    assert decision.usage["total_tokens"] == 200 and decision.usage["cost"] == pytest.approx(0.02)


def test_the_second_try_can_read_and_a_provider_error_is_tried_again():
    decision, critic = _judge("not json", '{"decision": "ACCEPT"}')
    assert decision.status is ACCEPT and not decision.unavailable and len(critic.contexts) == 2

    decision, critic = _judge(TimeoutError("provider down"), '{"decision": "RETRY", "retry_instruction": "x"}')
    assert decision.status is RETRY and decision.usage["total_tokens"] == 100

    decision, _ = _judge(ConnectionError("down"), ConnectionError("still down"))
    assert decision.status is FAIL and decision.unavailable
    assert decision.issues[0].code == "CHECKER_PROVIDER_ERROR" and decision.usage is None


def test_the_prompt_is_compact_json_and_does_not_push_to_reject():
    task = {"description": "Riassumi C:\\Users\\Renée\\Documenti\\nota.txt", "constraints": ["in italiano"]}
    trace = [{"tool_name": "read_file", "succeeded": True, "content": "Caffè alle 8"}]
    _, critic = _judge('{"decision": "ACCEPT"}', task=task, result="Il caffè è alle 8.", trace=trace)
    prompt = critic.contexts[0]["prompt"]
    assert json.dumps(task, ensure_ascii=False, separators=(",", ":")) in prompt
    assert json.dumps(trace, ensure_ascii=False, separators=(",", ":")) in prompt
    assert "{'" not in prompt and "Renée" in prompt and "Il caffè è alle 8." in prompt
    assert "When uncertain" not in prompt and "uncertain" not in critic.contexts[0]["system_prompt"]
    assert "A shorter or simpler wording of the same answer is fine." in prompt


# ==============================================================================
# 2. WHAT AN UNVERIFIED ANSWER MAY DO
# ==============================================================================


def _loop(attempt: int = 3, **context: Any) -> SimpleNamespace:
    return SimpleNamespace(worker_context={"tools_used": [], **context}, current_attempt=attempt)


UNAVAILABLE = CheckerDecision(
    status=FAIL, issues=[CheckerIssue(code="CHECKER_INVALID_JSON", severity="HIGH")], unavailable=True
)


@pytest.mark.parametrize(
    "language, words", [("it", "Nota: il Critic non ha potuto"), ("en", "Note: the Critic could not")]
)
def test_the_note_is_in_the_owners_language(language, words):
    with patch("app.core.interface.interface_language", return_value=language):
        note = _unverified_note(_loop(), UNAVAILABLE, 3)
        assert note is not None and words in note
        retry = CheckerDecision(status=RETRY, retry_instruction="Cita la fonte.")
        assert "Cita la fonte." in (_unverified_note(_loop(), retry, 3) or "")


@pytest.mark.parametrize(
    "loop, decision",
    [
        (_loop(untrusted_context=True), UNAVAILABLE),
        (_loop(tools_used=["write_file"]), UNAVAILABLE),
        (_loop(tools_used=["search_documents", "send_email"]), CheckerDecision(status=RETRY, retry_instruction="x")),
        (_loop(), CheckerDecision(status=FAIL, issues=[CheckerIssue(code="PROMPT_INJECTION", severity="HIGH")])),
        (_loop(attempt=1), CheckerDecision(status=RETRY, retry_instruction="x")),
        (_loop(), CheckerDecision(status=ACCEPT)),
    ],
    ids=["untrusted", "changed-a-file", "sent-an-email", "fail-verdict", "not-the-last-attempt", "accepted"],
)
def test_no_note_where_the_run_must_stay_closed(loop, decision):
    assert _unverified_note(loop, decision, 3) is None


def test_retry_note_filters_the_reason_before_displaying_it():
    retry = CheckerDecision(status=RETRY, retry_instruction="Please verify the reference.")
    with patch("app.agent_engine.runtime_critic.OutputGuardrail.validate", return_value="Filtered.") as check:
        note = _unverified_note(_loop(), retry, 3)
    check.assert_called_once_with(retry.retry_instruction)
    assert note and "Filtered." in note and retry.retry_instruction not in note


def test_read_only_tools_still_get_the_note():
    assert _unverified_note(_loop(tools_used=["search_documents"]), UNAVAILABLE, 3)


# ==============================================================================
# 3. THROUGH THE RUNTIME
# ==============================================================================


class Worker:
    def __init__(self, *outputs: str) -> None:
        self.outputs = list(outputs)

    async def generate(self, context: Dict[str, Any]) -> Dict[str, Any]:
        return {"output": self.outputs.pop(0), "tool_proposals": []}


class Checker:
    def __init__(self, *decisions: CheckerDecision) -> None:
        self.decisions = list(decisions)

    async def evaluate(self, task, result, trace):
        return self.decisions.pop(0)


@pytest.fixture
def engine():
    saved: List[Any] = []
    with (
        patch("app.agent_engine.runtime_limits.SpendLedger") as ledger,
        patch("app.core.event_bus.event_bus.publish", new=AsyncMock()),
        patch("app.agent_engine.state.manager.AgentStateManager.load_agent_run", return_value=None),
        patch(
            "app.agent_engine.state.manager.AgentStateManager.save_agent_run",
            side_effect=lambda run, *args, **kwargs: saved.append((run.status, dict(run.metadata), run.error)),
        ),
        patch("app.agent_engine.events.EventDispatcher.dispatch", return_value=None),
        patch.object(AgentRuntime, "_index_episode", new=AsyncMock()) as indexed,
        patch("app.core.interface.interface_language", return_value="it"),
    ):
        ledger.spent.return_value = 0.0
        ledger.add.return_value = 0.0
        yield SimpleNamespace(saved=saved, indexed=indexed)


def _run(task: Dict[str, Any], worker: Worker, checker: Checker, attempts: int = 2) -> Any:
    principal = Principal(id="owner", role=RoleEnum.USER, workspace_id="w")
    return asyncio.run(
        AgentRuntime().execute_task(
            task=task,
            orchestrator=None,
            worker=worker,
            checker=checker,
            max_attempts=attempts,
            run_id="run-critic",
            session_id="s",
            workspace_id="w",
            principal=principal,
        )
    )


def test_a_safe_answer_the_critic_could_not_check_arrives_with_the_note(engine):
    answer = _run(
        {"description": "Perché il cielo è blu?"}, Worker("Per la diffusione di Rayleigh."), Checker(UNAVAILABLE)
    )
    assert str(answer).startswith("Per la diffusione di Rayleigh.")
    assert "Nota: il Critic non ha potuto verificare questa risposta." in str(answer)
    status, metadata, error = engine.saved[-1]
    assert status == AgentRunStatus.COMPLETED and metadata["unverified"] == "CHECKER_INVALID_JSON" and error is None
    engine.indexed.assert_not_awaited()


def test_the_last_retry_on_a_safe_answer_arrives_with_the_critics_reason(engine):
    retry = CheckerDecision(status=RETRY, retry_instruction="Manca la fonte.")
    answer = _run(
        {"description": "Chi ha scritto I Promessi Sposi?"},
        Worker("Manzoni.", "Alessandro Manzoni."),
        Checker(retry, retry),
    )
    assert "Alessandro Manzoni." in str(answer) and "Manca la fonte." in str(answer)
    assert engine.saved[-1][0] == AgentRunStatus.COMPLETED


@pytest.mark.parametrize(
    "output, rewrite, expected, more",
    [
        ("Manzoni.", None, "Manzoni.", False),
        ("Alessandro Manzoni. <spoken>Manzoni.</spoken>", None, "Manzoni.", True),
        ("Autore.\n- Alessandro Manzoni", "Manzoni.", "Manzoni.", True),
        ("Autore.\n- Alessandro Manzoni", None, "Autore.", True),
    ],
)
@pytest.mark.parametrize("retry", [False, True])
def test_unverified_notice_survives_voice_delivery(engine, output, rewrite, expected, more, retry):
    from app.agent_engine.reply.spoken import collecting_spoken, replying
    from app.agents.command.respond import _finish

    decision = CheckerDecision(status=RETRY, retry_instruction="Manca la fonte.") if retry else UNAVAILABLE
    reason = "Manca la fonte." if retry else "non ha potuto verificare questa risposta."
    with collecting_spoken() as slot:
        answer = _run({"description": "Autore?"}, Worker(output), Checker(decision), attempts=1)

    with (
        patch("app.agent_engine.reply.voice_version.voice_version", return_value=rewrite) as shorten,
        patch("app.agents.command.respond._voice", new=AsyncMock(return_value=("", ""))) as voice,
    ):
        with replying(False):
            written = asyncio.run(_finish(answer, slot.run_id, None, slot))
        assert written["transcription"] == answer and reason in answer
        voice.assert_not_awaited()
        with replying(True):
            reply = asyncio.run(_finish(answer, slot.run_id, None, slot))
        if "- Alessandro" in output:
            shorten.assert_awaited_once_with(output, "it")
        else:
            shorten.assert_not_awaited()
        line = reply["transcription"]
        assert line.startswith(expected) and line.endswith(reason)
        assert line.count("Nota: il Critic") == 1
        assert reply["full_in_run"] is more
        voice.assert_awaited_once_with(line)


def test_an_accepted_answer_has_no_note_and_is_remembered(engine):
    answer = _run({"description": "Ciao"}, Worker("Ciao!"), Checker(CheckerDecision(status=ACCEPT)))
    assert answer == "Ciao!" and "unverified" not in engine.saved[-1][1]
    engine.indexed.assert_awaited_once()


def test_an_attachment_keeps_the_run_closed(engine):
    task = {"description": "Riassumi", "attachments": [{"name": "a.txt", "kind": "document", "text": "x"}]}
    answer = _run(task, Worker("Riassunto."), Checker(UNAVAILABLE))
    assert answer != "Riassunto." and "Riassunto." not in str(answer or "")
    status, metadata, error = engine.saved[-1]
    assert status == AgentRunStatus.FAILED and "could not judge" in error

    with pytest.raises(MaxTurnsReachedError):
        retry = CheckerDecision(status=RETRY, retry_instruction="x")
        _run(task, Worker("a", "b"), Checker(retry, retry))


def test_a_fail_verdict_keeps_a_safe_run_closed(engine):
    verdict = CheckerDecision(
        status=FAIL, issues=[CheckerIssue(code="PRIVACY", severity="HIGH")], retry_instruction="Dati personali."
    )
    answer = _run({"description": "x"}, Worker("Il numero di Marco è..."), Checker(verdict))
    assert "Marco" not in str(answer or "")
    assert engine.saved[-1][0] == AgentRunStatus.FAILED and engine.saved[-1][2] == "Dati personali."
