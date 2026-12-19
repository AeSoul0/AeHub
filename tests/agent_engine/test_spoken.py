"""
@file tests/agent_engine/test_spoken.py
@description Z2b: the full answer and the spoken one, from the same call.

- the model ends a long or technical answer with <spoken>...</spoken>: the
  run's result is the full answer, the conversation and the voice get the
  spoken one, and the run keeps it;
- a short plain answer is said as it is; a long one without the block is
  said by its first sentence and "the rest is in the run's history";
- the Critic is told to check that the spoken version agrees;
- the draft never shows the spoken block, not even the start of its tag;
- subagents never fill the command's spoken answer.
"""

from __future__ import annotations

import json
from typing import Any, List
from unittest.mock import AsyncMock

import pytest
from db_test_data import run_row

from app.agent_engine.application import AgentEngine
from app.agent_engine.checker import AgentChecker
from app.agent_engine.command import EngineResult
from app.agent_engine.reply import streaming
from app.agent_engine.reply.spoken import (
    CRITIC_RULE,
    SPOKEN_INSTRUCTION,
    collecting_spoken,
    current_slot,
    first_sentence,
    speakable,
    split_spoken,
    spoken_answer,
    visible_draft,
)
from app.agent_engine.reply.streaming import DraftStream
from app.agent_engine.runtime import AgentRuntime
from app.agents import orchestrator
from app.agents.command import respond, speech
from app.core.security import Principal, RoleEnum

OWNER = Principal(id="owner", role=RoleEnum.ADMIN, workspace_id="workspace-z2b")
SESSION_ID = "session-z2b"

CALCULATION = (
    "Integrate step by step:\n\n"
    "1. $\\int_0^2 x^2 dx = [x^3/3]_0^2$\n"
    "2. $= 8/3 - 0$\n\n"
    "The area is 8/3, about 2.67.\n"
    "<spoken>The area under the curve is eight thirds, about 2.67.</spoken>"
)


# THE RULES


def test_the_block_is_split_from_the_full_answer():
    full, spoken = split_spoken(CALCULATION)
    assert "<spoken>" not in full and full.endswith("about 2.67.")
    assert spoken == "The area under the curve is eight thirds, about 2.67."
    # No block, an empty block, a block the model did not close.
    assert split_spoken("Sono Aurora.") == ("Sono Aurora.", None)
    assert split_spoken("Fatto.\n<spoken>  </spoken>") == ("Fatto.", None)
    assert split_spoken("Fatto.\n<spoken>Ho finito") == ("Fatto.", "Ho finito")


def test_a_short_plain_answer_is_said_as_it_is():
    assert spoken_answer("Sono Aurora, l'agente di ÆHub.", "it") == (
        "Sono Aurora, l'agente di ÆHub.",
        "Sono Aurora, l'agente di ÆHub.",
        False,
    )


def test_the_model_spoken_version_wins():
    full, spoken, more = spoken_answer(CALCULATION, "it")
    assert spoken == "The area under the curve is eight thirds, about 2.67."
    assert more is True and "\\int" in full


@pytest.mark.parametrize(
    "answer",
    [
        "Here is the code:\n```python\nprint(1)\n```",
        "| a | b |\n|---|---|\n| 1 | 2 |",
        "Steps:\n- open the file\n- save it",
        "The formula is $E = mc^2$, the energy of a mass.",
        "Una frase. " * 60,
    ],
)
def test_without_the_block_a_technical_or_long_answer_says_where_the_rest_is(answer):
    assert not speakable(answer)
    _, spoken, more = spoken_answer(answer, "it")
    assert spoken.endswith("Il resto è nello storico della run.")
    assert more is True
    _, english, _ = spoken_answer(answer, "en")
    assert english.endswith("The rest is in the run's history.")


def test_the_first_sentence_has_no_markdown():
    assert first_sentence("## Result\n**42** is the answer. More text.") == "Result 42 is the answer."


def test_the_draft_never_shows_the_block():
    assert visible_draft("The area is 8/3.\n<spoken>Eight thirds.") == "The area is 8/3."
    assert visible_draft("The area is 8/3.\n<spo") == "The area is 8/3."
    assert visible_draft("The area is 8/3.\n<") == "The area is 8/3."
    # A "<" that is not the tag stays.
    assert visible_draft("a < b") == "a < b"
    assert visible_draft("x <b>") == "x <b>"


async def test_the_published_draft_stops_before_the_block(monkeypatch):
    events: List[tuple] = []

    async def publish(session_id: str, event_type: str, data: Any, workspace_id: str = "") -> None:
        events.append((event_type, data))

    monkeypatch.setattr("app.core.event_bus.event_bus.publish", publish)
    monkeypatch.setattr(streaming, "DRAFT_INTERVAL", 0.0)

    draft = DraftStream("s", "w")
    for piece in ("The area ", "is 8/3.\n<spo", "ken>Eight", " thirds.</spoken>"):
        await draft.delta(piece)
    await draft.flush()

    texts = [data["text"] for event_type, data in events if event_type == "answer.delta"]
    assert texts == ["The area ", "The area is 8/3."]


def test_the_worker_and_the_critic_are_told():
    prompt = AgentChecker._build_prompt(task={"description": "x"}, result=CALCULATION, trace=[])
    assert CRITIC_RULE in prompt and "<spoken>" in prompt
    assert "<spoken>" in SPOKEN_INSTRUCTION


# A RUN


async def test_a_run_keeps_the_full_answer_and_hands_over_the_spoken_one(
    agent_infrastructure, db_session_factory, fake_model, monkeypatch
):
    from app.core import interface

    monkeypatch.setattr(interface, "interface_language", lambda: "en")
    engine = AgentEngine(
        model_provider=fake_model.adapter([fake_model.text(CALCULATION)]),
        checker_provider=fake_model.checker([fake_model.accept()]),
        runtime=AgentRuntime(),
    )

    with collecting_spoken() as slot:
        result = await engine.run(session_id=SESSION_ID, task="Area under x^2 from 0 to 2?", principal=OWNER)

    answer = result.result
    assert "<spoken>" not in answer and "\\int" in answer
    assert slot.run_id == result.run_id
    assert slot.spoken == "The area under the curve is eight thirds, about 2.67."
    assert slot.more is True

    row = run_row(db_session_factory, result.run_id)
    assert "<spoken>" not in json.loads(row.result)
    state = json.loads(row.input_data)["current_state"]["worker_context"]
    assert state["spoken"] == slot.spoken


async def test_a_subagent_never_fills_the_command_spoken_answer(monkeypatch):
    """The slot is filled only by a run without a parent."""
    from types import SimpleNamespace

    from app.core import interface

    monkeypatch.setattr(interface, "interface_language", lambda: "it")

    def loop(parent: Any) -> Any:
        return SimpleNamespace(agent_run=SimpleNamespace(parent_run_id=parent), worker_context={})

    with collecting_spoken() as slot:
        child = loop("run-parent")
        assert AgentRuntime._keep_spoken(child, "run-child", "Figlio.") == "Figlio."
        assert slot.spoken is None and child.worker_context["spoken"] == "Figlio."
        AgentRuntime._keep_spoken(loop(None), "run-parent", "Padre.")
        assert (slot.run_id, slot.spoken, slot.more) == ("run-parent", "Padre.", False)
    assert current_slot() is None


# THE REPLY OF A COMMAND


@pytest.fixture
def quiet(monkeypatch):
    monkeypatch.setattr(respond, "_decision_reply", AsyncMock(return_value=None))
    monkeypatch.setattr(respond, "_instant_reply", AsyncMock(return_value=None))
    monkeypatch.setattr(speech, "speak", AsyncMock(return_value=("", "")))
    monkeypatch.setattr("app.core.event_bus.event_bus.publish", AsyncMock())


async def test_the_conversation_gets_the_spoken_answer_and_the_run(monkeypatch, quiet):
    class Engine:
        async def execute(self, state: Any) -> EngineResult:
            # What the runtime does when the run is accepted.
            slot = current_slot()
            slot.run_id, slot.spoken, slot.more = "run-7", "The area is eight thirds.", True
            return EngineResult("Integrate step by step: ...", "run-7")

    monkeypatch.setattr(respond, "get_agent_engine", AsyncMock(return_value=Engine()))
    reply = await orchestrator.generate_ai_response("area?", "", "", "s", principal=OWNER)
    assert reply["transcription"] == "The area is eight thirds."
    assert reply["run_id"] == "run-7" and reply["full_in_run"] is True
    speech.speak.assert_awaited_once_with("The area is eight thirds.")


async def test_without_the_runtime_spoken_answer_the_rule_decides(monkeypatch, quiet):
    from app.core import interface

    monkeypatch.setattr(interface, "interface_language", lambda: "it")

    class Engine:
        async def execute(self, state: Any) -> EngineResult:
            return EngineResult("Ecco il codice.\n```\nprint(1)\n```", "run-8")

    monkeypatch.setattr(respond, "get_agent_engine", AsyncMock(return_value=Engine()))
    reply = await orchestrator.generate_ai_response("codice?", "", "", "s", principal=OWNER)
    assert reply["transcription"] == "Ecco il codice. Il resto è nello storico della run."
    assert reply["full_in_run"] is True
