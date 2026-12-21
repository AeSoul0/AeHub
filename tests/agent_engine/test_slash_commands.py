"""
@file tests/agent_engine/test_slash_commands.py
@description Roadmap point 13 (ADR-113): slash commands run with no model.

- the parser takes "/name words" in Italian and English, and leaves paths
  and ordinary text alone;
- an instant command runs through the Tool Gateway with no engine at all,
  even with the guessing from sentences switched off;
- what cannot run (unknown command, wrong words, an unknown app, a
  computer control in a container) is answered at once, never by the
  engine;
- a model command becomes the engine's request;
- GET /api/instant/commands lists them, with the computer and the model's
  state.
"""

from __future__ import annotations

import asyncio
import json
import sys
from types import SimpleNamespace
from typing import Any, Dict
from unittest.mock import AsyncMock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.agent_engine.command import EngineResult
from app.agents import orchestrator
from app.agents.command import respond, speech
from app.api import instant as instant_api
from app.core.runtime_config import replace_stored
from app.core.security import Principal, RoleEnum, resolve_principal
from app.domain.models.audit import AuditLog
from app.instant import apps as apps_module
from app.instant import reminders, slash
from app.skills.apps_skill import AppsSkill
from app.skills.system_skill import SystemSkill

WORKSPACE = "workspace-slash"
OWNER = Principal(id="owner-slash", role=RoleEnum.ADMIN, workspace_id=WORKSPACE)


@pytest.fixture(autouse=True)
def clean_settings():
    replace_stored({})
    yield
    replace_stored({})


# PARSER


@pytest.mark.parametrize(
    "text, command, args, language",
    [
        ("/timer 10", "timer", "10", None),
        ("  /Apri Spotify  ", "open", "Spotify", "it"),
        ("/open Visual Studio Code", "open", "Visual Studio Code", "en"),
        ("/volume giù", "volume", "giù", None),
        ("/ricordami tra 10 minuti di chiamare Renée", "remind", "tra 10 minuti di chiamare Renée", "it"),
        ("/cerca il meteo\na Lisbona", "search", "il meteo\na Lisbona", "it"),
        ("/riassumi", "summarize", "", "it"),
        ("/help", "help", "", "en"),
    ],
)
def test_commands_are_read_in_both_languages(text, command, args, language):
    parsed = slash.parse(text)
    assert parsed is not None and parsed.command is not None
    assert (parsed.command.id, parsed.args, parsed.language) == (command, args, language)


@pytest.mark.parametrize(
    "text",
    ["apri Spotify", "/home/marco/note.txt", "C:/Users/Renée", "/tmp/out/report.md", "/ 10", "/123", "// commento", ""],
)
def test_paths_and_ordinary_text_are_not_commands(text):
    assert slash.parse(text) is None


def test_an_unknown_name_is_still_a_command():
    parsed = slash.parse("/xyz qualcosa")
    assert parsed is not None and parsed.command is None and parsed.name == "xyz"


@pytest.mark.parametrize(
    "text, language, sentence",
    [
        ("/timer 10", "it", "timer di 10 minuti"),
        ("/timer 2,5", "en", "timer for 2,5 minutes"),
        ("/timer 30 secondi", "it", "timer di 30 secondi"),
        ("/volume su", "it", "alza il volume"),
        ("/volume GIÙ", "it", "abbassa il volume"),
        ("/volume mute", "en", "mute"),
        ("/pausa", "it", "pausa"),
        ("/screenshot", "en", "take a screenshot"),
        ("/remind at 18 to leave", "en", "remind me at 18 to leave"),
        ("/volume forte", "it", None),
        ("/timer", "it", None),
        ("/pausa adesso", "it", None),
    ],
)
def test_each_command_becomes_a_known_sentence(text, language, sentence):
    parsed = slash.parse(text)
    assert parsed is not None
    assert slash.sentence(parsed, language) == sentence


def test_every_command_has_its_names_and_usage():
    names = [name for command in slash.COMMANDS for name in (command.it, command.en)]
    ids = [command.id for command in slash.COMMANDS]
    assert len(set(ids)) == len(ids)
    # A name means one command only.
    assert len({slash.parse(f"/{name}").command.id for name in names}) == len(ids)
    for command in slash.COMMANDS:
        if command.args == "required":
            assert command.id in slash.USAGE["it"] and command.id in slash.USAGE["en"]
    assert slash.REPLIES["it"].keys() == slash.REPLIES["en"].keys()


# END TO END: orchestrator -> slash -> instant -> Tool Gateway, no engine


@pytest.fixture
def no_model(agent_infrastructure, tmp_path, monkeypatch):
    """The apps and system skills, outside a container; an engine that must never run."""
    monkeypatch.setattr(apps_module, "in_container", lambda: False)
    monkeypatch.setattr("app.skills.apps_skill.in_container", lambda: False)
    marker = tmp_path / "opened.txt"
    replace_stored(
        {
            "AEHUB_UI_LANGUAGE": "it",
            "AEHUB_APPS": json.dumps({"prova": [sys.executable, "-c", f"open({str(marker)!r}, 'w').write('ok')"]}),
        }
    )
    registry = agent_infrastructure.use_skills(AppsSkill(), SystemSkill())
    monkeypatch.setattr("app.skills.registry.skill_registry", registry)

    engine = AsyncMock(side_effect=RuntimeError("No worker and no model router: the engine was built without models."))
    monkeypatch.setattr(respond, "get_agent_engine", AsyncMock(return_value=SimpleNamespace(execute=engine)))
    monkeypatch.setattr(speech, "speak", AsyncMock(return_value=("", "")))
    monkeypatch.setattr("app.core.event_bus.event_bus.publish", AsyncMock())
    monkeypatch.setattr(
        "app.instant.installed_apps.resolve", lambda words: SimpleNamespace(app=None, candidates=[], ambiguous=False)
    )
    yield SimpleNamespace(engine=engine, marker=marker, registry=registry)


def _ask(text: str, channel: str = "text") -> Dict[str, Any]:
    return asyncio.run(orchestrator.generate_ai_response(text, "", "", OWNER.id, OWNER, input_channel=channel))


def test_a_timer_runs_with_no_model(no_model, db_session_factory):
    reply = _ask("/timer 10")

    assert reply["transcription"] == "Timer di 10 minuti avviato."
    assert reply["instant"]["tool"] == "set_timer" and reply["instant"]["success"] is True
    assert [item.text for item in reminders.pending(WORKSPACE)] == ["Timer of 10 minutes: time is up."]
    no_model.engine.assert_not_awaited()
    with db_session_factory() as db:
        decisions = [row.decision for row in db.query(AuditLog).filter(AuditLog.tool_name == "set_timer")]
    assert "ALLOW" in decisions


def test_english_names_answer_in_english_and_apps_open(no_model):
    from tests.agent_engine.test_instant_commands import _wait_for

    assert _ask("/open prova")["transcription"] == "Opening prova."
    assert _wait_for(no_model.marker)
    assert _ask("/pomodoro")["instant"]["tool"] == "start_pomodoro"
    no_model.engine.assert_not_awaited()


def test_they_run_even_with_the_guessing_switched_off(no_model):
    replace_stored({"AEHUB_UI_LANGUAGE": "it", "AEHUB_INSTANT_COMMANDS": "off"})

    assert _ask("/timer 1")["transcription"] == "Timer di 1 minuto avviato."
    no_model.engine.assert_not_awaited()


@pytest.mark.parametrize(
    "text, expected, tool",
    [
        ("/xyz", "Non conosco il comando /xyz. Scrivi /aiuto per vedere quelli che ci sono.", "slash_unknown"),
        (
            "/remind",
            "Use it like this: /remind in 10 minutes to call Marco, or /remind at 6 pm to leave.",
            "slash_usage",
        ),
        ("/timer tanto", "Si usa così: /timer 10 (minuti), /timer 1h30m, oppure /timer 30 secondi.", "slash_usage"),
        ("/pausa adesso", "/pausa non vuole altre parole: scrivi solo /pausa.", "slash_usage"),
        ("/apri Pippo Æ", "Non trovo un'app o una cartella chiamata «Pippo Æ».", "slash_not_found"),
        ("/nuova", "/nuova si usa dalla barra dei comandi dell'app.", "slash_interface"),
        ("/cerca", "Si usa così: /cerca il meteo a Lisbona.", "slash_usage"),
    ],
)
def test_what_cannot_run_is_answered_without_the_engine(no_model, text, expected, tool):
    reply = _ask(text)

    assert reply["transcription"] == expected
    assert reply["instant"]["tool"] == tool and reply["instant"]["success"] is False
    no_model.engine.assert_not_awaited()


def test_help_lists_every_command_and_the_model_ones(no_model):
    text = _ask("/aiuto", channel="voice")["transcription"]

    assert text.startswith("Comandi: /aiuto, /nuova, /voce, /ferma, /apri")
    assert text.endswith("Quelli che usano il modello: /cerca, /riassumi.")
    no_model.engine.assert_not_awaited()


def test_stop_cancels_only_this_conversations_runs(no_model):
    from app.agent_engine.control import run_registry

    mine = run_registry.register("run-mine", OWNER.id, WORKSPACE, OWNER.id)
    other_chat = run_registry.register("run-other-chat", f"{OWNER.id}~other", WORKSPACE, OWNER.id)
    someone = run_registry.register("run-someone", OWNER.id, WORKSPACE, "someone-else")
    try:
        assert _ask("/ferma")["transcription"] == "Fermo il lavoro in corso di questa conversazione (1)."
        assert mine.is_cancelled and not other_chat.is_cancelled and not someone.is_cancelled
    finally:
        for run_id in ("run-mine", "run-other-chat", "run-someone"):
            run_registry.unregister(run_id)
    assert _ask("/stop")["transcription"] == "Nothing to stop: no work is running in this conversation."
    assert _ask("/ferma tutto")["transcription"] == "/ferma non vuole altre parole: scrivi solo /ferma."
    no_model.engine.assert_not_awaited()


def test_a_computer_control_in_a_container_says_so(no_model, monkeypatch):
    monkeypatch.setattr(apps_module, "in_container", lambda: True)

    reply = _ask("/volume su")

    assert reply["transcription"] == "/volume agisce sul computer, ma qui ÆHub non è sul tuo PC."
    no_model.engine.assert_not_awaited()
    # A timer is not on the computer: it still runs.
    assert _ask("/timer 5")["instant"]["success"] is True


def test_a_model_command_becomes_the_engines_request(agent_infrastructure, monkeypatch):
    engine = AsyncMock(return_value=EngineResult("From the engine."))
    monkeypatch.setattr(respond, "get_agent_engine", AsyncMock(return_value=SimpleNamespace(execute=engine)))
    monkeypatch.setattr(speech, "speak", AsyncMock(return_value=("", "")))

    assert _ask("/cerca il meteo a Lisbona")["transcription"] == "From the engine."
    assert _ask("/summarize the decisions")["transcription"] == "From the engine."

    asked = [call.args[0].text for call in engine.await_args_list]
    assert asked == [
        "Cerca sul web e rispondi con le fonti: il meteo a Lisbona",
        "Summarize this conversation in a few points, above all: the decisions",
    ]


def test_a_path_still_goes_to_the_engine(agent_infrastructure, monkeypatch):
    engine = AsyncMock(return_value=EngineResult("From the engine."))
    monkeypatch.setattr(respond, "get_agent_engine", AsyncMock(return_value=SimpleNamespace(execute=engine)))
    monkeypatch.setattr(speech, "speak", AsyncMock(return_value=("", "")))

    assert _ask("/home/marco/note.txt riassumilo")["transcription"] == "From the engine."
    assert engine.await_args.args[0].text == "/home/marco/note.txt riassumilo"


# API


def _client(signed_in: bool = True) -> TestClient:
    app = FastAPI()
    app.include_router(instant_api.router)
    if signed_in:
        app.dependency_overrides[resolve_principal] = lambda: OWNER
    return TestClient(app)


def test_the_menu_lists_the_commands_and_the_state(monkeypatch):
    from app.core.settings_service import ConfigIssue

    monkeypatch.setattr(apps_module, "in_container", lambda: True)
    monkeypatch.setattr(
        "app.core.settings_service.check_configuration",
        lambda: [
            ConfigIssue("home_broker_missing", "error", "MQTT is not reachable."),
            ConfigIssue(
                "provider_key_missing", "error", "The openai provider is used by worker, but OPENAI_API_KEY is not set."
            ),
        ],
    )

    body = _client().get("/api/instant/commands").json()

    assert [command["id"] for command in body["commands"]] == [command.id for command in slash.COMMANDS]
    timer = next(command for command in body["commands"] if command["id"] == "timer")
    assert timer == {
        "id": "timer",
        "it": "timer",
        "en": "timer",
        "kind": "instant",
        "args": "required",
        "where": "anywhere",
    }
    assert body["computer"] is False
    # The home devices' error does not stop a model: the provider's does.
    assert body["model_problem"].startswith("The openai provider is used by worker")


def test_with_a_model_ready_there_is_no_problem(monkeypatch):
    monkeypatch.setattr("app.core.settings_service.check_configuration", lambda: [])
    body = _client().get("/api/instant/commands").json()
    assert body["model_problem"] is None


def test_the_menu_needs_a_session():
    assert _client(signed_in=False).get("/api/instant/commands").status_code == 401
