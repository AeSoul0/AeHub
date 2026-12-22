"""
@file tests/agent_engine/test_delegation_request.py
@description Asked for subagents, Aurora uses them or says why not.

Which requests ask for agents (Italian and English, and the words that only
look like it), the run then shown delegate_task and told to use it, and the
answer's last line when no subagent ran: delegation off, the call refused,
or the model working alone.
"""

from __future__ import annotations

import json
from typing import Any, Dict

import pytest
from agent_test_data import NoteSkill, scripted_engine, tool_names

from app.agent_engine import runtime as runtime_module
from app.agent_engine.control import run_registry
from app.agent_engine.delegation_request import (
    WORKER_INSTRUCTION,
    asks_for_subagents,
    missing_delegation_reason,
    with_delegation,
    with_delegation_notice,
)
from app.agent_engine.resources import PROFILES, TaskClass
from app.core.security import Principal, RoleEnum
from app.skills.orchestration_skill import OrchestrationSkill

SESSION_ID = "session-agents"
WORKSPACE_ID = "workspace-agents"


# WHICH REQUESTS ASK FOR AGENTS


@pytest.mark.parametrize(
    "text",
    [
        "usa gli agenti per cercare le novità su Rust e Go",
        "Usa dei sub-agenti per confrontare tre librerie",
        "dividi il lavoro tra più agenti: riassumi questi tre documenti",
        "fallo con gli agenti",
        "affida a dei sottoagenti la ricerca",
        "usa 3 agenti in parallelo",
        "use agents to research three topics",
        "Split the work between subagents",
        "spawn two sub-agents for this",
        "USA GLI AGENTI",
    ],
)
def test_a_request_for_agents_is_recognised(text):
    assert asks_for_subagents(text)


@pytest.mark.parametrize(
    "text",
    [
        "scrivi una mail all'agente immobiliare",
        "chiama l'agente di viaggio",
        "con l'agente immobiliare fissa un appuntamento",
        "cosa è un agente AI?",
        "non usare agenti, fallo tu",
        "fallo senza sotto-agenti",
        "do it without agents",
        "what is an agent",
        "metti in agenda la riunione",
        "contatta l'agenzia",
        "write to my travel agent",
        "use the user agent string",
        "",
    ],
)
def test_other_uses_of_the_word_are_not_a_request(text):
    assert not asks_for_subagents(text)


def test_delegation_is_added_to_the_tools_only_when_asked():
    registered = ["note", "delegate_task", "web"]
    assert with_delegation(["note"], registered, requested=True) == ["note", "delegate_task"]
    assert with_delegation(["note"], registered, requested=False) == ["note"]
    # None means every tool already.
    assert with_delegation(None, registered, requested=True) is None
    # Not registered (the skill is off): nothing to add.
    assert with_delegation(["note"], ["note"], requested=True) == ["note"]
    assert with_delegation(["delegate_task"], registered, requested=True) == ["delegate_task"]


@pytest.mark.parametrize(
    "context,usage,max_subagents,reason",
    [
        ({}, {}, 3, None),
        ({"subagents_requested": True}, {"subagents": 1}, 3, None),
        ({"subagents_requested": True}, {}, 0, "off"),
        ({"subagents_requested": True, "tools_used": ["delegate_task"]}, {}, 3, "refused"),
        ({"subagents_requested": True, "tools_used": ["note"]}, {"subagents": 0}, 3, "not_used"),
    ],
)
def test_the_reason_no_subagent_ran(context, usage, max_subagents, reason):
    assert missing_delegation_reason(context, usage, max_subagents=max_subagents) == reason


def test_the_notice_is_in_the_interface_language():
    context = {"subagents_requested": True}
    italian = with_delegation_notice("Fatto.", context, {}, max_subagents=0, language="it")
    assert italian.startswith("Fatto.\n\n_Non ho usato sotto-agenti: la delega è spenta")
    english = with_delegation_notice("Done.  ", context, {}, max_subagents=3, language="en")
    assert english == (
        "Done.\n\n_I did not use subagents, although you asked for them: I did the work "
        "myself. Try again asking to split the task into parts._"
    )
    # A generated language gets the English line.
    assert "I did not use subagents" in with_delegation_notice("x", context, {}, max_subagents=3, language="fr")
    assert with_delegation_notice("Done.", {}, {}, max_subagents=3, language="en") == "Done."


def test_the_spoken_line_joins_paragraphs_with_one_full_stop():
    from app.agents.command.speech import clean_text_for_speech

    spoken = clean_text_for_speech("Done.\n\n_I did not use subagents._")
    assert spoken == "Done. I did not use subagents."
    assert clean_text_for_speech("First line\nSecond line") == "First line. Second line"
    assert clean_text_for_speech("Steps:\n\nopen it") == "Steps: open it"


# A RUN ASKED TO DELEGATE


@pytest.fixture
def skills(agent_infrastructure) -> None:
    agent_infrastructure.use_skills(OrchestrationSkill(), NoteSkill())


@pytest.fixture(autouse=True)
def standard_run(monkeypatch):
    monkeypatch.setattr(
        runtime_module.ResourceManager, "allocate", classmethod(lambda cls, description: PROFILES[TaskClass.STANDARD])
    )
    monkeypatch.setenv("AEHUB_RUN_MAX_COST", "100")
    monkeypatch.setenv("AEHUB_MONTHLY_BUDGET", "1000")
    monkeypatch.setenv("AEHUB_UI_LANGUAGE", "it")
    yield
    run_registry.resume()
    for live in run_registry.active():
        run_registry.unregister(live.run_id)


@pytest.fixture
def admin() -> Principal:
    return Principal(id="admin-agents", role=RoleEnum.ADMIN, workspace_id=WORKSPACE_ID)


def _instructions(request: Dict[str, Any]) -> str:
    return json.dumps(request.get("instructions") or request.get("input"), ensure_ascii=False)


async def test_asked_for_agents_it_delegates_and_says_nothing_more(skills, admin, fake_model):
    engine = scripted_engine(
        fake_model,
        [
            fake_model.function_call("call_d", "delegate_task", {"task": "Riassumi le note."}),
            fake_model.text("Tre note sul giardino."),
            fake_model.text("Le note parlano del giardino."),
        ],
        [fake_model.accept(), fake_model.accept()],
    )

    result = await engine.run(session_id=SESSION_ID, task="Usa gli agenti per riassumere le note.", principal=admin)

    first = engine.model_requests[0]
    assert "delegate_task" in tool_names(first)
    assert "explicitly asked you to use subagents" in _instructions(first)
    # The subagent is not told to delegate: it cannot.
    assert "explicitly asked you to use subagents" not in _instructions(engine.model_requests[1])
    assert result.result == "Le note parlano del giardino."


async def test_asked_for_agents_and_none_ran_the_answer_says_so(skills, admin, fake_model):
    engine = scripted_engine(fake_model, [fake_model.text("Le note parlano del giardino.")], [fake_model.accept()])

    result = await engine.run(session_id=SESSION_ID, task="Usa gli agenti per riassumere le note.", principal=admin)

    answer = result.result
    assert answer.startswith("Le note parlano del giardino.")
    assert "Non ho usato sotto-agenti, anche se li avevi chiesti" in answer


async def test_asked_for_agents_with_delegation_off_the_answer_says_why(skills, admin, fake_model, monkeypatch):
    monkeypatch.setenv("AEHUB_RUN_MAX_SUBAGENTS", "0")
    engine = scripted_engine(fake_model, [fake_model.text("Fatto da me.")], [fake_model.accept()])

    result = await engine.run(session_id=SESSION_ID, task="Usa gli agenti per riassumere le note.", principal=admin)

    # Off is off: the tool stays hidden even when asked for.
    assert "delegate_task" not in tool_names(engine.model_requests[0])
    assert "la delega è spenta nelle impostazioni" in result.result


async def test_a_request_without_agents_is_left_as_it_was(skills, admin, fake_model):
    engine = scripted_engine(fake_model, [fake_model.text("Le note parlano del giardino.")], [fake_model.accept()])

    result = await engine.run(session_id=SESSION_ID, task="Riassumi le note.", principal=admin)

    assert "explicitly asked you to use subagents" not in _instructions(engine.model_requests[0])
    assert result.result == "Le note parlano del giardino."
    assert WORKER_INSTRUCTION not in result.result
