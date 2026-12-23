"""
@file backend/app/agents/command/live.py
@description A live command (N1, Z1) whose request stops waiting: the run
goes on, and its end (answer.final or answer.failed) still reaches the
Nucleo on the workspace channel, with the command's clock stopped by how
it ended.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from app.agent_engine.timings import CommandTiming
from app.agents.command.channels import _command
from app.core.environment import positive_seconds
from app.core.event_bus import event_bus
from app.core.messages import translate

logger = logging.getLogger(__name__)


# How long the request of a live command waits for its answer (Z1). The run
# is not stopped then: it goes on up to its own limit
# (AEHUB_RUN_TIMEOUT_SECONDS), the reply says it is still working, and the
# answer reaches the Nucleo as the answer.final event. A command that is not
# live has no such wait: its request lasts as long as the run.
ANSWER_TIMEOUT_SECONDS = 45.0

# The live commands that outlived their request, until they end: a task
# nobody holds can be collected before it finishes.
_FOLLOWED: set["asyncio.Task[None]"] = set()


def _answer_timeout() -> float:
    return positive_seconds("AEHUB_ANSWER_TIMEOUT_SECONDS", ANSWER_TIMEOUT_SECONDS)


async def _publish_outcome(
    args: tuple[Any, ...], kwargs: dict[str, Any], event_type: str, data: dict[str, Any]
) -> None:
    """
    The end of a live command on the workspace channel: the Nucleo still
    gets the answer (answer.final) or the error (answer.failed) when the
    HTTP request was cut first, as GitHub's port forwarding does after about
    a minute while a model on a CPU is still writing.
    """
    session_id = kwargs.get("session_id", args[3] if len(args) > 3 else "")
    principal = kwargs.get("principal", args[4] if len(args) > 4 else None)
    if _command.get():
        data = {**data, "command_id": _command.get()}
    if event_type == "answer.failed":
        # Shown in the conversation, in the language of the interface.
        data = {**data, "detail": translate(data.get("detail"))}
    if event_type == "answer.final" and kwargs.get("input_channel") == "voice" and args:
        # What was heard, for a voice command whose request was cut.
        data = {**data, "heard": str(args[0])}
    try:
        await event_bus.publish(
            str(session_id or ""), event_type, data, workspace_id=getattr(principal, "workspace_id", "") or ""
        )
    except Exception:  # noqa: BLE001 - the HTTP reply still carries the answer
        logger.warning("The %s event of a live command was not published.", event_type)


def _clock_out(timing: CommandTiming, work: "asyncio.Future[dict[str, Any]]") -> None:
    """Stop the command's clock with how it ended."""
    if work.cancelled():
        outcome = "cancelled"
    elif work.exception() is not None:
        outcome = "failed"
    else:
        reply = work.result() or {}
        if reply.get("stopped"):
            outcome = "stopped"
        elif reply.get("awaiting_approval"):
            outcome = "approval"
        else:
            outcome = "ok"
    try:
        timing.finish(outcome)
    except Exception:  # noqa: BLE001 - the clock never costs a command
        logger.warning("The time of a command was not recorded.", exc_info=True)


async def _publish_reply(args: tuple[Any, ...], kwargs: dict[str, Any], reply: dict[str, Any]) -> None:
    """The answer of a live command on the workspace channel, without the audio: the Nucleo speaks it."""
    mark_written_or_spoken(reply)
    await _publish_outcome(
        args,
        kwargs,
        "answer.final",
        {"reply": {key: value for key, value in reply.items() if key not in ("audio_base64", "audio_mime")}},
    )


def mark_written_or_spoken(reply: dict[str, Any]) -> None:
    """
    How the Nucleo shows a reply. Voice off (ADR-087): every reply is written,
    also the short ones that do not come from the engine (the question of a
    run waiting on an approval, "Fatto" after a "sì", an instant command, the
    offer of the agents), so the Nucleo never reads them aloud. Voice on: a
    reply not already written is said sentence by sentence.
    """
    from app.agent_engine.reply.spoken import reply_by_voice

    if not reply_by_voice():
        reply["written"] = True
    elif not reply.get("written"):
        reply["speak"] = "sentences"


async def _finish_later(work: "asyncio.Future[dict[str, Any]]", args: tuple[Any, ...], kwargs: dict[str, Any]) -> None:
    """A live command whose request stopped waiting: its end still reaches the Nucleo."""
    try:
        reply = await work
    except asyncio.CancelledError:
        await _publish_outcome(args, kwargs, "answer.failed", {"detail": "The command was cancelled."})
        raise
    except Exception as exc:  # noqa: BLE001 - reported to the Nucleo as answer.failed
        logger.warning("A live command failed after its request: %s", exc)
        await _publish_outcome(args, kwargs, "answer.failed", {"detail": str(exc)})
        return
    await _publish_reply(args, kwargs, reply)


def _follow(work: "asyncio.Future[dict[str, Any]]", args: tuple[Any, ...], kwargs: dict[str, Any]) -> None:
    # Created while the command's context (draft, command id) is set: the
    # task keeps a copy of it.
    follower = asyncio.ensure_future(_finish_later(work, args, kwargs))
    _FOLLOWED.add(follower)
    follower.add_done_callback(_FOLLOWED.discard)


# The reply of a live command still running when its request stops waiting.
STILL_WORKING: dict[str, Any] = {"transcription": "", "audio_base64": "", "audio_mime": "", "working": True}


__all__ = ["ANSWER_TIMEOUT_SECONDS", "STILL_WORKING"]
