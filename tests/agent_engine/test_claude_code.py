"""
@file tests/agent_engine/test_claude_code.py
@description The owner's Claude plan through Claude Code, and Mistral, as
model providers (ADR-100).

Claude Code is replaced by a fake program that speaks its stream-json
protocol (a `.cmd` on Windows, as npm installs it). The turns run for real
through Pydantic AI's FunctionModel, the program's process, its output
parser, the plan's windows and its refusals.
"""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path
from typing import Any, Dict

import pytest
from plan_cli import CLOCK, WINDOWS, ask, clock_params, fake_program, seen, streamed_greeting
from pydantic_ai.direct import model_request, model_request_stream
from pydantic_ai.messages import (
    BinaryContent,
    ModelRequest,
    ModelResponse,
    TextPart,
    ToolCallPart,
    ToolReturnPart,
    UserPromptPart,
)

from app.agent_engine.adapters import claude_code as adapter
from app.agent_engine.adapters import claude_code_tools
from app.agent_engine.adapters.pydantic_ai_adapter import PydanticAIAdapter
from app.agent_engine.catalog import _mistral, provider_models
from app.api import claude_code as claude_code_api
from app.llm_config import claude_code, pricing, provider_limits

# What the fake does on a turn, by the word in the conversation.
FAKE = r"""
import json
import os
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
args = sys.argv[1:]
if args[:1] == ["--version"]:
    print("2.1.346 (Claude Code)")
    sys.exit(0)
if args[:2] == ["auth", "status"]:
    print((HERE / "status.txt").read_text(encoding="utf-8"))
    sys.exit(0)

message = json.loads(sys.stdin.readline())
text = message["message"]["content"][0]["text"]
(HERE / "seen.json").write_text(json.dumps({
    "message": message,
    "args": args,
    "env": sorted(name for name in os.environ if name.startswith(("ANTHROPIC_", "CLAUDE"))),
    "entrypoint": os.environ.get("CLAUDE_CODE_ENTRYPOINT"),
}), encoding="utf-8")


def out(event):
    sys.stdout.write(json.dumps(event) + "\n")
    sys.stdout.flush()


if "HANG" in text:
    time.sleep(60)
if "NO_RESULT" in text:
    sys.exit(3)
if "SIGNED_OUT" in text:
    out({"type": "result", "subtype": "success", "is_error": True, "api_error_status": 401,
         "result": "Invalid API key · Please run /login"})
    sys.exit(1)
if "LIMIT" in text:
    out({"type": "rate_limit_event", "rate_limit_info": {"status": "rejected", "rateLimitType": "seven_day",
         "utilization": 1.0, "resetsAt": time.time() + 86400}})
    out({"type": "result", "subtype": "success", "is_error": True, "api_error_status": 429,
         "result": "Claude AI usage limit reached"})
    sys.exit(1)
out({"type": "rate_limit_event", "rate_limit_info": {"status": "allowed", "rateLimitType": "five_hour",
     "utilization": 0.25, "resetsAt": time.time() + 3600}})
out({"type": "rate_limit_event", "rate_limit_info": {"status": "allowed", "rateLimitType": "unknown_window"}})
if "TOOLS" in text:
    for number, zone in ((1, "Rome"), (2, "Paris")):
        out({"type": "assistant", "message": {"content": [{"type": "tool_use", "id": f"toolu_{number}",
             "name": "mcp__aehub__read_clock", "input": {"zone": zone}}]}})
    # Claude Code repeats a block in a later event: one call each.
    out({"type": "assistant", "message": {"content": [{"type": "tool_use", "id": "toolu_1",
         "name": "mcp__aehub__read_clock", "input": {"zone": "Rome"}}]}})
    # A subagent's events are not this turn's.
    out({"type": "assistant", "parent_tool_use_id": "toolu_x", "message": {"content": [
         {"type": "tool_use", "id": "toolu_sub", "name": "mcp__aehub__read_clock", "input": {}}]}})
    out({"type": "result", "subtype": "error_max_turns", "is_error": True})
    sys.exit(0)
print("not json, ignored")
for piece in ("Hello ", "from the plan."):
    out({"type": "stream_event", "event": {"type": "content_block_delta", "index": 0,
         "delta": {"type": "text_delta", "text": piece}}})
out({"type": "assistant", "message": {"content": [{"type": "text", "text": "Hello from the plan."}]}})
out({"type": "result", "subtype": "success", "is_error": False,
     "usage": {"input_tokens": 30, "cache_read_input_tokens": 70, "output_tokens": 5}})
"""


def fake_claude(folder: Path, status: Dict[str, Any]) -> Path:
    program = fake_program(folder, "claude", FAKE)
    (folder / "status.txt").write_text(json.dumps(status), encoding="utf-8")
    return program


@pytest.fixture
def fake(tmp_path, monkeypatch):
    claude_code.reset_for_tests()
    program = fake_claude(tmp_path / "bin", {"loggedIn": True, "authMethod": "claude.ai"})
    monkeypatch.setenv(claude_code.PATH_SETTING, str(program))
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-anthropic-key-not-for-the-plan")
    monkeypatch.setenv("CLAUDECODE", "1")
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "outer")
    yield tmp_path / "bin"
    claude_code.reset_for_tests()


# THE PROGRAM AND ITS ENVIRONMENT


def test_the_environment_leaves_out_the_api_keys_and_an_outer_session(monkeypatch):
    for name in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "CLAUDECODE", "CLAUDE_CODE_SESSION_ID", "CLAUDE_PID"):
        monkeypatch.setenv(name, "x")
    monkeypatch.setenv("ANTHROPIC_BASE_URL", "http://proxy.example")
    env = claude_code.environment()
    for name in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "CLAUDECODE", "CLAUDE_CODE_SESSION_ID", "CLAUDE_PID"):
        assert name not in env
    # The owner's own settings for Claude Code stay.
    assert env["ANTHROPIC_BASE_URL"] == "http://proxy.example"
    assert env["CLAUDE_CODE_ENTRYPOINT"] == "aehub"
    assert env["DISABLE_AUTOUPDATER"] == "1"


def test_the_program_is_found_on_path_or_in_the_installer_folder(tmp_path, monkeypatch):
    monkeypatch.delenv(claude_code.PATH_SETTING, raising=False)
    monkeypatch.setenv("PATH", str(tmp_path / "empty"))
    home = tmp_path / "home"
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    monkeypatch.delenv("APPDATA", raising=False)
    assert claude_code.cli_path() is None

    # Opened from the Dock or the Start menu, PATH lacks ~/.local/bin: found there anyway.
    local = home / ".local" / "bin"
    program = fake_claude(local, {})
    if WINDOWS:
        program = program.rename(local / "claude.exe")
    assert claude_code.cli_path() == str(program)

    # An explicit path wins; a wrong one is "not installed", never another program.
    monkeypatch.setenv(claude_code.PATH_SETTING, str(tmp_path / "missing" / "claude"))
    assert claude_code.cli_path() is None
    problem = claude_code.config_issue(["architect"])
    assert problem is not None and problem[0] == "claude_code_missing"


@pytest.mark.skipif(WINDOWS, reason="the POSIX installer's file must be executable")
def test_a_file_that_cannot_run_is_not_the_program(tmp_path, monkeypatch):
    monkeypatch.delenv(claude_code.PATH_SETTING, raising=False)
    monkeypatch.setenv("PATH", str(tmp_path / "empty"))
    monkeypatch.setenv("HOME", str(tmp_path))
    folder = tmp_path / ".local" / "bin"
    folder.mkdir(parents=True)
    (folder / "claude").write_text("not a program", encoding="utf-8")
    assert claude_code.cli_path() is None


async def test_the_check_tells_the_plan_from_a_key(fake):
    status = await claude_code.check(refresh=True)
    assert status == {
        "installed": True,
        "version": "2.1.346",
        "signed_in": True,
        "auth_method": "claude.ai",
        "plan": True,
        "error": None,
    }
    assert claude_code.config_issue(["architect"]) is None

    (fake / "status.txt").write_text(json.dumps({"loggedIn": True, "authMethod": "api_key"}), encoding="utf-8")
    assert (await claude_code.check())["plan"] is True, "cached"
    status = await claude_code.check(refresh=True)
    assert (status["signed_in"], status["plan"]) == (True, False)
    problem = claude_code.config_issue(["architect", "research"])
    assert problem is not None and problem[0] == "claude_code_signed_out"
    assert problem[2] == {"roles": "architect, research"}

    (fake / "status.txt").write_text("garbage", encoding="utf-8")
    status = await claude_code.check(refresh=True)
    assert status["error"] == "JSONDecodeError" and status["plan"] is False


async def test_a_missing_program_is_not_installed(tmp_path, monkeypatch):
    claude_code.reset_for_tests()
    monkeypatch.setenv(claude_code.PATH_SETTING, str(tmp_path / "claude"))
    status = await claude_code.check(refresh=True)
    assert (status["installed"], status["plan"], status["error"]) == (False, False, None)


# A TURN


async def test_a_turn_answers_with_the_plan_and_streams_its_words(fake):
    model = adapter.build_model("sonnet", timeout=30)
    assert model.model_name == "claude_code:sonnet"
    response = await model_request(model, ask("Say hello."), model_request_parameters=clock_params())
    assert [part.content for part in response.parts if isinstance(part, TextPart)] == ["Hello from the plan."]
    assert (response.usage.input_tokens, response.usage.output_tokens) == (100, 5)
    assert response.usage.cache_read_tokens == 70

    given = seen(fake)
    assert "ANTHROPIC_API_KEY" not in given["env"] and "CLAUDECODE" not in given["env"]
    assert given["entrypoint"] == "aehub"
    args = given["args"]
    assert args[args.index("--model") + 1] == "sonnet"
    assert args[args.index("--tools") + 1] == ""
    assert args[args.index("--permission-prompts") + 1] == "none"
    assert "--no-session-persistence" in args and "--strict-mcp-config" in args

    assert await streamed_greeting(model, clock_params()) == "Hello from the plan."

    windows = {window.name: window for window in claude_code.windows()}
    assert set(windows) == {"five_hour"}, "an unknown window is left out"
    assert windows["five_hour"].used_percent == 25.0
    assert 0 < (windows["five_hour"].resets_in_seconds or 0) <= 3600


async def test_the_tool_calls_come_back_once_each_and_never_run_inside(fake):
    model = adapter.build_model("opus", timeout=30)
    response = await model_request(model, ask("TOOLS please"), model_request_parameters=clock_params())
    calls = [part for part in response.parts if isinstance(part, ToolCallPart)]
    assert [(call.tool_name, call.args, call.tool_call_id) for call in calls] == [
        ("read_clock", {"zone": "Rome"}, "toolu_1"),
        ("read_clock", {"zone": "Paris"}, "toolu_2"),
    ]

    # Streamed, the calls come at the end, after the words.
    async with model_request_stream(model, ask("TOOLS please"), model_request_parameters=clock_params()) as stream:
        async for _ in stream:
            pass
        streamed = stream.get()
    assert [part.tool_call_id for part in streamed.parts if isinstance(part, ToolCallPart)] == ["toolu_1", "toolu_2"]

    # The run's tools reach Claude Code only as a list, through ÆHub's MCP server.
    args = seen(fake)["args"]
    assert args[args.index("--mcp-config") + 1].endswith("mcp.json")


@pytest.mark.parametrize("word,kind", [("SIGNED_OUT", "signed_out"), ("LIMIT", "limit"), ("NO_RESULT", "error")])
async def test_a_refused_turn_says_why(fake, word, kind):
    model = adapter.build_model("sonnet", timeout=30)
    with pytest.raises(adapter.ClaudeCodeError) as refused:
        await model_request(model, ask(word), model_request_parameters=clock_params())
    assert refused.value.kind == kind
    assert "test-anthropic-key" not in str(refused.value)
    limit = claude_code.status()["limit"]
    assert limit is not None and limit["kind"] == kind
    if kind == "limit":
        assert {window.name: window.status for window in claude_code.windows()} == {"seven_day": "rejected"}
    if kind == "signed_out":
        assert claude_code.cached_status() is None, "the next look asks Claude Code again"


async def test_a_turn_that_hangs_is_stopped(fake):
    with pytest.raises(asyncio.TimeoutError):
        await adapter.run_turn("sonnet", "", ask("HANG"), [], timeout=2)


async def test_no_program_no_turn(tmp_path, monkeypatch):
    claude_code.reset_for_tests()
    monkeypatch.setenv(claude_code.PATH_SETTING, str(tmp_path / "claude"))
    with pytest.raises(adapter.ClaudeCodeError) as refused:
        await adapter.run_turn("sonnet", "", ask("hi"), [], timeout=5)
    assert refused.value.kind == "not_installed"


def test_the_conversation_is_written_out_with_its_images():
    image = BinaryContent(data=b"\x89PNG fake", media_type="image/png")
    messages = [
        ModelRequest(parts=[UserPromptPart(content=["What is this?", image])]),
        ModelResponse(parts=[TextPart(content="Let me look."), ToolCallPart("read_clock", {"zone": "Rome"}, "c1")]),
        ModelRequest(parts=[ToolReturnPart("read_clock", {"time": "10:00"}, "c1")]),
    ]
    message = adapter.user_message(messages)
    content = message["message"]["content"]
    text = content[0]["text"]
    assert text.startswith(adapter.TRANSCRIPT_HEAD)
    assert "[user]\nWhat is this?" in text and "(image 1, attached below)" in text
    assert "[you]\nLet me look." in text
    assert '[you called tool read_clock, call c1, with]\n{"zone":"Rome"}' in text
    assert '[result of tool read_clock, call c1]\n{"time": "10:00"}' in text
    assert content[1]["type"] == "image" and content[1]["source"]["media_type"] == "image/png"


# THE MCP SERVER THAT LISTS THE TOOLS


def test_the_tool_server_lists_and_never_runs():
    tools = adapter.mcp_tools([CLOCK])
    hello = claude_code_tools.answer({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}, tools)
    assert hello is not None and hello["result"]["serverInfo"]["name"] == "aehub"
    listed = claude_code_tools.answer({"jsonrpc": "2.0", "id": 2, "method": "tools/list"}, tools)
    assert listed is not None and listed["result"]["tools"][0]["name"] == "read_clock"
    called = claude_code_tools.answer(
        {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "read_clock"}}, tools
    )
    assert called is not None and called["result"]["isError"] is True
    assert claude_code_tools.answer({"jsonrpc": "2.0", "method": "notifications/initialized"}, tools) is None


# SETTINGS, LIMITS, PRICE, CATALOG


async def test_the_limits_show_the_plan_once_signed_in(fake):
    assert provider_limits._claude_code() is None
    await claude_code.check(refresh=True)
    entry = provider_limits._claude_code()
    assert entry is not None and (entry.state, entry.reason) == ("unavailable", "claude_windows_unreported")
    assert entry.manage_url == claude_code.USAGE_PAGE
    claude_code.note_rate_limit({"status": "allowed", "rateLimitType": "five_hour", "utilization": 0.5})
    entry = provider_limits._claude_code()
    assert entry is not None and entry.state == "ok" and entry.windows[0].used_percent == 50.0
    # A sign-in probe reports no quota and must preserve the last turn's window.
    before = claude_code.status()
    await claude_code.check(refresh=True)
    assert claude_code.status() == before
    claude_code.note_failure("limit", "429")
    entry = provider_limits._claude_code()
    assert entry is not None and (entry.state, entry.reason) == ("limited", "claude_limited")
    assert provider_limits.ORDER.index("claude_code") < provider_limits.ORDER.index("anthropic")


def test_the_plan_costs_nothing_per_token():
    assert pricing.price_for("claude_code:sonnet") == (0.0, 0.0, False)


def test_the_catalogs():
    assert [model["id"] for model in provider_models("claude_code")] == ["haiku", "opus", "sonnet"]
    payload = {
        "data": [
            {
                "id": "mistral-large-latest",
                "capabilities": {"completion_chat": True, "function_calling": True},
                "max_context_length": 131072,
            },
            {"id": "mistral-embed", "capabilities": {"completion_chat": False}},
            {"id": "old-chat", "capabilities": {"completion_chat": True, "function_calling": False}},
            "junk",
        ]
    }
    assert [model["id"] for model in _mistral(payload)] == ["mistral-large-latest"]


def test_the_adapters(monkeypatch):
    monkeypatch.setenv("MISTRAL_API_KEY", "mistral-key")
    monkeypatch.setenv("MISTRAL_BASE_URL", "http://127.0.0.1:9/fake")
    mistral = PydanticAIAdapter.for_provider("mistral", "mistral-large-latest")
    built = mistral._build_model()
    assert type(built).__name__ == "MistralModel"
    plan = PydanticAIAdapter.for_provider("claude_code", "sonnet")
    assert plan._build_model().model_name == "claude_code:sonnet"


# THE SIGN-IN'S TERMINAL


@pytest.mark.skipif(WINDOWS, reason="Linux terminals")
def test_a_terminal_is_found_or_the_command_is_shown(tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setenv("PATH", str(tmp_path))
    assert claude_code_api.terminal_command(["claude", "auth", "login"]) is None
    terminal = tmp_path / "gnome-terminal"
    terminal.write_text("#!/bin/sh\n", encoding="utf-8")
    terminal.chmod(0o755)
    assert claude_code_api.terminal_command(["claude", "auth", "login"]) == [
        str(terminal),
        "--",
        "claude",
        "auth",
        "login",
    ]


def test_on_macos_the_terminal_app_runs_it(monkeypatch):
    monkeypatch.setattr(sys, "platform", "darwin")
    command = claude_code_api.terminal_command(["/Users/me/.local/bin/claude", "auth", "login", "--claudeai"])
    assert command is not None and command[0] == "osascript"
    assert "'/Users/me/.local/bin/claude' 'auth' 'login' '--claudeai'" in command[2]


def test_the_login_command_quotes_a_path_with_spaces(tmp_path, monkeypatch):
    folder = tmp_path / "Program Files"
    program = fake_claude(folder, {})
    monkeypatch.setenv(claude_code.PATH_SETTING, str(program))
    assert claude_code.login_command() == f'"{program}" auth login --claudeai'
