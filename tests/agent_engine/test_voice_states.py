"""
@file tests/agent_engine/test_voice_states.py
@description ADR-079: the states of an answer and its voice.

- a draft has a state: `processing` (the Architect), `refining` (the Critic
  will check it), `final` (it will not change);
- only `final` text is spoken while it is written, one finished sentence at a
  time, each through the output guardrail; code, a list or a very long text
  stop that voice (answer.hush), and a draft that was not the answer stops it
  with its reset;
- the fast worker writes the spoken version of a report that has none, and
  says what an instant voice command did ("Fatto: ..."), at the lowest
  effort; on any failure the old line stays.
"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any, Dict, List
from unittest.mock import AsyncMock

import pytest

from app.agent_engine import runtime
from app.agent_engine.command import EngineResult
from app.agent_engine.reply import streaming, voice_version
from app.agent_engine.reply.spoken import SpokenSlot
from app.agent_engine.reply.streaming import FINAL, PROCESSING, REFINING, DraftStream, streaming_answer
from app.agent_engine.routing import Role
from app.agents import orchestrator
from app.agents.command import respond, shortcuts
from app.core.security import Principal, RoleEnum

OWNER = Principal(id="owner", role=RoleEnum.ADMIN, workspace_id="workspace-voice")
# Shaped like a Groq key, made up for the test.
FAKE_KEY = "gsk_" + "t" * 24


@pytest.fixture
def published(monkeypatch) -> List[tuple]:
    events: List[tuple] = []

    async def publish(session_id: str, event_type: str, data: Any, workspace_id: str = "") -> None:
        events.append((event_type, data))

    monkeypatch.setattr("app.core.event_bus.event_bus.publish", publish)
    monkeypatch.setattr(streaming, "DRAFT_INTERVAL", 0.0)
    return events


def said(events: List[tuple]) -> List[str]:
    return [data["text"] for kind, data in events if kind == "answer.speak"]


def kinds(events: List[tuple]) -> List[str]:
    return [kind for kind, _ in events]


async def write(draft: DraftStream, *pieces: str) -> None:
    for piece in pieces:
        await draft.delta(piece)
    await draft.finish()


# THE STATE OF A DRAFT


async def test_a_draft_says_its_state(published):
    draft = DraftStream("s", "w", "c-1")
    await draft.delta("Penso")
    assert published[-1] == ("answer.delta", {"text": "Penso", "state": PROCESSING, "command_id": "c-1"})

    await draft.set_state(REFINING)
    await draft.set_state(REFINING)
    await draft.set_state("other")
    # One event per change, and nothing for a state that is not one.
    assert [data for kind, data in published if kind == "answer.state"] == [{"state": REFINING, "command_id": "c-1"}]


def worker(role: Role) -> Any:
    return SimpleNamespace(model_provider=SimpleNamespace(role=role))


def test_the_state_of_the_text_the_worker_writes(monkeypatch):
    monkeypatch.delenv("AEHUB_CRITIC_SIMPLE", raising=False)
    # The Architect plans: its text will change.
    assert runtime._draft_state(worker(Role.ARCHITECT), {}) == PROCESSING
    # A simple question with nothing changed: the Critic is skipped, the
    # answer is final as it is written.
    assert runtime._draft_state(worker(Role.TRIAGE), {}) == FINAL
    assert runtime._draft_state(worker(Role.FAST_WORKER), {"tools_used": ["search_documents"]}) == FINAL
    # A tool that changes something, untrusted context, a research task:
    # the Critic checks it first.
    assert runtime._draft_state(worker(Role.TRIAGE), {"tools_used": ["write_file"]}) == REFINING
    assert runtime._draft_state(worker(Role.TRIAGE), {"untrusted_context": True}) == REFINING
    assert runtime._draft_state(worker(Role.RESEARCH), {}) == REFINING
    # The role that answered last wins over the chain's first.
    assert runtime._draft_state(worker(Role.ARCHITECT), {"worker_role": "triage"}) == FINAL

    monkeypatch.setenv("AEHUB_CRITIC_SIMPLE", "check")
    assert runtime._draft_state(worker(Role.TRIAGE), {}) == REFINING


# THE LIVE VOICE


async def test_a_final_answer_is_said_sentence_by_sentence(published):
    draft = DraftStream("s", "w", "c-1")
    await draft.set_state(FINAL)

    await draft.delta("Ciao! Sono **ÆHub**")
    # The first sentence goes as soon as it ends; the second waits for its end.
    assert said(published) == ["Ciao!"]
    await draft.delta(". Ti aiuto")
    assert said(published) == ["Ciao!", "Sono ÆHub."]
    await draft.finish()
    # The last one, with no mark after it, goes when the model ends.
    assert said(published) == ["Ciao!", "Sono ÆHub.", "Ti aiuto"]
    assert [data["index"] for kind, data in published if kind == "answer.speak"] == [0, 1, 2]
    assert draft.spoken_whole


async def test_each_sentence_passes_the_output_guardrail(published):
    draft = DraftStream("s", "w")
    await draft.set_state(FINAL)
    await write(draft, f"La chiave è {FAKE_KEY}. Fine.")
    assert FAKE_KEY not in " ".join(said(published))
    assert said(published)[1] == "Fine."


async def test_only_final_text_is_spoken(published):
    for state in (PROCESSING, REFINING):
        draft = DraftStream("s", "w")
        await draft.set_state(state)
        await write(draft, "Una frase. Un'altra.")
        assert not draft.spoken_whole
    assert said(published) == []


async def test_code_or_a_list_stops_the_live_voice(published):
    draft = DraftStream("s", "w")
    await draft.set_state(FINAL)
    await write(draft, "Ecco la funzione. ", "```python\nprint(1)\n```\nFatto.")
    assert said(published) == ["Ecco la funzione."]
    assert kinds(published).count("answer.hush") == 1
    # The spoken version at the end says it instead.
    assert not draft.spoken_whole

    published.clear()
    draft = DraftStream("s", "w")
    await draft.set_state(FINAL)
    await write(draft, "Tre cose:\n- una\n- due")
    # Nothing was said yet: nothing to stop.
    assert said(published) == [] and "answer.hush" not in kinds(published)


async def test_a_very_long_answer_is_not_read_whole(published, monkeypatch):
    monkeypatch.setattr(streaming, "LIVE_MAX_CHARS", 40)
    draft = DraftStream("s", "w")
    await draft.set_state(FINAL)
    await write(draft, "Prima frase corta. ", "Seconda frase che supera il limite di lettura.")
    assert said(published) == ["Prima frase corta."]
    assert "answer.hush" in kinds(published)


async def test_the_spoken_block_is_never_said_live(published):
    draft = DraftStream("s", "w")
    await draft.set_state(FINAL)
    await write(draft, "La risposta è pronta. <spoken>Detto a parte.</spoken>")
    assert said(published) == ["La risposta è pronta."]


async def test_a_draft_that_was_not_the_answer_stops_its_voice(published):
    draft = DraftStream("s", "w")
    await draft.set_state(FINAL)
    await draft.delta("Controllo subito. ")
    await draft.reset()
    assert said(published) == ["Controllo subito."]
    assert kinds(published)[-1] == "answer.reset"
    # The next turn starts afresh.
    assert draft.said == [] and not draft.hushed
    await write(draft, "La luce è accesa.")
    assert said(published)[-1] == "La luce è accesa." and draft.spoken_whole


# THE FAST WORKER'S LINES


class FastWorker:
    def __init__(self, output: Any = "", delay: float = 0.0, error: bool = False) -> None:
        self.output = output
        self.delay = delay
        self.error = error
        self.contexts: List[Dict[str, Any]] = []

    async def generate(self, context: Dict[str, Any]) -> Dict[str, Any]:
        self.contexts.append(context)
        if self.delay:
            await asyncio.sleep(self.delay)
        if self.error:
            raise RuntimeError("no key")
        return {"output": self.output}


@pytest.fixture
def fast(monkeypatch):
    def install(model: FastWorker) -> FastWorker:
        class Router:
            def provider_for(self, role: Role) -> FastWorker:
                assert role == Role.FAST_WORKER
                return model

        monkeypatch.setattr("app.agent_engine.routing.ModelRouter", Router)
        return model

    return install


async def test_the_fast_worker_writes_the_spoken_version(fast):
    model = fast(FastWorker("**Ho finito**: tre file sistemati."))
    spoken = await voice_version.voice_version("# Report\n\n| file | stato |\n...", "it")
    assert spoken == "Ho finito: tre file sistemati."
    [context] = model.contexts
    # Always the lowest effort, in the user's language, never in the draft.
    assert context["effort"] == "low"
    assert "Italian" in context["system_prompt"]
    assert context["prompt"].startswith("# Report")


async def test_without_the_fast_worker_the_rule_stays(fast, monkeypatch):
    assert await voice_version.voice_version("", "it") is None
    fast(FastWorker(error=True))
    assert await voice_version.voice_version("Report.", "it") is None
    fast(FastWorker("x" * 500))
    assert await voice_version.voice_version("Report.", "it") is None
    monkeypatch.setenv("AEHUB_VOICE_VERSION_TIMEOUT_SECONDS", "0.01")
    fast(FastWorker("Tardi.", delay=0.5))
    assert await voice_version.voice_version("Report.", "it") is None


async def test_a_voice_command_is_answered_done(fast, monkeypatch):
    model = fast(FastWorker("Fatto: luce della cucina accesa."))
    assert await voice_version.done_line("Luce accesa.", "it") == "Fatto: luce della cucina accesa."
    assert model.contexts[0]["effort"] == "low"
    assert model.contexts[0]["prompt"] == "Luce accesa."

    # A line that does not start as asked, a failure or a slow model: the
    # command's own line.
    fast(FastWorker("La luce ora è accesa."))
    assert await voice_version.done_line("Luce accesa.", "it") == "Luce accesa."
    fast(FastWorker(error=True))
    assert await voice_version.done_line("Light on.", "en") == "Light on."
    monkeypatch.setenv("AEHUB_DONE_LINE_TIMEOUT_SECONDS", "0.01")
    fast(FastWorker("Fatto: tardi.", delay=0.5))
    assert await voice_version.done_line("Luce accesa.", "it") == "Luce accesa."


async def test_the_fast_worker_never_writes_into_the_draft(fast, published):
    class Drafting(FastWorker):
        async def generate(self, context: Dict[str, Any]) -> Dict[str, Any]:
            assert streaming.current_draft() is None
            return {"output": "Fatto: ok."}

    fast(Drafting())
    with streaming_answer(DraftStream("s", "w")):
        assert await voice_version.done_line("Ok.", "it") == "Fatto: ok."


# THE ORCHESTRATOR


def engine(answer: str, slot_fill: Dict[str, Any] | None = None, live_text: str = "") -> Any:
    class Engine:
        async def execute(self, state: Any) -> EngineResult:
            from app.agent_engine.reply.spoken import current_slot

            draft = streaming.current_draft()
            if live_text and draft is not None:
                await draft.set_state(FINAL)
                await write(draft, live_text)
            slot = current_slot()
            for key, value in (slot_fill or {}).items():
                setattr(slot, key, value)
            return EngineResult(answer)

    return Engine()


@pytest.fixture
def quiet(monkeypatch):
    monkeypatch.setattr(respond, "_decision_reply", AsyncMock(return_value=None))
    monkeypatch.setattr(respond, "_instant_reply", AsyncMock(return_value=None))


async def test_a_reply_said_live_is_not_said_again(monkeypatch, published, quiet):
    monkeypatch.setattr(
        respond, "get_agent_engine", AsyncMock(return_value=engine("Sono ÆHub.", live_text="Sono ÆHub."))
    )
    reply = await orchestrator.generate_ai_response(
        "chi sei?", "", "", "s", principal=OWNER, delivery="live", command_id="c-1"
    )
    assert reply["spoken_live"] is True
    assert said(published) == ["Sono ÆHub."]


async def test_a_report_without_a_spoken_version_is_rewritten(monkeypatch, published, quiet, fast):
    report = "## Risultato\n\n- file A sistemato\n- file B sistemato\n- test verdi"
    fast(FastWorker("Ho sistemato due file e i test sono verdi."))
    slot = {"spoken": "Risultato. Il resto è nello storico della run.", "more": True, "full": report, "by_rule": True}
    monkeypatch.setattr(respond, "get_agent_engine", AsyncMock(return_value=engine(report, slot)))
    reply = await orchestrator.generate_ai_response(
        "sistema i file", "", "", "s", principal=OWNER, delivery="live", command_id="c-2"
    )
    assert reply["transcription"] == "Ho sistemato due file e i test sono verdi."
    assert "spoken_live" not in reply

    # With its own spoken version (checked by the Critic) nothing is rewritten.
    model = fast(FastWorker("mai usato"))
    slot = {"spoken": "Due file sistemati.", "more": True, "full": report, "by_rule": False}
    monkeypatch.setattr(respond, "get_agent_engine", AsyncMock(return_value=engine(report, slot)))
    reply = await orchestrator.generate_ai_response(
        "sistema i file", "", "", "s", principal=OWNER, delivery="live", command_id="c-3"
    )
    assert reply["transcription"] == "Due file sistemati." and model.contexts == []


async def test_an_instant_voice_command_says_done(monkeypatch, fast):
    async def instant(text: str, principal: Any, session_id: str, input_channel: str) -> Dict[str, Any]:
        return {"tool": "lights", "ms": 12, "success": True, "text": "Luce accesa."}

    monkeypatch.setattr("app.instant.runner.try_instant", instant)
    monkeypatch.setattr("app.core.interface.interface_language", lambda: "it")
    monkeypatch.setattr(shortcuts, "_voice", AsyncMock(return_value=("", "")))
    monkeypatch.setattr("app.core.event_bus.event_bus.publish", AsyncMock())
    fast(FastWorker("Fatto: luce accesa."))

    by_voice = await shortcuts._instant_reply("accendi la luce", OWNER, "s", "voice")
    assert by_voice["transcription"] == "Fatto: luce accesa."
    # Typed: the command's own line, at once.
    typed = await shortcuts._instant_reply("accendi la luce", OWNER, "s", "text")
    assert typed["transcription"] == "Luce accesa."


def test_the_slot_keeps_the_full_answer_and_the_rule():
    slot = SpokenSlot()
    assert slot.full is None and slot.by_rule is False


# THE TIME TO THE FIRST WORD SAID


async def test_the_first_sentence_is_said_before_the_answer_ends(published):
    """
    A model that writes for 0.6 s: the first sentence goes out when it is
    written (about 0.1 s), not when the whole answer is (ADR-079). Before,
    the voice started only after the whole answer and the Critic.
    """
    import time

    from pydantic_ai.models.function import AgentInfo, FunctionModel

    from app.agent_engine.adapters.pydantic_ai_adapter import PydanticAIAdapter

    async def slow(messages: Any, info: AgentInfo) -> Any:
        yield "Domani piove. "
        for piece in ("Prendi ", "l'ombrello ", "e ", "la ", "giacca."):
            await asyncio.sleep(0.1)
            yield piece

    adapter = PydanticAIAdapter(model_name="fake", provider="openai", api_key="test-only")
    adapter._model = FunctionModel(stream_function=slow)
    adapter._model_client = adapter._client

    spoken_at: List[float] = []

    async def publish(session_id: str, event_type: str, data: Any, workspace_id: str = "") -> None:
        if event_type == "answer.speak":
            spoken_at.append(time.monotonic())

    import app.core.event_bus as bus

    original = bus.event_bus.publish
    bus.event_bus.publish = publish  # type: ignore[method-assign]
    try:
        draft = DraftStream("s", "w")
        await draft.set_state(FINAL)
        started = time.monotonic()
        with streaming_answer(draft):
            result = await adapter.generate({"prompt": "che tempo fa?"})
        ended = time.monotonic()
    finally:
        bus.event_bus.publish = original  # type: ignore[method-assign]

    assert result["output"] == "Domani piove. Prendi l'ombrello e la giacca."
    first = spoken_at[0] - started
    assert first < 0.3, f"first sentence said after {first:.2f} s"
    assert ended - started >= 0.5
    assert len(spoken_at) == 2
