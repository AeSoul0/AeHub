"""
@file backend/app/agent_engine/adapters/vibe.py
@description The `vibe` provider (ADR-101): one model turn asked to the Vibe
program the owner installed and signed in with their Mistral plan
(app.llm_config.vibe), the way ADR-100 asks Claude Code.

Each turn is one `vibe -p` process, the program run as published:

- the input is the turn's messages written out as one prompt (the system
  prompt at the head, then the transcript; Vibe takes no system prompt and
  no images in programmatic mode);
- no tool at all (`--enabled-tools re:$^`, a pattern nothing matches: in
  programmatic mode it disables every other tool, Vibe's own included);
- one turn (`--max-turns 1`), nothing approved but nothing asked
  (`--trust` skips the folder prompt for this invocation only);
- it runs in an empty temporary folder, which is deleted after the turn.

The output (`--output streaming`) is one JSON message per line, OpenAI
shaped: the text arrives as `assistant` messages, a tool call as
`tool_calls` on one. This first version runs the turn with no tool, so no
call is expected; if the owner's own Vibe configuration lists one, the call
is read from the output and reported, but it went to Vibe, never to ÆHub's
Tool Gateway - so the role editor should put `vibe` where no tool is needed.

A turn costs the plan: its usage is recorded as `vibe:<model>` at price 0.
The model is the one Vibe is configured with; `vibe:default` names it.
"""

from __future__ import annotations

import asyncio
import json
import logging
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, List, Optional

from app.agent_engine.adapters.cli_turn import (
    TRANSCRIPT_HEAD,
    CliError,
    CliTurn,
    OnText,
    run_process,
    text_model_for,
    text_prompt,
)
from app.llm_config import plan_switch
from app.llm_config import vibe as plan

logger = logging.getLogger(__name__)

MAX_ERROR_CHARS = 300
# In programmatic mode `--enabled-tools` disables every tool but the ones
# named; this pattern matches nothing, so it names none.
NO_TOOLS = "re:$^"


class VibeError(CliError):
    """Vibe could not answer the turn; `kind` says why."""


@dataclass
class Turn(CliTurn):
    pass


# INPUT


def prompt_of(messages: List[Any]) -> str:
    return text_prompt(messages, TRANSCRIPT_HEAD)


def command(path: str, folder: Path) -> List[str]:
    return [
        path,
        "-p",
        "--output",
        "streaming",
        "--max-turns",
        "1",
        "--enabled-tools",
        NO_TOOLS,
        "--workdir",
        str(folder),
        "--trust",
    ]


# OUTPUT


def _failure(stderr: str, exit_code: int) -> VibeError:
    """Why a turn ended without an answer, without anything secret."""
    said = stderr.strip()[:MAX_ERROR_CHARS]
    lowered = said.lower()
    if "missingapikey" in lowered or "api key" in lowered or "api_key" in lowered:
        return VibeError("Vibe has no key: run `vibe --setup`.", "signed_out")
    if "rate limit" in lowered or "429" in lowered:
        return VibeError(f"Vibe: the plan's limit was reached. {said}", "limit")
    return VibeError(f"Vibe could not answer (exit {exit_code or 'no result'}). {said}")


async def _read(stream: asyncio.StreamReader, turn: Turn, on_text: Optional[OnText]) -> None:
    """Read Vibe's output, one JSON message per line."""
    seen_calls: set[str] = set()
    while True:
        line = await stream.readline()
        if not line:
            return
        try:
            message = json.loads(line)
        except ValueError:
            continue
        if not isinstance(message, dict):
            continue
        role = str(message.get("role") or "")
        if role == "assistant":
            content = message.get("content")
            if isinstance(content, str) and content and on_text:
                await on_text(content)
            turn.text += str(content or "")
            for call in message.get("tool_calls") or []:
                if not isinstance(call, dict):
                    continue
                call_id = str(call.get("id") or f"call_{len(turn.calls)}")
                if call_id in seen_calls:
                    continue
                seen_calls.add(call_id)
                function = call.get("function") or {}
                try:
                    arguments = json.loads(function.get("arguments") or "{}")
                except ValueError:
                    arguments = {}
                turn.calls.append(
                    {
                        "id": call_id,
                        "name": str(function.get("name") or ""),
                        "input": arguments if isinstance(arguments, dict) else {},
                    }
                )


async def run_turn(
    model: str, system_prompt: str, messages: List[Any], *, timeout: float, on_text: Optional[OnText] = None
) -> Turn:
    """One model turn through Vibe."""
    del model  # Vibe answers with the model its own configuration names.
    if plan_switch.disconnected(plan.PROVIDER):
        raise VibeError("The Mistral plan is disconnected in SETTINGS → AI subscriptions.", "disconnected")
    path = plan.cli_path()
    if path is None:
        plan.note_failure("not_installed", "not_installed")
        raise VibeError("Vibe is not installed on this computer.", "not_installed")

    turn = Turn()
    prompt = prompt_of(messages)
    if system_prompt:
        prompt = f"{system_prompt}\n\n{prompt}"
    with tempfile.TemporaryDirectory(prefix="aehub-vibe-") as name:
        folder = Path(name)
        _, stderr, exit_code = await run_process(
            command(path, folder),
            folder,
            plan.environment(),
            timeout,
            payload=lambda: prompt.encode("utf-8"),
            read=lambda stream: _read(stream, turn, on_text),
        )

    if turn.text or turn.calls:
        plan.note_success()
        return turn
    failure = _failure(stderr, exit_code)
    plan.note_failure(failure.kind, str(exit_code or failure.kind))
    raise failure


# THE PYDANTIC AI MODEL


def build_model(model: str, timeout: float) -> Any:
    from pydantic_ai.usage import RequestUsage

    def usage(turn: Turn) -> RequestUsage:
        return RequestUsage()

    return text_model_for(plan.PROVIDER, model, timeout, run_turn, usage)


__all__ = ["Turn", "VibeError", "build_model", "command", "prompt_of", "run_turn"]
