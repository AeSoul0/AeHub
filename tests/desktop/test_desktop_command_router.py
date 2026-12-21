"""
@file tests/desktop/test_desktop_command_router.py
@description PR 2 of the architecture plan: a command goes through the
handlers of respond.py in a fixed order (retry, slash command, yes or no to
an approval, instant command) and, when none answers, reaches the engine as
a typed Command. On the system the app runs on (Windows and Linux).

Where that goes wrong:

- a path typed on Windows ("C:\\Users\\...", a network share "\\\\NAS\\...")
  or on Fedora ("/home/...", "~/Scaricati/...") read as a slash command and
  answered without the engine; the path must reach it unchanged;
- a command with attachments decided as "sì" or run as an instant command:
  with files attached it is always a request for the engine;
- a voice transcript reaching the engine as typed text, or the model chosen
  in the Nucleo lost on the way;
- a later handler, or the engine, running after an earlier one answered;
- the removed facade app/runtime/aurora.py still importable in the installed
  app, which runs the engine with `python -I`.

Needs no PostgreSQL and no model: the engine is a fake that records the
Command it receives.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path
from typing import Any, List
from unittest.mock import AsyncMock

import pytest

from app.agent_engine.command import Command, EngineResult
from app.agents.command import channels, respond, speech
from app.core.security import Principal, RoleEnum

BACKEND = Path(__file__).resolve().parents[2] / "backend"
OWNER = Principal(id="owner-router", role=RoleEnum.ADMIN, workspace_id="workspace-router")


class _Engine:
    def __init__(self) -> None:
        self.commands: List[Command] = []

    async def execute(self, command: Command) -> EngineResult:
        self.commands.append(command)
        return EngineResult("Dall'engine.", "run-router")


@pytest.fixture
def engine(monkeypatch: pytest.MonkeyPatch) -> _Engine:
    fake = _Engine()
    monkeypatch.setattr(respond, "get_agent_engine", AsyncMock(return_value=fake))
    monkeypatch.setattr(respond, "_announce_class", AsyncMock())
    monkeypatch.setattr(respond.event_bus, "publish", AsyncMock())
    monkeypatch.setattr(speech, "speak", AsyncMock(return_value=("", "")))
    # Neither a pending approval nor an instant command, unless a test says so.
    monkeypatch.setattr(respond, "_decision_reply", AsyncMock(return_value=None))
    monkeypatch.setattr(respond, "_instant_reply", AsyncMock(return_value=None))
    return fake


async def _ask(text: Any, **options: Any) -> dict[str, Any]:
    return await respond.generate_ai_response(text, "", "", "session-router", OWNER, output="text", **options)


def test_the_handlers_run_in_a_fixed_order() -> None:
    assert respond.HANDLERS == (
        respond._recovery,
        respond._slash,
        respond._decision,
        respond._proposal_answer,
        respond._instant,
    )


@pytest.mark.parametrize(
    "text",
    [
        "C:\\Users\\Renée\\Documenti\\nota.txt riassumilo",
        "C:/Users/Renée/Desktop/lista.md cosa c'è?",
        "\\\\NAS\\condivisa\\report.docx leggilo",
        "/home/marco/Scaricati/nota.txt riassumilo",
        "~/Documenti/piano.md cosa manca?",
    ],
)
async def test_a_path_of_either_system_reaches_the_engine_unchanged(engine: _Engine, text: str) -> None:
    reply = await _ask(text)

    assert reply["transcription"] == "Dall'engine."
    assert reply["run_id"] == "run-router"
    assert [command.text for command in engine.commands] == [text]
    respond._decision_reply.assert_awaited_once()  # type: ignore[attr-defined]
    respond._instant_reply.assert_awaited_once()  # type: ignore[attr-defined]


async def test_with_attachments_it_is_always_a_request_for_the_engine(engine: _Engine) -> None:
    attachment = {"name": "foto.png", "kind": "image", "text": ""}

    await _ask("sì", attachments=[attachment])

    respond._decision_reply.assert_not_awaited()  # type: ignore[attr-defined]
    respond._instant_reply.assert_not_awaited()  # type: ignore[attr-defined]
    assert engine.commands[0].attachments == [attachment]


async def test_a_voice_command_keeps_its_channel_and_the_chosen_model(engine: _Engine) -> None:
    token = channels._model.set("openai:gpt-test")
    try:
        await _ask("che tempo fa domani a Torino?", input_channel="voice", role="research")
    finally:
        channels._model.reset(token)

    command = engine.commands[0]
    assert (command.input_channel, command.role, command.model) == ("voice", "research", "openai:gpt-test")
    assert command.principal is OWNER and command.session_id == "session-router"
    # A new command, not a retry: the engine gives it its run id.
    assert command.retry_of is None and command.run_id is None


async def test_the_first_handler_that_answers_ends_the_command(engine: _Engine, monkeypatch) -> None:
    decided = {"transcription": "Ok, procedo.", "audio_base64": "", "audio_mime": ""}
    monkeypatch.setattr(respond, "_decision_reply", AsyncMock(return_value=decided))

    assert await _ask("sì") == decided
    respond._instant_reply.assert_not_awaited()  # type: ignore[attr-defined]
    assert engine.commands == []


async def test_a_list_of_parts_skips_the_handlers(engine: _Engine, monkeypatch) -> None:
    slash = AsyncMock(return_value=(None, None))
    monkeypatch.setattr(respond, "_slash_reply", slash)

    await _ask([{"text": "/timer 5"}, {"image": "..."}])

    slash.assert_not_awaited()
    respond._decision_reply.assert_not_awaited()  # type: ignore[attr-defined]
    assert engine.commands[0].text == "/timer 5"


async def test_a_parked_run_answers_with_its_question(engine: _Engine, monkeypatch) -> None:
    parked = {"status": "WAITING_APPROVAL", "run_id": "run-router"}
    monkeypatch.setattr(engine, "execute", AsyncMock(return_value=EngineResult(parked, "run-router")))
    seen = AsyncMock(return_value="Posso eliminare nota.txt? Sì o no.")
    monkeypatch.setattr(respond, "_parked_question", seen)

    reply = await _ask("elimina nota.txt")

    assert reply["awaiting_approval"] is True
    assert reply["transcription"] == "Posso eliminare nota.txt? Sì o no."
    assert seen.await_args.args[0] is parked


def test_the_installed_app_has_no_facade_and_has_the_command() -> None:
    code = (
        f"import sys; sys.path.insert(0, {str(BACKEND)!r}); import importlib.util as u; "
        "sys.exit(0 if u.find_spec('app.runtime.aurora') is None "
        "and u.find_spec('app.agent_engine.command') is not None else 1)"
    )
    result = subprocess.run(
        [sys.executable, "-I", "-c", code], capture_output=True, text=True, timeout=120, check=False
    )
    assert result.returncode == 0, result.stderr
