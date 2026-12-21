"""
@file tests/agent_engine/test_text_output.py
@description The Nucleo's voice switch off (ADR-087): the same loop, the
answer in writing only.

- no spoken version is asked of the model (fewer tokens out) nor written
  after it by the fast worker;
- nothing is said while the answer is written (no answer.speak), no audio;
- the reply is the whole answer, in markdown, marked `written`, and the
  live answer.final carries no "speak".
"""

from __future__ import annotations

from typing import Any, Dict
from unittest.mock import AsyncMock

import pytest

from app.agent_engine.application import NativeAgentWorker
from app.agent_engine.command import EngineResult
from app.agent_engine.reply import streaming
from app.agent_engine.reply.spoken import SPOKEN_INSTRUCTION, reply_by_voice, replying
from app.agent_engine.reply.streaming import FINAL, DraftStream
from app.agents import orchestrator
from app.agents.command import respond, speech
from app.core.security import Principal, RoleEnum

OWNER = Principal(id="owner", role=RoleEnum.ADMIN, workspace_id="workspace-text")
REPORT = "## Risultato\n\n| file | stato |\n|---|---|\n| A | sistemato |\n\n```python\nprint(42)\n```"


@pytest.fixture
def quiet(monkeypatch):
    monkeypatch.setattr(respond, "_decision_reply", AsyncMock(return_value=None))
    monkeypatch.setattr(respond, "_instant_reply", AsyncMock(return_value=None))


def engine(answer: str, live_text: str = "", slot_fill: Dict[str, Any] | None = None) -> Any:
    class Engine:
        prompt = ""

        async def execute(self, state: Any) -> EngineResult:
            from app.agent_engine.reply.spoken import current_slot

            Engine.prompt = NativeAgentWorker(model_provider=None, system_prompt="Contract.").full_system_prompt()  # type: ignore[arg-type]
            draft = streaming.current_draft()
            if live_text and draft is not None:
                await draft.set_state(FINAL)
                for piece in live_text.split(" "):
                    await draft.delta(piece + " ")
                await draft.finish()
            for key, value in (slot_fill or {}).items():
                setattr(current_slot(), key, value)
            return EngineResult(answer)

    return Engine()


def test_by_default_the_answer_is_also_spoken():
    assert reply_by_voice() is True
    with replying(False):
        assert reply_by_voice() is False
    assert reply_by_voice() is True


def test_the_model_is_not_asked_for_a_spoken_version_with_the_voice_off():
    worker = NativeAgentWorker(model_provider=None, system_prompt="Contract.")  # type: ignore[arg-type]
    assert SPOKEN_INSTRUCTION in worker.full_system_prompt()
    with replying(False):
        assert SPOKEN_INSTRUCTION not in worker.full_system_prompt()


async def test_a_written_draft_is_never_said(draft_events):
    with replying(False):
        draft = DraftStream("s", "w", "c-1")
    await draft.set_state(FINAL)
    for piece in ("Fatto. ", "Tutto ", "a posto."):
        await draft.delta(piece)
    await draft.finish()
    kinds = [kind for kind, _ in draft_events]
    assert "answer.delta" in kinds
    assert "answer.speak" not in kinds and "answer.hush" not in kinds


async def test_the_reply_is_the_whole_answer_written(monkeypatch, draft_events, quiet):
    app = engine(REPORT + "\n<spoken>Un file sistemato.</spoken>", live_text="Sistemo il file.")
    monkeypatch.setattr(respond, "get_agent_engine", AsyncMock(return_value=app))
    voice_version = AsyncMock(return_value="mai usata")
    monkeypatch.setattr("app.agent_engine.reply.voice_version.voice_version", voice_version)
    speak = AsyncMock(return_value=("audio", "audio/mpeg"))
    monkeypatch.setattr(speech, "speak", speak)

    reply = await orchestrator.generate_ai_response(
        "sistema il file", "", "", "s", principal=OWNER, delivery="live", command_id="c-7", output="text"
    )

    # The whole answer, formatted; never the spoken block.
    assert reply["transcription"] == REPORT
    assert reply["written"] is True
    assert reply["audio_base64"] == ""
    assert "spoken_live" not in reply and "full_in_run" not in reply
    voice_version.assert_not_awaited()
    speak.assert_not_awaited()
    assert SPOKEN_INSTRUCTION not in app.prompt
    # Nothing said live; the live answer is not one to speak.
    assert [kind for kind, _ in draft_events].count("answer.speak") == 0
    [final] = [data for kind, data in draft_events if kind == "answer.final"]
    assert final["reply"]["written"] is True and "speak" not in final["reply"]


async def test_the_full_answer_of_the_slot_wins(monkeypatch, draft_events, quiet):
    app = engine("Risultato.", slot_fill={"full": REPORT, "by_rule": True, "run_id": "run-9"})
    monkeypatch.setattr(respond, "get_agent_engine", AsyncMock(return_value=app))
    reply = await orchestrator.generate_ai_response("sistema", "", "", "s", principal=OWNER, output="text")
    assert reply == {"transcription": REPORT, "audio_base64": "", "audio_mime": "", "written": True, "run_id": "run-9"}


async def test_an_unknown_output_is_refused():
    with pytest.raises(ValueError):
        await orchestrator.generate_ai_response("x", "", "", "s", principal=OWNER, output="braille")
