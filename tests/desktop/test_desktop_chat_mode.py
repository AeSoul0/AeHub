"""
@file tests/desktop/test_desktop_chat_mode.py
@description PR 6 of the architecture plan: Chat mode, one model call, and
the proposal to use the agents, on the system the app runs on.

Where that goes wrong:

- a plain question sent to the engine (a run, the tool index, the Critic)
  when Chat was chosen, or a Chat answer that leaves no run, so the
  conversation and the agents' memory forget it after a restart;
- the model in Chat offered tools it could call, or asked to propose the
  agents again after the owner said no;
- a request that needs the agents answered badly in Chat instead of asked
  about first: asked for agents, very long, several steps, an action only a
  tool can do (an email, the web, a file, the documents); and the opposite,
  a question proposed to the agents because of one word ("perché", a path
  like C:\\Users\\Renée\\file.txt);
- the "sì" lost: it runs the proposed request with the agents (that one
  only, with its attachments), "no" answers it in Chat, anything else drops
  the proposal; another conversation's "sì" or one after two minutes does
  nothing;
- the budget: a Chat call over the month's budget is refused like a run's,
  and its cost is counted;
- the mode from the Nucleo: "chat" and "agent", empty is agent, anything
  else is refused; slash and instant commands stay before both modes.

Needs no PostgreSQL and no model: the engine and the model are fakes.
"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any, Dict, List
from unittest.mock import AsyncMock

import pytest
from fastapi import HTTPException

from app.agent_engine import chat
from app.agent_engine.command import Command, EngineResult
from app.agents import orchestrator
from app.agents.command import respond, speech
from app.agents.command.channels import _mode
from app.contracts.models import ToolProposal
from app.core.security import Principal, RoleEnum

OWNER = Principal(id="owner-chat", role=RoleEnum.ADMIN, workspace_id="workspace-chat")
SESSION = "owner-chat~conversazione"


class _Model:
    """A model that answers with the text or tool call it was given, and keeps what it was asked."""

    def __init__(self) -> None:
        self.contexts: List[Dict[str, Any]] = []
        self.output = "Il cielo è blu per la diffusione di Rayleigh."
        self.calls: List[ToolProposal] = []
        self.model_name = "fake-model"

    async def generate(self, context: Dict[str, Any]) -> Dict[str, Any]:
        self.contexts.append(context)
        return {
            "output": self.output,
            "tool_proposals": list(self.calls),
            "usage": {"model": "fake-model", "total_tokens": 12, "cost": 0.001},
            "provider": "local:fake-model",
        }


class _Engine:
    def __init__(self) -> None:
        self.model = _Model()
        self.commands: List[Command] = []
        self.usage: List[Any] = []
        self.runtime = SimpleNamespace(
            _record_usage=lambda run, usage, role, principal, limits: self.usage.append((role, usage))
        )

    def worker_for(self, task: str, role: Any = None, model: Any = None) -> Any:
        return SimpleNamespace(model_provider=self.model)

    async def execute(self, command: Command) -> EngineResult:
        self.commands.append(command)
        return EngineResult("Fatto dagli agenti.", "run-agent")


@pytest.fixture
def engine(monkeypatch: pytest.MonkeyPatch) -> _Engine:
    from app.agent_engine.runtime import AgentRuntime
    from app.agent_engine.state.manager import AgentStateManager

    fake = _Engine()
    saved: List[Any] = []
    fake.saved = saved  # type: ignore[attr-defined]
    monkeypatch.setattr(respond, "get_agent_engine", AsyncMock(return_value=fake))
    monkeypatch.setattr(respond, "_announce_class", AsyncMock())
    monkeypatch.setattr(respond.event_bus, "publish", AsyncMock())
    monkeypatch.setattr(speech, "speak", AsyncMock(return_value=("", "")))
    monkeypatch.setattr(respond, "_decision_reply", AsyncMock(return_value=None))
    monkeypatch.setattr(respond, "_instant_reply", AsyncMock(return_value=None))
    monkeypatch.setattr("app.core.interface.interface_language", lambda: "it")
    monkeypatch.setattr(
        AgentRuntime, "_recall", AsyncMock(return_value=([], [{"kind": "episode", "content": "x", "trusted": True}]))
    )
    monkeypatch.setattr(AgentRuntime, "_index_episode", AsyncMock())
    monkeypatch.setattr(AgentRuntime, "_check_spend", staticmethod(lambda run, principal_id, limits: None))
    monkeypatch.setattr(AgentStateManager, "save_agent_run", classmethod(lambda cls, run: saved.append(run)))
    chat._PROPOSALS.clear()
    return fake


async def _ask(text: str, mode: str = "chat", **options: Any) -> Dict[str, Any]:
    token = _mode.set(mode)
    try:
        return await respond.generate_ai_response(
            text, "", "", options.pop("session", SESSION), OWNER, output="text", **options
        )
    finally:
        _mode.reset(token)


# WHEN THE AGENTS ARE NEEDED


@pytest.mark.parametrize(
    "text, reason",
    [
        ("Usa gli agenti per confrontare i tre preventivi", "subagents"),
        ("use subagents to review the repo", "subagents"),
        ("x " * 800, "long"),
        ("1. scarica il report\n2. riassumilo\n3. mandamelo", "steps"),
        ("prima leggi la pagina, poi fai una tabella e infine scrivi le conclusioni", "steps"),
        ("manda una mail a Marco con gli orari", "action"),
        ("Send an email to Zoë about Friday", "action"),
        ("cerca sul web il meteo di Lisbona", "action"),
        ("scrivi un file con la lista della spesa", "action"),
        ("cosa c'è nei miei documenti sul mutuo?", "action"),
        ("run the script in the Downloads folder", "action"),
    ],
)
def test_requests_that_need_the_agents(text, reason):
    assert chat.complexity(text) == reason


@pytest.mark.parametrize(
    "text",
    [
        "perché il cielo è blu?",
        "cos'è un modulo Python?",
        "spiegami il refactoring in due righe",
        "C:\\Users\\Renée\\Documenti\\file.txt cos'è un file txt?",
        "/home/renée/Scaricati: come si chiama questa cartella in inglese?",
        "traduci in inglese: poi ci vediamo",
        "come si chiude una finestra su Fedora?",
    ],
)
def test_plain_questions_stay_in_chat(text):
    assert chat.complexity(text) is None


@pytest.mark.parametrize(
    "said, meant",
    [
        ("sì", True),
        ("Sì!", True),
        ("si", True),
        ("OK", True),
        ("usa gli agenti", True),
        ("yes.", True),
        ("no", False),
        ("No.", False),
        ("no grazie", False),
        ("rispondi subito", False),
        ("che ore sono?", None),
        ("sì, ma prima dimmi l'ora", None),
    ],
)
def test_yes_and_no(said, meant):
    assert chat.answer_to(said) is meant


def test_a_proposal_waits_two_minutes_in_its_conversation(monkeypatch):
    chat._PROPOSALS.clear()
    now = [1000.0]
    monkeypatch.setattr(chat.time, "monotonic", lambda: now[0])
    chat.propose(OWNER, SESSION, chat.Proposal("manda una mail", None, "it"))
    assert chat.take_proposal(OWNER, "owner-chat~altra") is None
    now[0] += chat.PROPOSAL_TTL_SECONDS + 1
    assert chat.take_proposal(OWNER, SESSION) is None
    chat.propose(OWNER, SESSION, chat.Proposal("manda una mail", None, "it"))
    assert chat.take_proposal(OWNER, SESSION).text == "manda una mail"
    assert chat.take_proposal(OWNER, SESSION) is None


# ONE CALL


async def test_a_question_is_one_call_and_a_saved_turn(engine):
    reply = await _ask("perché il cielo è blu?")

    assert reply["transcription"] == "Il cielo è blu per la diffusione di Rayleigh."
    assert reply["run_id"].startswith("chat_") and "agent_proposal" not in reply
    assert engine.commands == []
    [context] = engine.model.contexts
    assert context["system_prompt"] == chat.CHAT_SYSTEM_PROMPT
    assert [tool["name"] for tool in context["tools"]] == [chat.PROPOSE_TOOL]
    assert context["task"]["mode"] == "chat" and context["context_blocks"]  # the recalled memory is there
    [run] = engine.saved
    assert (run.status.value, run.result, run.session_id) == ("completed", reply["transcription"], SESSION)
    assert run.current_state["worker_context"]["task"]["description"] == "perché il cielo è blu?"
    assert engine.usage and engine.usage[0][1]["cost"] == 0.001


async def test_the_rules_ask_before_spending(engine):
    reply = await _ask("manda una mail a Marco con gli orari")

    assert reply["agent_proposal"] == "serve fare qualcosa, non solo rispondere"
    assert reply["transcription"].startswith("Per questa richiesta servono gli agenti: serve fare qualcosa")
    assert engine.model.contexts == [] and engine.commands == [] and engine.saved == []


async def test_the_model_asks_for_the_agents(engine):
    engine.model.calls = [
        ToolProposal(
            tool_call_id="c1", tool_name=chat.PROPOSE_TOOL, arguments={"motivo": "devo leggere il sito"}, run_id="r"
        )
    ]
    reply = await _ask("com'è il menu del ristorante Da Renée stasera?")

    assert reply["agent_proposal"] == "devo leggere il sito"
    assert "devo leggere il sito" in reply["transcription"]
    assert engine.saved == []


async def test_a_tool_the_model_invents_is_never_run(engine):
    engine.model.calls = [ToolProposal(tool_call_id="c1", tool_name="send_email", arguments={"to": "x"}, run_id="r")]
    reply = await _ask("ciao")
    assert reply["transcription"] == engine.model.output and engine.commands == []


async def test_yes_runs_that_request_with_the_agents(engine):
    attachment = {"name": "preventivo.pdf", "kind": "document", "text": "1.200 €"}
    proposed = await _ask("manda una mail a Marco con il preventivo", attachments=[attachment])
    assert proposed["agent_proposal"] == "serve fare qualcosa, non solo rispondere"

    reply = await _ask("sì")
    assert reply["transcription"] == "Fatto dagli agenti."
    [command] = engine.commands
    assert command.text == "manda una mail a Marco con il preventivo"
    assert command.attachments == [attachment]
    # That request only: the next one is Chat again.
    await _ask("grazie, e che ore sono a Tokyo?")
    assert len(engine.commands) == 1 and len(engine.model.contexts) == 1


async def test_no_answers_in_chat_without_proposing_again(engine):
    await _ask("manda una mail a Marco")
    reply = await _ask("no")

    assert reply["transcription"] == engine.model.output and engine.commands == []
    [context] = engine.model.contexts
    assert context["tools"] == [] and context["task"]["description"] == "manda una mail a Marco"


async def test_another_sentence_or_conversation_drops_the_proposal(engine):
    await _ask("manda una mail a Marco")
    await _ask("sì", session="owner-chat~altra")
    assert engine.commands == []
    await _ask("lascia perdere, dimmi una barzelletta")
    await _ask("sì")
    assert engine.commands == []


async def test_a_spent_budget_stops_chat_too(engine, monkeypatch):
    from app.agent_engine.runtime import AgentRuntime
    from app.contracts.errors import BudgetExceededError

    monkeypatch.setattr(
        AgentRuntime,
        "_check_spend",
        staticmethod(lambda run, principal_id, limits: BudgetExceededError("Monthly budget exhausted.")),
    )
    with pytest.raises(BudgetExceededError):
        await _ask("ciao")
    assert engine.model.contexts == []


async def test_voice_in_chat(engine):
    reply = await _ask("che giorno è oggi?", input_channel="voice")
    assert reply["transcription"] == engine.model.output and engine.commands == []


async def test_agent_mode_is_the_engine_as_before(engine):
    reply = await _ask("perché il cielo è blu?", mode="agent")
    assert reply["transcription"] == "Fatto dagli agenti." and engine.model.contexts == []


async def test_slash_and_instant_commands_come_before_chat(engine, monkeypatch):
    monkeypatch.setattr(
        respond,
        "_instant_reply",
        AsyncMock(return_value={"transcription": "Apro Spotify.", "audio_base64": "", "audio_mime": ""}),
    )
    reply = await _ask("apri Spotify")
    assert reply["transcription"] == "Apro Spotify." and engine.model.contexts == []


# THE MODE FROM THE NUCLEO


@pytest.mark.parametrize(
    "raw, mode", [("chat", "chat"), ("CHAT ", "chat"), ("agent", "agent"), ("", "agent"), (None, "agent")]
)
def test_the_mode_field(raw, mode):
    assert orchestrator._checked_mode(raw) == mode


def test_an_unknown_mode_is_refused():
    with pytest.raises(HTTPException) as refused:
        orchestrator._checked_mode("autopilot")
    assert refused.value.status_code == 422


def test_the_default_is_agent_until_the_nucleo_sends_it():
    assert asyncio.run(asyncio.sleep(0, result=_mode.get())) == "agent"
