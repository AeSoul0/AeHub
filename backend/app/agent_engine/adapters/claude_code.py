"""
@file backend/app/agent_engine/adapters/claude_code.py
@description The `claude_code` provider (ADR-100): one model turn asked to
the Claude Code program the owner installed and signed in with their Claude
plan (app.llm_config.claude_code).

Each turn is one `claude -p` process, the program run as published:

- the input is the turn's messages as one user message (text, with the
  images as image blocks), and the system prompt from a file;
- no built-in tool (`--tools ""`), no settings, skills or CLAUDE.md of the
  computer (`--setting-sources ""`, `--disable-slash-commands`), one turn;
- the run's tools are listed by a small MCP server of ÆHub
  (claude_code_tools.py). Claude Code never runs them: nobody answers its
  permission prompts (`--permission-prompts none`), so it refuses every call.
  The calls are read from its output and go to the Tool Gateway like every
  other provider's;
- ÆHub's Anthropic API key is not passed on, so the turn uses the plan.

The output (`--output-format stream-json`) gives the text as it is written
(for the Nucleo's draft), the tool calls, the usage, and the plan's windows
when they change. A turn costs the plan: its usage is recorded as
`claude_code:<model>` at price 0.

The model input is rebuilt on every turn (model_input.py), so no Claude Code
session is kept: earlier turns of the run are written out in the message.
"""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional

from app.agent_engine.adapters.cli_turn import (
    TRANSCRIPT_HEAD,
    CliError,
    CliTurn,
    OnText,
    model_for,
    run_process,
    transcript,
)
from app.llm_config import claude_code as plan
from app.llm_config import plan_switch

logger = logging.getLogger(__name__)

TOOL_PREFIX = "mcp__aehub__"
# The MCP server that lists the run's tools to Claude Code.
TOOLS_SERVER = Path(__file__).resolve().with_name("claude_code_tools.py")
MAX_ERROR_CHARS = 300


class ClaudeCodeError(CliError):
    """Claude Code could not answer the turn; `kind` says why."""


@dataclass
class Turn(CliTurn):
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0


# INPUT


def mcp_tools(tools: List[Any]) -> List[Dict[str, Any]]:
    """Pydantic AI tool definitions as MCP tools."""
    return [
        {
            "name": tool.name,
            "description": tool.description or "",
            "inputSchema": tool.parameters_json_schema or {"type": "object", "properties": {}},
        }
        for tool in tools
    ]


def user_message(messages: List[Any]) -> Dict[str, Any]:
    """Include the original image blocks after the transcript."""
    from pydantic_ai.messages import BinaryContent

    images: List[Dict[str, Any]] = []

    def attachment(piece: Any) -> Optional[str]:
        if not isinstance(piece, BinaryContent) or not piece.media_type.startswith("image/"):
            return None
        images.append(
            {
                "type": "image",
                "source": {
                    "type": "base64",
                    "media_type": piece.media_type,
                    "data": base64.b64encode(piece.data).decode("ascii"),
                },
            }
        )
        return f"[user] (image {len(images)}, attached below)"

    lines = [TRANSCRIPT_HEAD, *transcript(messages, attachment, null_text="null")]
    content: List[Dict[str, Any]] = [{"type": "text", "text": "\n\n".join(lines)}, *images]
    return {"type": "user", "message": {"role": "user", "content": content}}


def command(path: str, model: str, folder: Path) -> List[str]:
    return [
        path,
        "-p",
        "--input-format",
        "stream-json",
        "--output-format",
        "stream-json",
        "--verbose",
        "--include-partial-messages",
        "--model",
        model,
        "--system-prompt-file",
        str(folder / "system.md"),
        "--tools",
        "",
        "--mcp-config",
        str(folder / "mcp.json"),
        "--strict-mcp-config",
        "--setting-sources",
        "",
        "--disable-slash-commands",
        "--permission-prompts",
        "none",
        "--max-turns",
        "1",
        # Nothing kept on disk, and a fixed name: no request of the plan is
        # spent naming each turn as a session.
        "--no-session-persistence",
        "--name",
        "ÆHub",
    ]


def _prepare(folder: Path, system_prompt: str, tools: List[Any]) -> None:
    (folder / "system.md").write_text(system_prompt or "You are a helpful assistant.", encoding="utf-8")
    (folder / "tools.json").write_text(json.dumps(mcp_tools(tools), ensure_ascii=False), encoding="utf-8")
    server = {
        "type": "stdio",
        "command": sys.executable,
        # By its path, isolated: it needs only the standard library, so it
        # starts the same where the app's packages are not on Python's path.
        "args": ["-I", str(TOOLS_SERVER), str(folder / "tools.json")],
        "env": {"PYTHONDONTWRITEBYTECODE": "1"},
    }
    (folder / "mcp.json").write_text(json.dumps({"mcpServers": {"aehub": server}}), encoding="utf-8")


# OUTPUT


def _failure(result: Dict[str, Any], stderr: str) -> ClaudeCodeError:
    """Why a turn ended without an answer, without anything secret."""
    status = result.get("api_error_status")
    said = " ".join(str(item) for item in (result.get("errors") or [])) or str(result.get("result") or "")
    said = (said or stderr).strip()[:MAX_ERROR_CHARS]
    lowered = said.lower()
    if status == 429 or "rate limit" in lowered or "usage limit" in lowered:
        return ClaudeCodeError(f"Claude Code: the plan's limit was reached. {said}", "limit")
    if status in (401, 403) or "log in" in lowered or "login" in lowered or "not logged" in lowered:
        return ClaudeCodeError("Claude Code is not signed in: run `claude auth login`.", "signed_out")
    return ClaudeCodeError(f"Claude Code could not answer ({status or result.get('subtype') or 'no result'}). {said}")


async def _read(stream: asyncio.StreamReader, turn: Turn, on_text: Optional[OnText]) -> Dict[str, Any]:
    """Read Claude Code's output to its result line."""
    result: Dict[str, Any] = {}
    seen_calls: set[str] = set()
    while True:
        line = await stream.readline()
        if not line:
            return result
        try:
            event = json.loads(line)
        except ValueError:
            continue
        kind = event.get("type")
        if kind == "stream_event" and not event.get("parent_tool_use_id"):
            inner = event.get("event") or {}
            delta = inner.get("delta") or {}
            if inner.get("type") == "content_block_delta" and delta.get("type") == "text_delta" and on_text:
                await on_text(str(delta.get("text") or ""))
        elif kind == "assistant" and not event.get("parent_tool_use_id"):
            for block in (event.get("message") or {}).get("content") or []:
                if block.get("type") == "text":
                    turn.text += str(block.get("text") or "")
                elif block.get("type") == "tool_use" and block.get("id") not in seen_calls:
                    seen_calls.add(block["id"])
                    name = str(block.get("name") or "")
                    turn.calls.append(
                        {
                            "id": str(block["id"]),
                            "name": name.removeprefix(TOOL_PREFIX),
                            "input": block.get("input") or {},
                        }
                    )
        elif kind == "rate_limit_event":
            plan.note_rate_limit(event.get("rate_limit_info") or {})
        elif kind == "result":
            result = event
            usage = event.get("usage") or {}
            turn.input_tokens = int(usage.get("input_tokens") or 0) + int(usage.get("cache_read_input_tokens") or 0)
            turn.output_tokens = int(usage.get("output_tokens") or 0)
            turn.cache_read_tokens = int(usage.get("cache_read_input_tokens") or 0)


async def run_turn(
    model: str,
    system_prompt: str,
    messages: List[Any],
    tools: List[Any],
    *,
    timeout: float,
    on_text: Optional[OnText] = None,
) -> Turn:
    """One model turn through Claude Code."""
    if plan_switch.disconnected(plan.PROVIDER):
        raise ClaudeCodeError("The Claude plan is disconnected in SETTINGS → AI subscriptions.", "disconnected")
    path = plan.cli_path()
    if path is None:
        plan.note_failure("not_installed", "not_installed")
        raise ClaudeCodeError("Claude Code is not installed on this computer.", "not_installed")

    turn = Turn()
    with tempfile.TemporaryDirectory(prefix="aehub-claude-") as name:
        folder = Path(name)
        _prepare(folder, system_prompt, tools)
        result, stderr, _ = await run_process(
            command(path, model, folder),
            folder,
            plan.environment(),
            timeout,
            payload=lambda: (json.dumps(user_message(messages), ensure_ascii=False) + "\n").encode("utf-8"),
            read=lambda stream: _read(stream, turn, on_text),
        )

    if turn.calls or (result and not result.get("is_error") and result.get("subtype") == "success"):
        plan.note_success()
        return turn
    failure = _failure(result, stderr)
    plan.note_failure(failure.kind, str(result.get("api_error_status") or result.get("subtype") or failure.kind))
    raise failure


# THE PYDANTIC AI MODEL


def build_model(model: str, timeout: float) -> Any:
    from pydantic_ai.models.function import AgentInfo
    from pydantic_ai.usage import RequestUsage

    def usage(turn: Turn) -> RequestUsage:
        return RequestUsage(
            input_tokens=turn.input_tokens, output_tokens=turn.output_tokens, cache_read_tokens=turn.cache_read_tokens
        )

    async def run(messages: List[Any], info: AgentInfo, on_text: Optional[OnText]) -> Turn:
        return await run_turn(
            model, info.instructions or "", messages, info.function_tools, timeout=timeout, on_text=on_text
        )

    return model_for(f"{plan.PROVIDER}:{model}", run, usage)


__all__ = ["ClaudeCodeError", "Turn", "build_model", "command", "mcp_tools", "run_turn", "user_message"]
