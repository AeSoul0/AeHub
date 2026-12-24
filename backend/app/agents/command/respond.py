"""
@file backend/app/agents/command/respond.py
@description generate_ai_response: one command of the Nucleo delegated to
the native Aurora runtime, with its way of answering (live or full, voice
or text), its shortcuts before the engine and the reply built from the
run's last message.
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from typing import Any, Awaitable, Callable, Optional
from uuid import uuid4

from app.agent_engine.application import get_agent_engine
from app.agent_engine.command import Command
from app.agent_engine.timings import current_timing, timing_command
from app.agents.command.channels import (
    DELIVERIES,
    INPUT_CHANNELS,
    OUTPUTS,
    _command,
    _live,
    _mode,
    _model,
    command_id_of,
)
from app.agents.command.live import (
    STILL_WORKING,
    _answer_timeout,
    _clock_out,
    _follow,
    _publish_outcome,
    _publish_reply,
)
from app.agents.command.retry import recovery_command, retry_latest, saved_role
from app.agents.command.shortcuts import (
    _announce_class,
    _decision_reply,
    _instant_reply,
    _parked_question,
    _slash_reply,
    _stopped_note,
)
from app.agents.command.speech import _voice, clean_text_for_speech
from app.contracts.attachments import Attachment
from app.contracts.recovery import RecoveryContext
from app.core.event_bus import event_bus

logger = logging.getLogger(__name__)


async def generate_ai_response(
    user_intent: str | list[Any],
    system_prompt: str,
    ui_context: str,
    session_id: str,
    principal: Optional[Any] = None,
    input_channel: str = "text",
    role: Optional[str] = None,
    *,
    delivery: str = "full",
    command_id: str = "",
    output: str = "voice",
    attachments: list[Attachment] | None = None,
) -> dict[str, Any]:
    """
    See _generate_ai_response; "live" delivery opens the draft and leaves
    the voice to the Nucleo. command_id is the page's id of a live command:
    its drafts and its end carry it. output "text" (the voice is off,
    ADR-087) answers in writing only: the whole answer, formatted, no
    spoken version and no audio.

    A live command still running after AEHUB_ANSWER_TIMEOUT_SECONDS is not
    stopped (Z1): the reply is STILL_WORKING and the answer follows as an
    event, also when the request itself is cut. The run's own time limit
    still applies.
    """
    if delivery not in DELIVERIES:
        raise ValueError(f"Unknown delivery '{delivery}'.")
    if output not in OUTPUTS:
        raise ValueError(f"Unknown output '{output}'.")
    from app.agent_engine.reply.spoken import replying

    with replying(output == "voice"):
        reply = await _respond(
            user_intent,
            system_prompt,
            ui_context,
            session_id,
            principal,
            input_channel,
            role,
            delivery=delivery,
            command_id=command_id,
            attachments=attachments,
        )
    if output == "text":
        # Written only, whatever answered it: the Nucleo says nothing (ADR-087).
        reply["written"] = True
    return reply


async def _respond(
    user_intent: str | list[Any],
    system_prompt: str,
    ui_context: str,
    session_id: str,
    principal: Optional[Any],
    input_channel: str,
    role: Optional[str],
    *,
    delivery: str,
    command_id: str,
    attachments: list[Attachment] | None,
) -> dict[str, Any]:
    """generate_ai_response, once its way of answering is set."""
    # What the background follower needs to publish the answer later.
    args = (user_intent, system_prompt, ui_context, session_id)
    kwargs = {"principal": principal, "input_channel": input_channel, "role": role}
    live = delivery == "live"
    token = _live.set(live)
    command_token = _command.set(command_id_of(command_id) if live else "")
    try:
        # The command's clock (Z1): the run keeps it, also in the background.
        with timing_command() as timing:
            work = asyncio.ensure_future(
                _generate_ai_response(
                    user_intent,
                    session_id,
                    principal=principal,
                    input_channel=input_channel,
                    role=role,
                    delivery=delivery,
                    **({"attachments": attachments} if attachments else {}),
                )
            )
        work.add_done_callback(lambda done: _clock_out(timing, done))
        try:
            done, _ = await asyncio.wait({work}, timeout=_answer_timeout() if live else None)
        except asyncio.CancelledError:
            # The request went away (the page closed, a proxy cut it).
            if live:
                _follow(work, args, kwargs)
            else:
                work.cancel()
            raise

        if not done:
            _follow(work, args, kwargs)
            return dict(STILL_WORKING)

        try:
            reply = work.result()
        except Exception as exc:
            if live:
                await _publish_outcome(args, kwargs, "answer.failed", {"detail": str(exc)})
            raise
        if live:
            await _publish_reply(args, kwargs, reply)
        return reply
    finally:
        _live.reset(token)
        _command.reset(command_token)


@dataclass
class _Incoming:
    """One command on its way through the handlers: a handler may rewrite its text ("/cerca x")."""

    text: str
    typed: bool  # plain text, not a list of parts
    session_id: str
    principal: Any
    input_channel: str
    role: Optional[str]
    delivery: str
    attachments: list[Attachment] | None


async def _recovery(incoming: _Incoming) -> Optional[dict[str, Any]]:
    """ "riprova" or "analizza" the last failed run: it starts again, or says why it cannot."""
    command = recovery_command(incoming.text) if incoming.typed else None
    if command is None:
        return None
    from app.agent_engine.reply.spoken import reply_by_voice

    language, mode = command
    async with retry_latest(incoming.principal, language, mode) as retry:
        if isinstance(retry, str):
            audio, mime = await _voice(retry)
            return {"transcription": retry, "audio_base64": audio, "audio_mime": mime, "written": not reply_by_voice()}
        attachments = incoming.attachments or (None if mode == "analyze" else retry.attachments)
        evidence = f"Original task: {(retry.description or '')[:400]}\n{retry.evidence}"
        return await _execute_intent(
            incoming.text if mode == "analyze" else retry.description or "",
            retry.session_id,
            incoming.principal,
            incoming.input_channel,
            incoming.role or saved_role(retry),
            incoming.delivery,
            retry_of=retry.run_id,
            attachments=attachments,
            recovery={"mode": mode, "evidence": evidence},
        )


async def _slash(incoming: _Incoming) -> Optional[dict[str, Any]]:
    """ADR-113: "/timer 10" runs at once, with no model; "/cerca ..." becomes the engine's task."""
    if not incoming.typed:
        return None
    answer, prompt = await _slash_reply(incoming.text, incoming.principal, incoming.session_id, incoming.input_channel)
    if answer is not None:
        _classify("instant")
        return answer
    if prompt is not None:
        incoming.text = prompt
    return None


async def _decision(incoming: _Incoming) -> Optional[dict[str, Any]]:
    """ADR-037: while an approval waits, "sì" or "no" decides it at once."""
    if not incoming.typed or incoming.attachments:
        return None
    decided = await _decision_reply(incoming.text, incoming.principal, incoming.session_id, incoming.input_channel)
    if decided is not None:
        # It resumes work already started: out of the medians (Z1).
        timing = current_timing()
        if timing is not None:
            timing.counted = False
    return decided


async def _instant(incoming: _Incoming) -> Optional[dict[str, Any]]:
    """V1 (ADR-035): "apri Spotify", "accendi la luce della cucina" run at once, without the engine."""
    if not incoming.typed or incoming.attachments:
        return None
    instant = await _instant_reply(incoming.text, incoming.principal, incoming.session_id, incoming.input_channel)
    if instant is not None:
        _classify("instant")
    return instant


async def _proposal_answer(incoming: _Incoming) -> Optional[dict[str, Any]]:
    """Chat proposed the agents (PR 6): "sì" runs that request with them, "no" answers it in Chat."""
    if not incoming.typed or incoming.attachments:
        return None
    from app.agent_engine import chat

    waiting = chat.take_proposal(incoming.principal, incoming.session_id)
    said = chat.answer_to(incoming.text) if waiting is not None else None
    if waiting is None or said is None:
        return None
    incoming.text, incoming.role, incoming.attachments = waiting.text, waiting.role, waiting.attachments
    if said:
        _classify("agent")
        return await _execute_intent(
            waiting.text,
            incoming.session_id,
            incoming.principal,
            incoming.input_channel,
            waiting.role,
            incoming.delivery,
            attachments=waiting.attachments,
        )
    return await _chat(incoming, may_propose=False)


async def _chat(incoming: _Incoming, *, may_propose: bool = True) -> dict[str, Any]:
    """
    Chat mode (PR 6): one model call. A request that needs the agents is
    answered with the question instead, and waits for "sì" or "no".
    """
    from app.agent_engine import chat
    from app.agent_engine.reply.streaming import DraftStream, streaming_answer
    from app.core.interface import interface_language

    language = interface_language()
    reason = chat.complexity(incoming.text) if may_propose else None
    reply = chat.ChatReply(proposal=reason)
    draft = None
    if reason is None:
        command = Command(
            text=incoming.text,
            session_id=incoming.session_id,
            principal=incoming.principal,
            input_channel="voice" if incoming.input_channel == "voice" else "text",
            role=incoming.role,
            model=_model.get() or None,
            attachments=incoming.attachments or None,
        )
        draft = (
            DraftStream(incoming.session_id, getattr(incoming.principal, "workspace_id", "") or "", _command.get())
            if incoming.delivery == "live"
            else None
        )
        with streaming_answer(draft):
            reply = await chat.answer(command, await get_agent_engine(), may_propose=may_propose)
    if reply.proposal is not None:
        chat.propose(
            incoming.principal,
            incoming.session_id,
            chat.Proposal(incoming.text, incoming.role, language, incoming.attachments),
        )
        asked = chat.question(reply.proposal, language)
        audio, mime = await _voice(asked)
        return {
            "transcription": asked,
            "audio_base64": audio,
            "audio_mime": mime,
            "agent_proposal": chat.said(reply.proposal, language),
        }
    _classify("chat")
    return await _finish(reply.text, reply.run_id, draft)


def _classify(request_class: str) -> None:
    timing = current_timing()
    if timing is not None:
        timing.request_class = request_class


# Tried in this order; the first that answers ends the command, and what
# none of them answers goes to the engine.
HANDLERS: tuple[Callable[[_Incoming], Awaitable[Optional[dict[str, Any]]]], ...] = (
    _recovery,
    _slash,
    _decision,
    _proposal_answer,
    _instant,
)


async def _generate_ai_response(
    user_intent: str | list[Any],
    session_id: str,
    principal: Optional[Any] = None,
    input_channel: str = "text",
    role: Optional[str] = None,
    delivery: str = "full",
    attachments: list[Attachment] | None = None,
) -> dict[str, Any]:
    """
    One authenticated command: the first of HANDLERS that answers it, else
    the engine.

    delivery "live" (N1): a draft of the answer is published while the model
    writes, and the reply has no audio: the Nucleo speaks it sentence by
    sentence. "full": the reply carries the spoken answer, as before.

    input_channel is "voice" when the intent is a transcript (ADR-021).
    role is the worker role chosen for this command (F8); None lets triage
    pick.
    """
    if isinstance(user_intent, list):
        if not user_intent:
            raise ValueError("User intent cannot be empty.")
        first = user_intent[0]
        text = str(first.get("text", "")) if isinstance(first, dict) else str(first)
    else:
        text = str(user_intent)

    if not text.strip():
        raise ValueError("User intent cannot be empty.")

    if principal is None:
        raise ValueError("Missing principal. Execution denied.")

    if input_channel not in INPUT_CHANNELS:
        raise ValueError(f"Unknown input channel '{input_channel}'.")

    incoming = _Incoming(
        text, isinstance(user_intent, str), session_id, principal, input_channel, role, delivery, attachments
    )
    for handler in HANDLERS:
        reply = await handler(incoming)
        if reply is not None:
            return reply

    if _mode.get() == "chat":
        return await _chat(incoming)
    return await _execute_intent(
        incoming.text, session_id, principal, input_channel, role, delivery, attachments=attachments
    )


async def _execute_intent(
    intent_str: str,
    session_id: str,
    principal: Any,
    input_channel: str,
    role: Optional[str],
    delivery: str,
    *,
    retry_of: str | None = None,
    attachments: list[Attachment] | None = None,
    recovery: RecoveryContext | None = None,
) -> dict[str, Any]:
    await event_bus.publish(session_id, "log", (f"[System] Routing intent to A.U.R.O.R.A. Core: {intent_str[:30]}..."))

    await _announce_class(intent_str, role, session_id, principal)

    command = Command(
        text=intent_str,
        session_id=session_id,
        principal=principal,
        input_channel="voice" if input_channel == "voice" else "text",
        role=role,
        # The model chosen in the Nucleo (roadmap point 6), if any.
        model=_model.get() or None,
        attachments=attachments or None,
        retry_of=retry_of,
        recovery=recovery,
        run_id=str(uuid4()) if retry_of is not None else None,
    )

    from app.agent_engine.reply.spoken import collecting_spoken
    from app.agent_engine.reply.streaming import DraftStream, streaming_answer

    draft = (
        DraftStream(session_id, getattr(principal, "workspace_id", "") or "", _command.get())
        if delivery == "live"
        else None
    )

    from app.agent_engine.reply.steering import steering

    try:
        engine = await get_agent_engine()

        # A live command takes the messages written while it runs (roadmap point 5).
        async with steering(
            getattr(principal, "id", "") if draft is not None else "",
            draft.command_id if draft is not None else "",
            session_id,
            getattr(principal, "workspace_id", "") or "",
        ):
            with streaming_answer(draft), collecting_spoken() as slot:
                outcome = await engine.execute(command)

        # A run waiting on the owner answers with one short question
        # (ADR-037), not with its state.
        question = await _parked_question(outcome.result, principal)
        if question is not None:
            base64_audio, audio_mime = await _voice(question)
            return {
                "transcription": question,
                "audio_base64": base64_audio,
                "audio_mime": audio_mime,
                "awaiting_approval": True,
            }

        # A stopped run: a line saying so, not its state as the answer.
        stopped = _stopped_note(outcome.result)
        if stopped is not None:
            return {"transcription": "", "audio_base64": "", "audio_mime": "", "stopped": stopped}

        ai_response_text = outcome.text

    except Exception:
        logger.exception("Aurora runtime execution error")
        raise

    return await _finish(ai_response_text, slot.run_id or outcome.run_id, draft, slot)


async def _finish(text: str, run_id: Optional[str], draft: Any, slot: Any = None) -> dict[str, Any]:
    """The reply of an answer, written or spoken, from the engine (with its slot) or from Chat."""
    from app.agent_engine.reply.spoken import reply_by_voice, split_spoken, spoken_answer

    if not reply_by_voice():
        # Voice off (ADR-087): the whole answer, written, as the model
        # formatted it; no spoken version, no audio.
        written: dict[str, Any] = {
            "transcription": (slot.full if slot is not None else "") or split_spoken(text)[0],
            "audio_base64": "",
            "audio_mime": "",
            "written": True,
        }
        if run_id:
            written["run_id"] = run_id
        return written

    # Z2b: the conversation shows and the voice says the spoken version; the
    # full answer, with every step, is in the run's history.
    from app.core.interface import interface_language

    if slot is not None and slot.spoken is not None:
        spoken, more = slot.spoken, slot.more
    else:
        _, spoken, more = spoken_answer(text, interface_language())

    spoken_whole = draft is not None and draft.spoken_whole
    if slot is not None and slot.by_rule and slot.full and not spoken_whole:
        # ADR-079: a report with no spoken version of its own is said as
        # the fast worker rewrites it, not as its first sentence.
        from app.agent_engine.reply.voice_version import voice_version

        # The notice belongs to the verdict. The model may shorten only
        # the answer, and the fallback already carries the same notice.
        summary = await voice_version(slot.full.removesuffix(slot.notice), interface_language())
        if summary:
            spoken = summary + slot.notice

    clean_response = clean_text_for_speech(spoken)

    # Best effort: without the speech engine the written reply still arrives.
    base64_audio, audio_mime = await _voice(clean_response)

    reply: dict[str, Any] = {"transcription": clean_response, "audio_base64": base64_audio, "audio_mime": audio_mime}
    if spoken_whole:
        # Said sentence by sentence while it was written: not again.
        reply["spoken_live"] = True
    if run_id:
        reply["run_id"] = run_id
        # The run's history says more than the conversation.
        reply["full_in_run"] = more
    return reply


__all__ = ["generate_ai_response"]
