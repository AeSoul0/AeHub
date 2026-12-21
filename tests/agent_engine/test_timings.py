"""
@file tests/agent_engine/test_timings.py
@description Z1 (ADR-048): how long each command takes, phase by phase.

- the class of a command comes from what it did: no tool, tools, a plan, or
  an instant command;
- the first thing shown and the first word are timed;
- the model adapter, the Critic's phase and the Tool Gateway add their time;
- the orchestrator times every command, also one that ends after its
  request; an approval decided in a word stays out of the medians;
- the medians and the 95th percentiles are read against each class's promise.
"""

from __future__ import annotations

import asyncio
from typing import Any, AsyncIterator
from unittest.mock import AsyncMock

import pytest
from pydantic_ai.models.function import AgentInfo, FunctionModel

from app.agent_engine import classes, timings
from app.agent_engine.adapters.pydantic_ai_adapter import PydanticAIAdapter
from app.agent_engine.command import EngineResult
from app.agent_engine.reply.streaming import DraftStream, streaming_answer
from app.agent_engine.timings import CommandTiming, timing_command, timing_phase
from app.agents import orchestrator
from app.agents.command import respond, speech
from app.core.security import Principal, RoleEnum

OWNER = Principal(id="owner", role=RoleEnum.ADMIN, workspace_id="workspace-z1")


@pytest.fixture(autouse=True)
def fresh():
    timings.reset()
    yield
    timings.reset()


# THE CLOCK OF ONE COMMAND


def test_the_class_comes_from_what_the_command_did():
    simple = CommandTiming()
    assert simple.request_class == "simple"

    tools = CommandTiming()
    tools.event("tool.proposed", "plan_steps")  # the plan's tools are not "tools"
    assert tools.request_class == "simple"
    tools.event("tool.proposed", "web_search")
    assert tools.request_class == "tools"

    agentic = CommandTiming()
    agentic.event("tool.proposed", "web_search")
    agentic.event("plan.updated")
    agentic.event("tool.proposed", "read_file")
    assert agentic.request_class == "agentic"


def test_the_first_sign_and_the_first_word_are_kept_once():
    timing = CommandTiming(started=0.0)
    timing.event("model.called")  # not something the user sees
    assert timing.first_visible is None
    timing.event("tool.proposed", "web_search")
    seen = timing.first_visible
    assert seen is not None
    timing.word()
    assert timing.first_visible == seen and timing.first_word is not None
    first_word = timing.first_word
    timing.word()
    assert timing.first_word == first_word


def test_a_finished_command_is_kept_once_and_an_answer_alone_is_its_first_sign():
    timing = CommandTiming()
    timing.add("model", 1.2)
    timing.add("model", 0.3)
    record = timing.finish("ok")
    assert record is not None
    assert record["request_class"] == "simple" and record["outcome"] == "ok"
    assert record["phases"]["model"] == 1.5
    assert record["first_visible"] == record["total"]
    assert timing.finish("ok") is None
    assert len(timings.recent()) == 1

    hidden = CommandTiming(counted=False)
    assert hidden.finish("ok") is None
    assert len(timings.recent()) == 1


def test_the_medians_are_read_against_each_promise():
    def done(request_class: str, total: float, visible: float, outcome: str = "ok") -> None:
        timings._remember(
            {
                "at": "",
                "request_class": request_class,
                "guess": "",
                "outcome": outcome,
                "total": total,
                "first_visible": visible,
                "first_word": None,
                "phases": {"model": total / 2, "critic": 0.0, "tools": 0.0},
            }
        )

    for total in (0.05, 0.1, 0.2):
        done("instant", total, total)
    for total in (2.0, 3.0, 8.0):
        done("simple", total, 1.0)
    done("simple", 30.0, 30.0, outcome="failed")

    view = timings.stats()
    assert view["commands"] == 7
    instant = view["classes"]["instant"]
    assert instant["count"] == 3 and instant["total_median"] == 0.1 and instant["within"] is True
    simple = view["classes"]["simple"]
    # 8 s is over the 5 s a simple answer promises; the failed one is counted apart.
    assert simple["count"] == 3 and simple["failed"] == 1
    assert simple["total_median"] == 3.0 and simple["total_p95"] == 8.0
    assert simple["within"] is False
    assert simple["phases_median"]["model"] == 1.5
    # No data is not a broken promise.
    assert view["classes"]["agentic"]["within"] is None


# WHERE THE TIME IS ADDED


def adapter_with(model: FunctionModel) -> PydanticAIAdapter:
    adapter = PydanticAIAdapter(model_name="fake", provider="openai", api_key="test-only")
    adapter._model = model
    adapter._model_client = adapter._client
    return adapter


async def test_the_model_adapter_times_each_request_and_the_critic_apart(draft_events):
    async def slow_words(messages: Any, info: AgentInfo) -> AsyncIterator[str]:
        await asyncio.sleep(0.1)
        yield "Fatto."

    async def slow_answer(messages: Any, info: AgentInfo) -> Any:
        from pydantic_ai.messages import ModelResponse, TextPart

        await asyncio.sleep(0.1)
        return ModelResponse(parts=[TextPart('{"status": "ACCEPT"}')])

    adapter = adapter_with(FunctionModel(slow_answer, stream_function=slow_words))

    with timing_command() as timing:
        with streaming_answer(DraftStream("s", "workspace-z1")):
            await adapter.generate({"prompt": "x"})
        with timing_phase("critic"):
            await adapter.generate({"prompt": "check"})

    # Half the pause: the clock of Windows moves in steps of about 15 ms.
    assert timing.phases["model"] >= 0.05
    assert timing.phases["critic"] >= 0.05
    # The draft put the first words on screen.
    assert timing.first_word is not None and timing.first_visible is not None


def test_the_runtime_feeds_the_clock():
    """The Critic runs inside its phase and timeline events advance the clock."""
    import inspect

    from app.agent_engine import events, runtime_critic

    # The Critic's verdict lives in its own part of the runtime (ADR-081).
    source = inspect.getsource(runtime_critic)
    assert 'with timing_phase("critic"):' in source
    assert source.index('with timing_phase("critic"):') < source.index("checker.evaluate(")
    assert "note_event(event_type, event.tool)" in inspect.getsource(events)


# THROUGH THE ORCHESTRATOR


def _quiet(monkeypatch, decided=None, instant=None) -> None:
    monkeypatch.setattr(respond, "_decision_reply", AsyncMock(return_value=decided))
    monkeypatch.setattr(respond, "_instant_reply", AsyncMock(return_value=instant))
    monkeypatch.setattr(speech, "speak", AsyncMock(return_value=("", "")))


async def test_every_command_is_timed_with_its_class(monkeypatch, draft_events):
    class Agentic:
        async def execute(self, state: Any) -> EngineResult:
            timings.note_event("tool.proposed", "plan_steps")
            timings.note_event("plan.updated")
            timings.model_time(0.4)
            timings.tool_time(0.2)
            return EngineResult("Report pronto.")

    _quiet(monkeypatch)
    monkeypatch.setattr(respond, "get_agent_engine", AsyncMock(return_value=Agentic()))
    await orchestrator.generate_ai_response("scrivi il report", "", "", "s", principal=OWNER, delivery="live")

    [record] = timings.recent()
    assert record["request_class"] == "agentic" and record["outcome"] == "ok"
    assert record["phases"] == {"model": 0.4, "critic": 0.0, "tools": 0.2}
    assert record["first_visible"] is not None and record["first_visible"] <= record["total"]


def _instant_reply(monkeypatch):
    instant = {
        "transcription": "Fatto.",
        "audio_base64": "",
        "audio_mime": "",
        "instant": {"tool": "x", "ms": 3, "success": True},
    }
    _quiet(monkeypatch, instant=instant)


async def test_an_instant_command_and_an_approval_in_a_word(monkeypatch, draft_events):
    _instant_reply(monkeypatch)
    await orchestrator.generate_ai_response("apri spotify", "", "", "s", principal=OWNER, delivery="live")
    assert [record["request_class"] for record in timings.recent()] == ["instant"]

    # "sì" resumes work started before: not a command of its own in the medians.
    _quiet(monkeypatch, decided={"transcription": "Ok.", "audio_base64": "", "audio_mime": ""})
    await orchestrator.generate_ai_response("sì", "", "", "s", principal=OWNER, delivery="live")
    assert len(timings.recent()) == 1


async def test_a_command_that_ends_after_its_request_is_timed_to_its_end(monkeypatch, draft_events):
    monkeypatch.setenv("AEHUB_ANSWER_TIMEOUT_SECONDS", "0.05")
    release = asyncio.Event()

    class Long:
        async def execute(self, state: Any) -> EngineResult:
            await release.wait()
            timings.note_event("tool.proposed", "web_search")
            return EngineResult("Trovato.")

    _quiet(monkeypatch)
    monkeypatch.setattr(respond, "get_agent_engine", AsyncMock(return_value=Long()))
    reply = await orchestrator.generate_ai_response("cerca", "", "", "s", principal=OWNER, delivery="live")
    assert reply["working"] is True
    assert timings.recent() == []

    await asyncio.sleep(0.1)
    release.set()
    for _ in range(100):
        if timings.recent():
            break
        await asyncio.sleep(0.01)
    [record] = timings.recent()
    assert record["request_class"] == "tools" and record["total"] >= 0.1


async def test_a_failed_or_stopped_command_stays_out_of_the_medians(monkeypatch, draft_events):
    class Broken:
        async def execute(self, state: Any) -> EngineResult:
            raise RuntimeError("no provider")

    _quiet(monkeypatch)
    monkeypatch.setattr(respond, "get_agent_engine", AsyncMock(return_value=Broken()))
    with pytest.raises(RuntimeError):
        await orchestrator.generate_ai_response("x", "", "", "s", principal=OWNER, delivery="live")
    await asyncio.sleep(0)

    [record] = timings.recent()
    assert record["outcome"] == "failed"
    assert timings.stats()["classes"]["simple"] == {
        **timings.stats()["classes"]["simple"],
        "count": 0,
        "failed": 1,
        "within": None,
    }


# WHAT THE NUCLEO SHOWS AT ONCE (Z1-B)


def test_the_guess_comes_from_the_role_of_the_triage():
    assert classes.command_guess("che ore sono?") == "simple"
    assert classes.command_guess("progetta l'architettura del backend e scrivi un piano di migrazione") == "long"
    # A role chosen for the command decides.
    assert classes.command_guess("che ore sono?", "architect") == "long"
    assert classes.command_guess("x", "no-such-role") == "long"


async def test_a_live_command_announces_its_class_and_the_usual_time(monkeypatch, draft_events):
    class Quick:
        async def execute(self, state: Any) -> EngineResult:
            return EngineResult("Sono le 10.")

    _quiet(monkeypatch)
    monkeypatch.setattr(respond, "get_agent_engine", AsyncMock(return_value=Quick()))
    await orchestrator.generate_ai_response(
        "che ore sono?", "", "", "s", principal=OWNER, delivery="live", command_id="cmd-1"
    )
    # The first time there is no estimate yet.
    assert ("answer.class", {"command_id": "cmd-1", "guess": "simple", "estimate": None}) in draft_events
    [record] = timings.recent()
    assert record["guess"] == "simple"

    draft_events.clear()
    await orchestrator.generate_ai_response(
        "che giorno è?", "", "", "s", principal=OWNER, delivery="live", command_id="cmd-2"
    )
    [announced] = [data for kind, data in draft_events if kind == "answer.class"]
    assert announced["guess"] == "simple" and announced["estimate"] == record["total"]

    # Not live: nobody follows the events, nothing is announced.
    draft_events.clear()
    await orchestrator.generate_ai_response("che ore sono?", "", "", "s", principal=OWNER)
    assert [kind for kind, _ in draft_events if kind == "answer.class"] == []


async def test_an_instant_command_announces_nothing(monkeypatch, draft_events):
    _instant_reply(monkeypatch)
    await orchestrator.generate_ai_response(
        "apri spotify", "", "", "s", principal=OWNER, delivery="live", command_id="c"
    )
    assert [kind for kind, _ in draft_events if kind == "answer.class"] == []
