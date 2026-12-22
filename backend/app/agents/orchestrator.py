"""
@file backend/app/agents/orchestrator.py
@description Authenticated conversational orchestration boundary.

This module holds the two endpoints of a Nucleo command, voice (/listen,
local speech engines, app/voice) and text (/ask), and the message for a
command that is running (/steer, roadmap point 5). What a command does
behind them lives in app/agents/command/ and is re-exported here, where it
was imported from before:

- channels.py: input channels, deliveries, outputs, ids, slash commands;
- prompt.py: AESOUL_SYSTEM_PROMPT;
- speech.py: speech-oriented response sanitization;
- shortcuts.py: approvals decided in a word, instant commands, the lines
  of a parked or stopped run;
- live.py: a live command that outlives its request;
- respond.py: generate_ai_response, delegated to the native Aurora facade.

A run started from speech is marked input_channel="voice" (ADR-021).
"""

from __future__ import annotations

from time import perf_counter
from typing import Annotated, Any, Optional

from dotenv import load_dotenv
from fastapi import APIRouter, File, Form, Header, HTTPException, Request, Response, UploadFile

from app.agents.command.attachments import read_attachments
from app.agents.command.channels import (
    CONVERSATION_SEPARATOR,
    DELIVERIES,
    INPUT_CHANNELS,
    MODES,
    OUTPUTS,
    _mode,
    _model,
    command_id_of,
    conversation_session,
)
from app.agents.command.live import ANSWER_TIMEOUT_SECONDS, STILL_WORKING
from app.agents.command.prompt import AESOUL_SYSTEM_PROMPT
from app.agents.command.respond import generate_ai_response
from app.agents.command.shortcuts import _STOPPED, _stopped_note
from app.agents.command.speech import clean_text_for_speech
from app.api.command_shapes import CommandReply, SteerReply, SteerRequest
from app.core.public_errors import failure_detail
from app.voice.engines import VoiceUnavailable
from app.voice.pipeline import MAX_AUDIO_BYTES, AudioTooLarge, transcribe_audio

# APPLICATION CONFIGURATION


load_dotenv()

router = APIRouter(prefix="/api/orchestrator", tags=["orchestrator"])


def _checked_mode(mode: Any) -> str:
    """The command's mode; empty (or a direct call) is "agent"; anything else is a 422."""
    chosen = (mode if isinstance(mode, str) else "").strip().lower() or "agent"
    if chosen not in MODES:
        raise HTTPException(status_code=422, detail=f"Unknown mode '{chosen}': chat or agent.")
    return chosen


# VOICE ENDPOINT


@router.post("/listen", response_model=CommandReply, response_model_exclude_none=True)
async def process_orchestration_voice(
    request: Request,
    response: Response,
    file: UploadFile = File(...),
    ui_context: str = Form(default=""),
    delivery: str = Form(default="full"),
    command_id: str = Form(default=""),
    conversation: str = Form(default=""),
    model: str = Form(default=""),
    mode: str = Form(default=""),
    x_session_id: str = Header(default="default-session"),
) -> dict[str, Any]:
    """
    Authenticate the request, transcribe the audio locally and execute
    Aurora with the transcript as a voice instruction.

    The client-provided X-Session-ID header is intentionally ignored.
    Session identity is derived from the authenticated Principal.
    `model` is the model chosen in the Nucleo, as for /ask (point 6), and
    `mode` too.
    """
    del x_session_id

    from app.agent_engine.routing import command_model

    # A direct call (not through the form) leaves the default in place.
    model = model if isinstance(model, str) else ""
    mode = _checked_mode(mode)
    try:
        command_model(model)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    from app.core.db import SessionLocal
    from app.core.security import resolve_principal

    with SessionLocal() as db:
        principal = resolve_principal(request, db)

    audio_bytes = await file.read(MAX_AUDIO_BYTES + 1)

    transcribe_started = perf_counter()
    try:
        transcript = await transcribe_audio(audio_bytes)
    except AudioTooLarge as exc:
        raise HTTPException(status_code=413, detail=str(exc)) from exc
    except VoiceUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=failure_detail("Transcription failed", exc)) from exc

    transcribe_ms = (perf_counter() - transcribe_started) * 1000
    response.headers["Server-Timing"] = f"transcription;dur={transcribe_ms:.2f}"
    if not transcript:
        return {"heard": "", "transcription": "", "audio_base64": "", "audio_mime": ""}

    agent_started = perf_counter()
    chosen, moded = _model.set(model.strip()), _mode.set(mode)
    try:
        reply = await generate_ai_response(
            transcript,
            AESOUL_SYSTEM_PROMPT,
            ui_context,
            conversation_session(principal.id, conversation),
            principal,
            input_channel="voice",
            delivery=delivery if delivery in DELIVERIES else "full",
            command_id=command_id,
        )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=failure_detail("Voice node failure", exc)) from exc
    finally:
        _model.reset(chosen)
        _mode.reset(moded)

    response.headers["Server-Timing"] += f", agent;dur={(perf_counter() - agent_started) * 1000:.2f}"
    return {"heard": transcript, **reply}


# TEXT / MULTIMODAL ENDPOINT


@router.post("/ask", response_model=CommandReply, response_model_exclude_none=True)
async def process_orchestration_text(
    request: Request,
    text: str = Form(...),
    ui_context: str = Form(default=""),
    role: str = Form(default=""),
    model: str = Form(default=""),
    delivery: str = Form(default="full"),
    command_id: str = Form(default=""),
    conversation: str = Form(default=""),
    output: str = Form(default="voice"),
    mode: str = Form(default=""),
    image: Optional[UploadFile] = File(default=None),
    attachments: Annotated[list[UploadFile] | None, File()] = None,
    document_paths: Annotated[list[str] | None, Form()] = None,
    file_paths: Annotated[list[str] | None, Form()] = None,
    x_session_id: str = Header(default="default-session"),
) -> dict[str, Any]:
    """
    Authenticate the request and execute a text command with uploaded or indexed attachments.

    The client-provided X-Session-ID header is intentionally ignored.
    `role` picks the worker role for this command (F8); empty lets triage
    pick. `model` ("provider:model", roadmap point 6) answers first, the
    role's chain after it; empty leaves the chain as it is. `output` "text"
    answers in writing only (the Nucleo's voice is off, ADR-087). `mode`
    "chat" answers with one model call, "agent" (or empty) runs the engine.
    """
    del x_session_id

    from app.agent_engine.routing import command_model, command_role

    # A direct call (not through the form) leaves the default in place.
    model = model if isinstance(model, str) else ""
    mode = _checked_mode(mode)
    try:
        command_role(role)
        command_model(model)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    try:
        from app.core.db import SessionLocal
        from app.core.security import resolve_principal

        with SessionLocal() as db:
            principal = resolve_principal(request, db)

        uploads = [*(attachments or []), *([image] if image is not None else [])]
        sources = (
            await read_attachments(uploads, document_paths or (), principal, file_paths or ())
            if uploads or document_paths or file_paths
            else []
        )
        chosen, moded = _model.set(model.strip()), _mode.set(mode)
        try:
            return await generate_ai_response(
                text,
                AESOUL_SYSTEM_PROMPT,
                ui_context,
                conversation_session(principal.id, conversation),
                principal,
                role=role or None,
                delivery=delivery if delivery in DELIVERIES else "full",
                command_id=command_id,
                output=output if output in OUTPUTS else "voice",
                attachments=sources or None,
            )
        finally:
            _model.reset(chosen)
            _mode.reset(moded)

    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=500, detail=failure_detail("Text node failure", exc)) from exc


# STEERING A RUNNING COMMAND


@router.post("/steer", response_model=SteerReply)
async def steer_command(request: Request, body: SteerRequest) -> dict[str, Any]:
    """
    A message for a live command of this principal that is running (roadmap
    point 5): its run reads it at the start of its next turn. not_running
    when the command ended (or ÆHub restarted): the Nucleo queues the
    message and sends it as the next command.
    """
    from app.agent_engine.reply.steering import MAX_NOTE_CHARS, steer
    from app.core.db import SessionLocal
    from app.core.guardrails import GuardrailException, InputGuardrail
    from app.core.security import resolve_principal

    with SessionLocal() as db:
        principal = resolve_principal(request, db)

    command_id = command_id_of(body.command_id)
    note_id = command_id_of(body.note_id)
    text = body.text.strip()
    if not command_id or not note_id:
        raise HTTPException(status_code=422, detail="Unknown command or message id.")
    if not text:
        raise HTTPException(status_code=422, detail="The message is empty.")
    if len(text) > MAX_NOTE_CHARS:
        raise HTTPException(
            status_code=413, detail=f"A message for a running command takes up to {MAX_NOTE_CHARS} characters."
        )
    try:
        InputGuardrail.validate(text)
    except GuardrailException as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {"status": steer(principal.id, command_id, note_id, text)}


__all__ = [
    "AESOUL_SYSTEM_PROMPT",
    "ANSWER_TIMEOUT_SECONDS",
    "CONVERSATION_SEPARATOR",
    "DELIVERIES",
    "INPUT_CHANNELS",
    "OUTPUTS",
    "STILL_WORKING",
    "_STOPPED",
    "_stopped_note",
    "clean_text_for_speech",
    "command_id_of",
    "conversation_session",
    "generate_ai_response",
    "process_orchestration_text",
    "process_orchestration_voice",
    "router",
]
