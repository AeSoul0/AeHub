"""
@file tests/agent_engine/test_vibe.py
@description The owner's Mistral plan through the Vibe program (ADR-101).

Vibe is replaced by a fake program that speaks its streaming-NDJSON output
(a `.cmd` on Windows, as its installer puts it). The turns run for real
through Pydantic AI's FunctionModel, the program's process, its output
parser, the sign-in seen only as "a key is there", and its refusals.
"""

from __future__ import annotations

import asyncio

import pytest
from plan_cli import ask, clock_conversation, clock_params, fake_program, seen, streamed_greeting
from pydantic_ai.direct import model_request
from pydantic_ai.messages import TextPart, ToolCallPart

from app.agent_engine.adapters import vibe as adapter
from app.llm_config import vibe as plan

# What the fake does on a turn, by the word in the conversation. The prompt
# arrives on stdin (the whole of it: the program is started with the prompt
# not on the command line).
FAKE = r"""
import json
import os
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
args = sys.argv[1:]
if args[:1] == ["--version"]:
    print("2.9.4 (Vibe)")
    sys.exit(0)

prompt = sys.stdin.read()
(HERE / "seen.json").write_text(json.dumps({
    "args": args,
    "prompt": prompt,
    "env_has_key": bool((os.environ.get("MISTRAL_API_KEY") or "").strip()),
}), encoding="utf-8")


def out(event):
    sys.stdout.write(json.dumps(event) + "\n")
    sys.stdout.flush()


if "HANG" in prompt:
    time.sleep(60)
if "SIGNED_OUT" in prompt:
    sys.stderr.write("error: MissingAPIKey - no api key found in the environment\n")
    sys.exit(1)
if "LIMIT" in prompt:
    sys.stderr.write("429 Too Many Requests: rate limit of the plan reached\n")
    sys.exit(1)
if "NO_RESULT" in prompt:
    sys.exit(3)
if "TOOLS" in prompt:
    out({"role": "assistant", "content": "Calling.", "tool_calls": [
        {"id": "call_1", "function": {"name": "read_clock", "arguments": "{\"zone\": \"Rome\"}"}},
        {"id": "call_2", "function": {"name": "read_clock", "arguments": "{\"zone\": \"Paris\"}"}},
    ]})
    # A repeated id is one call.
    out({"role": "assistant", "content": "", "tool_calls": [
        {"id": "call_1", "function": {"name": "read_clock", "arguments": "{\"zone\": \"Rome\"}"}},
    ]})
    sys.exit(0)
out({"role": "assistant", "content": "Hello "})
out({"role": "assistant", "content": "from Vibe."})
out("not json, ignored")
"""


@pytest.fixture
def fake(tmp_path, monkeypatch):
    plan.reset_for_tests()
    program = fake_program(tmp_path / "bin", "vibe", FAKE)
    monkeypatch.setenv(plan.PATH_SETTING, str(program))
    monkeypatch.setenv("MISTRAL_API_KEY", "test-mistral-key-of-the-owner")
    yield tmp_path / "bin"
    plan.reset_for_tests()


# THE PROGRAM, ITS ENVIRONMENT AND ITS SIGN-IN


def test_the_environment_goes_to_vibe_untouched(monkeypatch):
    monkeypatch.setenv("MISTRAL_API_KEY", "test-mistral-key-of-the-owner")
    monkeypatch.setenv("VIBE_THEME", "dark")
    env = plan.environment()
    # Unlike Claude Code, the key IS the sign-in: dropping it would cut the
    # plan off, so the environment is passed as it is.
    assert env["MISTRAL_API_KEY"] == "test-mistral-key-of-the-owner"
    assert env["VIBE_THEME"] == "dark"


def test_the_program_is_found_by_its_setting_or_not_at_all(tmp_path, monkeypatch):
    monkeypatch.delenv(plan.PATH_SETTING, raising=False)
    monkeypatch.setenv("PATH", str(tmp_path / "empty"))
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))

    program = fake_program(tmp_path / "bin", "vibe", FAKE)
    monkeypatch.setenv(plan.PATH_SETTING, str(program))
    assert plan.cli_path() == str(program)

    # An explicit path that does not exist is "not installed", never another program.
    monkeypatch.setenv(plan.PATH_SETTING, str(tmp_path / "missing" / "vibe"))
    assert plan.cli_path() is None
    problem = plan.config_issue(["architect"])
    assert problem is not None and problem[0] == "vibe_missing"


async def test_the_check_sees_a_key_without_reading_it(fake, monkeypatch):
    status = await plan.check(refresh=True)
    assert status == {"installed": True, "version": "2.9.4", "signed_in": True, "error": None}
    assert plan.config_issue(["architect"]) is None

    # No variable: Vibe's own configuration counts too, without reading it.
    monkeypatch.delenv("MISTRAL_API_KEY")
    home = fake.parent / "home"
    (home / ".vibe").mkdir(parents=True)
    (home / ".vibe" / "config.toml").write_text("[model]\nname = 'mistral'", encoding="utf-8")
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    plan.forget_status()
    status = await plan.check(refresh=True)
    assert status["signed_in"] is True

    # Neither: installed, but no key to answer with.
    monkeypatch.setenv("HOME", str(fake.parent / "nowhere"))
    monkeypatch.setenv("USERPROFILE", str(fake.parent / "nowhere"))
    plan.forget_status()
    status = await plan.check(refresh=True)
    assert status["signed_in"] is False
    problem = plan.config_issue(["architect", "research"])
    assert problem is not None and problem[0] == "vibe_signed_out"
    assert problem[2] == {"roles": "architect, research"}


async def test_a_missing_program_is_not_installed(tmp_path, monkeypatch):
    plan.reset_for_tests()
    monkeypatch.setenv(plan.PATH_SETTING, str(tmp_path / "vibe"))
    status = await plan.check(refresh=True)
    assert (status["installed"], status["signed_in"], status["error"]) == (False, False, None)


# A TURN


async def test_a_turn_answers_with_the_plan_and_streams_its_words(fake):
    model = adapter.build_model("default", timeout=30)
    assert model.model_name == "vibe:default"
    response = await model_request(model, ask("Say hello."), model_request_parameters=clock_params())
    assert [part.content for part in response.parts if isinstance(part, TextPart)] == ["Hello from Vibe."]

    given = seen(fake)
    # The sign-in (the key) reaches Vibe; the command is one turn, no tool.
    assert given["env_has_key"] is True
    args = given["args"]
    assert args[args.index("--output") + 1] == "streaming"
    assert args[args.index("--max-turns") + 1] == "1"
    # On Windows the fake runs through a .cmd, whose parser eats the "^"
    # (the real program gets NO_TOOLS whole, no cmd in between).
    assert args[args.index("--enabled-tools") + 1].startswith("re:$")
    assert "--trust" in args
    # The prompt arrives on stdin, with the system prompt at its head.
    assert given["prompt"].startswith("Be brief.")
    assert "[user]\nSay hello." in given["prompt"]

    assert await streamed_greeting(model, clock_params()) == "Hello from Vibe."


async def test_the_tool_calls_of_the_owner_s_own_vibe_come_back_once_each(fake):
    model = adapter.build_model("default", timeout=30)
    response = await model_request(model, ask("TOOLS please"), model_request_parameters=clock_params())
    calls = [part for part in response.parts if isinstance(part, ToolCallPart)]
    assert [(call.tool_name, call.args, call.tool_call_id) for call in calls] == [
        ("read_clock", {"zone": "Rome"}, "call_1"),
        ("read_clock", {"zone": "Paris"}, "call_2"),
    ]


async def test_the_conversation_is_written_out_as_one_prompt():
    prompt = adapter.prompt_of(clock_conversation())
    assert "[user]\nWhat time is it?" in prompt
    assert "[you]\nLet me look." in prompt
    assert "[result of tool read_clock, call c1]" in prompt
    assert '{"time": "10:00"}' in prompt


@pytest.mark.parametrize("word,kind", [("SIGNED_OUT", "signed_out"), ("LIMIT", "limit"), ("NO_RESULT", "error")])
async def test_a_refused_turn_says_why(fake, word, kind):
    model = adapter.build_model("default", timeout=30)
    with pytest.raises(adapter.VibeError) as refused:
        await model_request(model, ask(word), model_request_parameters=clock_params())
    assert refused.value.kind == kind
    assert "test-mistral-key" not in str(refused.value)
    limit = plan.status()["limit"]
    assert limit is not None and limit["kind"] == kind
    if kind == "signed_out":
        assert plan.cached_status() is None, "the next look asks Vibe again"


async def test_a_turn_that_hangs_is_stopped(fake):
    with pytest.raises(asyncio.TimeoutError):
        await adapter.run_turn("default", "", ask("HANG"), timeout=2)


async def test_no_program_no_turn(tmp_path, monkeypatch):
    plan.reset_for_tests()
    monkeypatch.setenv(plan.PATH_SETTING, str(tmp_path / "vibe"))
    with pytest.raises(adapter.VibeError) as refused:
        await adapter.run_turn("default", "", ask("hi"), timeout=5)
    assert refused.value.kind == "not_installed"


async def test_a_success_forgot_the_last_refusal(fake):
    model = adapter.build_model("default", timeout=30)
    with pytest.raises(adapter.VibeError):
        await model_request(model, ask("LIMIT"), model_request_parameters=clock_params())
    assert plan.status()["limit"] is not None
    await model_request(model, ask("Say hello."), model_request_parameters=clock_params())
    assert plan.status()["limit"] is None
