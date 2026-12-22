"""
@file backend/app/agent_engine/chat.py
@description Chat mode: one model call, no tools, no Critic (architecture plan, PR 6).

A command in Chat is answered by a single call of the role's chain (or the
model chosen in the Nucleo), with the same memory the agents read
(preferences, the conversation's recent turns, what the request recalls).
The turn is saved as a completed run, so the conversation, the Runs page,
the usage and the agents' memory of the conversation all have it.

When the request needs the agents, Aurora asks first instead of answering:

1. before the call, by free rules (complexity()): the owner asks for agents,
   the text is very long, it lists several steps, or it names an action only
   a tool can do (send an email, search the web, write a file, run code);
2. during the call, by the model itself: in Chat it sees one tool only,
   serve_agente(motivo), and calls it when it cannot answer without acting.

The proposal waits two minutes in that conversation (proposal_for()):
"sì" runs that one request with the agents, "no" answers it in Chat without
proposing again, anything else drops it.
"""

from __future__ import annotations

import asyncio
import re
import time
import uuid
from dataclasses import dataclass, field
from threading import Lock
from typing import Any, Dict, List, Optional, Tuple

from app.agent_engine.command import Command
from app.agent_engine.delegation_request import asks_for_subagents

PROPOSAL_TTL_SECONDS = 120.0
MAX_PROPOSALS = 64
LONG_REQUEST_CHARS = 1500
PROPOSE_TOOL = "serve_agente"

CHAT_SYSTEM_PROMPT = (
    "You are Aurora, the owner's assistant in ÆHub. Answer the request directly, in the language it is "
    "written in, from what you know and the context given. You have no tools and you cannot act: you "
    f"cannot send messages, read or write files, browse the web or control the computer. When the request "
    f"cannot be answered well without doing one of those, or needs several steps of work, call {PROPOSE_TOOL} "
    "with a short reason instead of answering, and write nothing else."
)
PROPOSAL_SCHEMA: Dict[str, Any] = {
    "name": PROPOSE_TOOL,
    "description": "Ask the owner to switch this request to the agents, which can use tools and work in steps.",
    "parameters": {
        "type": "object",
        "properties": {"motivo": {"type": "string", "description": "Why the agents are needed, in a few words."}},
        "required": ["motivo"],
        "additionalProperties": False,
    },
}

# What only a tool can do: the request names the action itself.
_ACTIONS = re.compile(
    r"\b(?:(?:manda|invia|scrivi|rispondi a)\w*\s+(?:una?\s+|l[ae']\s*)?(?:e-?mail|mail|messaggio)"
    r"|send\s+(?:an?\s+|the\s+)?(?:e-?mail|mail|message)|reply\s+to\s+(?:the\s+)?(?:e-?mail|mail)"
    r"|cerca\w*\s+(?:sul|su|in|nel)\s+(?:web|internet|google|rete)|search\s+(?:the\s+)?(?:web|internet|online)"
    r"|(?:crea|scrivi|salva|modifica)\w*\s+(?:un\s+|il\s+|questo\s+)?file|(?:create|write|save|edit)\s+(?:a\s+|the\s+)?file"
    r"|(?:esegui|lancia)\s+(?:lo\s+|il\s+|uno\s+|un\s+)?(?:script|codice|comando)|run\s+(?:the\s+|this\s+|a\s+)?(?:script|code|command)"
    r"|nei\s+miei\s+documenti|in\s+my\s+documents|(?:nel|sul)\s+(?:mio\s+)?calendario|(?:in|on)\s+my\s+calendar)",
    re.IGNORECASE,
)
_STEP_WORDS = re.compile(r"\b(?:poi|dopo(?:\s+di\s+che)?|infine|quindi|then|after\s+that|afterwards|finally)\b", re.I)
_LIST_ITEM = re.compile(r"^\s*(?:\d+[.)]|[-*•])\s+\S", re.MULTILINE)

REASONS: Dict[str, Dict[str, str]] = {
    "it": {
        "subagents": "hai chiesto gli agenti",
        "long": "è una richiesta lunga",
        "steps": "ha più passi",
        "action": "serve fare qualcosa, non solo rispondere",
    },
    "en": {
        "subagents": "you asked for the agents",
        "long": "it is a long request",
        "steps": "it has several steps",
        "action": "it needs something done, not only an answer",
    },
}
QUESTION = {
    "it": "Per questa richiesta servono gli agenti: {reason}. Li attivo solo per questa? Rispondi sì o no.",
    "en": "This request needs the agents: {reason}. Shall I use them for this one only? Answer yes or no.",
}
YES = frozenset({"si", "sì", "yes", "ok", "okay", "certo", "vai", "usa gli agenti", "use the agents", "sure", "go"})
NO = frozenset({"no", "nope", "rispondi subito", "rispondi tu", "answer now", "just answer", "no grazie", "no thanks"})


def complexity(text: str) -> Optional[str]:
    """The reason (a key of REASONS) this request needs the agents, by free rules; None for Chat."""
    if asks_for_subagents(text):
        return "subagents"
    if len(text) >= LONG_REQUEST_CHARS:
        return "long"
    if len(_LIST_ITEM.findall(text)) >= 2 or len(_STEP_WORDS.findall(text)) >= 2:
        return "steps"
    if _ACTIONS.search(text):
        return "action"
    return None


def said(reason: str, language: str) -> str:
    """A reason in words: one of REASONS by its key, else the model's own words."""
    return REASONS[language].get(reason, reason.strip().rstrip("."))


def question(reason: str, language: str) -> str:
    """What Aurora asks, with the reason in words."""
    return QUESTION[language].format(reason=said(reason, language))


# THE PROPOSAL THAT WAITS FOR "SÌ"


@dataclass(frozen=True)
class Proposal:
    """A request Aurora proposed to give the agents, waiting for the owner's answer."""

    text: str
    role: Optional[str]
    language: str
    attachments: Optional[List[Any]] = None
    at: float = field(default_factory=lambda: time.monotonic())


_PROPOSALS: Dict[Tuple[str, str], Proposal] = {}
_LOCK = Lock()


def _key(principal: Any, session_id: str) -> Tuple[str, str]:
    return str(getattr(principal, "id", "") or ""), session_id


def propose(principal: Any, session_id: str, proposal: Proposal) -> None:
    now = time.monotonic()
    with _LOCK:
        for key in [key for key, item in _PROPOSALS.items() if now - item.at > PROPOSAL_TTL_SECONDS]:
            del _PROPOSALS[key]
        if len(_PROPOSALS) >= MAX_PROPOSALS:
            del _PROPOSALS[min(_PROPOSALS, key=lambda key: _PROPOSALS[key].at)]
        _PROPOSALS[_key(principal, session_id)] = proposal


def take_proposal(principal: Any, session_id: str) -> Optional[Proposal]:
    """The proposal waiting in this conversation, removed; None when there is none or it expired."""
    with _LOCK:
        proposal = _PROPOSALS.pop(_key(principal, session_id), None)
    if proposal is None or time.monotonic() - proposal.at > PROPOSAL_TTL_SECONDS:
        return None
    return proposal


def answer_to(text: str) -> Optional[bool]:
    """True for yes, False for no, None for anything else."""
    said = re.sub(r"[^\w' ]+", " ", text.lower()).strip()
    said = re.sub(r"\s+", " ", said)
    if said in YES:
        return True
    if said in NO:
        return False
    return None


# THE CALL


@dataclass(frozen=True)
class ChatReply:
    """A Chat turn: the answer and its run, or the reason the model asked for the agents."""

    text: str = ""
    run_id: Optional[str] = None
    proposal: Optional[str] = None


async def answer(command: Command, engine: Any, *, may_propose: bool = True) -> ChatReply:
    """
    One call of the model for this command. may_propose False: the owner
    said no to the agents, so the model is not offered serve_agente.
    """
    from app.agent_engine.context import ContextManager
    from app.agent_engine.control import RunLimits
    from app.agent_engine.routing import triage_role
    from app.agent_engine.runtime import AgentRuntime
    from app.agent_engine.state.manager import AgentStateManager
    from app.contracts.models import AgentRun, AgentRunStatus
    from app.core.guardrails import InputGuardrail

    principal = command.principal
    text = InputGuardrail.validate(command.text)
    worker = engine.worker_for(text, command.role, command.model)
    provider = worker.model_provider
    role = triage_role(text, command.role).value  # the role worker_for picked
    run_id = command.run_id or f"chat_{uuid.uuid4().hex}"
    task: Dict[str, Any] = {"description": text, "input_channel": command.input_channel, "mode": "chat"}
    if command.attachments:
        task["attachments"] = list(command.attachments)
    run = AgentRun(
        run_id=run_id,
        session_id=command.session_id,
        workspace_id=principal.workspace_id,
        principal_id=principal.id,
        role=role,
        status=AgentRunStatus.RUNNING,
    )

    limits = RunLimits.from_env()
    stop = AgentRuntime._check_spend(run, principal.id, limits)
    if stop is not None:
        raise stop

    preferences, recalled = await AgentRuntime._recall(principal.workspace_id, principal.id, text, command.session_id)
    context, _ = ContextManager().build(
        {"task": task, "preferences": preferences, "recalled": recalled, "observations": []}, CHAT_SYSTEM_PROMPT
    )
    context.update(
        system_prompt=CHAT_SYSTEM_PROMPT, tools=[PROPOSAL_SCHEMA] if may_propose else [], run_id=run_id, model_role=role
    )
    result = await provider.generate(context)
    engine.runtime._record_usage(run, result.get("usage"), role, principal.id, limits)

    for proposal in result.get("tool_proposals") or []:
        if may_propose and getattr(proposal, "tool_name", "") == PROPOSE_TOOL:
            reason = str((getattr(proposal, "arguments", None) or {}).get("motivo") or "").strip()[:200]
            return ChatReply(proposal=reason or "action")

    reply = str(result.get("output") or "").strip()
    trusted = not command.attachments and all(item.get("trusted", False) for item in recalled)
    run.status = AgentRunStatus.COMPLETED
    run.result = reply
    run.current_state = {
        "worker_context": {"task": task, "worker_model": result.get("provider") or provider.model_name}
    }
    await asyncio.to_thread(AgentStateManager.save_agent_run, run)
    await AgentRuntime._index_episode(
        principal.workspace_id, principal.id, command.session_id, run_id, text, reply, trusted
    )
    return ChatReply(text=reply, run_id=run_id)


__all__ = [
    "CHAT_SYSTEM_PROMPT",
    "PROPOSE_TOOL",
    "ChatReply",
    "Proposal",
    "answer",
    "answer_to",
    "complexity",
    "propose",
    "question",
    "take_proposal",
]
