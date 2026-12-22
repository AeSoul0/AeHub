"""
@file tests/agent_engine/test_gemini_plan.py
@description The owner's Gemini plan through the Antigravity CLI (ADR-102).

`agy` is replaced by a fake program that speaks its headless JSON envelope
and its `usage --json` (a `.cmd` on Windows, as Google's
installer puts it). The turns run for real through Pydantic AI's
FunctionModel, the program's process, the envelope parser, the sign-in seen
only as "the quota answers", and its refusals.
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
from pathlib import Path
from typing import Any, Dict, List

import pytest
from pydantic_ai.direct import model_request, model_request_stream
from pydantic_ai.messages import ModelRequest, ModelResponse, TextPart, ToolReturnPart, UserPromptPart
from pydantic_ai.models import ModelRequestParameters
from pydantic_ai.usage import RequestUsage

from app.agent_engine.adapters import gemini_plan as adapter
from app.llm_config import gemini_plan as plan

WINDOWS = os.name == "nt"

# What the fake does on a turn, by the word in the conversation. The prompt
# arrives on stdin; the answer is one JSON envelope on stdout (the
# diagnostics of the program, if any, go to stderr).
FAKE = r'''
import json
import os
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
args = sys.argv[1:]
if args[:1] == ["--version"]:
    print("1.6.2 (Antigravity CLI)")
    sys.exit(0)
if args[:1] == ["usage"]:
    assert args == ["usage", "--json"]
    print(json.dumps({"status": "SUCCESS", "command": {"name": "usage", "data": {"groups": [
        {"name": "Gemini Models", "buckets": [
            {"name": "Pro", "remaining_fraction": 0.875, "window": "5h", "reset_time": "2070-01-01T10:00:00Z"},
            {"name": "Flash", "remaining_fraction": 0.97, "window": "weekly"},
        ]},
    ]}}}))
    sys.exit(0)

prompt = sys.stdin.read()
(HERE / "seen.json").write_text(json.dumps({
    "args": args,
    "prompt": prompt,
    "env_has_key": bool((os.environ.get("GEMINI_API_KEY") or "").strip()),
}), encoding="utf-8")


def envelope(status, response=None, error=None, usage=None):
    said = {"conversation_id": "c1", "status": status}
    said.update({"response": response} if response is not None else {})
    said.update({"error": error} if error else {})
    said.update({"usage": usage} if usage else {})
    print(json.dumps(said))


if "HANG" in prompt:
    time.sleep(60)
if "SIGNED_OUT" in prompt:
    print(json.dumps({"status": "ERROR", "error": "authentication required: no cached sign-in"}))
    sys.exit(1)
if "LIMIT" in prompt:
    print(json.dumps({"status": "ERROR", "error": "quota exhausted for this plan"}))
    sys.exit(3)
if "NO_RESULT" in prompt:
    sys.exit(1)
if "EXIT3" in prompt:
    sys.exit(3)
envelope("SUCCESS", "Hello from Antigravity.",
         usage={"input_tokens": 12, "output_tokens": 5, "total_tokens": 17})
'''


def fake_program(folder: Path) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    if WINDOWS:
        script = folder / "fake_agy.py"
        script.write_text(FAKE, encoding="utf-8")
        program = folder / "agy.cmd"
        program.write_text(f'@"{sys.executable}" "{script}" %*\r\n', encoding="utf-8")
    else:
        program = folder / "agy"
        program.write_text(f"#!{sys.executable}\n{FAKE}", encoding="utf-8")
        program.chmod(0o755)
    return program


@pytest.fixture
def fake(tmp_path, monkeypatch):
    plan.reset_for_tests()
    program = fake_program(tmp_path / "bin")
    monkeypatch.setenv(plan.PATH_SETTING, str(program))
    yield tmp_path / "bin"
    plan.reset_for_tests()


def seen(folder: Path) -> Dict[str, Any]:
    return json.loads((folder / "seen.json").read_text(encoding="utf-8"))


def ask(text: str, instructions: str = "Be brief.") -> List[Any]:
    return [ModelRequest(parts=[UserPromptPart(content=text)], instructions=instructions)]


def params() -> ModelRequestParameters:
    return ModelRequestParameters(function_tools=[])


# ==============================================================================
# THE PROGRAM, ITS ENVIRONMENT AND ITS SIGN-IN
# ==============================================================================


def test_the_environment_goes_to_agy_untouched(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-gemini-key-of-the-owner")
    monkeypatch.setenv("AGY_CLI_THEME", "dark")
    env = plan.environment()
    # A GEMINI_API_KEY the owner set is also a way the program accepts:
    # dropping it would cut the plan off, so the environment is passed as it is.
    assert env["GEMINI_API_KEY"] == "test-gemini-key-of-the-owner"
    assert env["AGY_CLI_THEME"] == "dark"


def test_the_program_is_found_by_its_setting_or_not_at_all(tmp_path, monkeypatch):
    monkeypatch.delenv(plan.PATH_SETTING, raising=False)
    monkeypatch.setenv("PATH", str(tmp_path / "empty"))
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))

    program = fake_program(tmp_path / "bin")
    monkeypatch.setenv(plan.PATH_SETTING, str(program))
    assert plan.cli_path() == str(program)

    # An explicit path that does not exist is "not installed", never another program.
    monkeypatch.setenv(plan.PATH_SETTING, str(tmp_path / "missing" / "agy"))
    assert plan.cli_path() is None
    problem = plan.config_issue(["architect"])
    assert problem is not None and problem[0] == "gemini_plan_missing"


async def test_the_check_sees_the_quota_without_starting_a_conversation(fake):
    status = await plan.check(refresh=True)
    assert status == {"installed": True, "version": "1.6.2", "signed_in": True, "error": None}
    assert plan.config_issue(["architect"]) is None
    # The quota the usage named: the windows of the plan (ADR-099).
    windows = plan.cached_windows()
    assert [window["name"] for window in windows] == ["Gemini Models · Pro", "Gemini Models · Flash"]
    assert windows[0]["used_percent"] == 12.5
    assert windows[0]["window_minutes"] == 300
    assert windows[0]["resets_in_seconds"] > 0
    assert windows[1]["window_minutes"] == 10_080
    shown = plan.status()
    assert [window["name"] for window in shown["windows"]] == [window["name"] for window in windows]
    assert shown["windows_at"] is not None


async def test_a_quota_that_refuses_is_signed_out(fake, monkeypatch, tmp_path):
    # The fake learns to refuse the quota: no sign-in cached.
    bin_folder = tmp_path / "bin"
    script = bin_folder / ("fake_agy.py" if WINDOWS else "agy")
    text = script.read_text(encoding="utf-8")
    script.write_text(
        text.replace(
            'if args[:1] == ["usage"]:',
            'if args[:1] == ["usage"] and os.environ.get("AGY_NO_SIGNIN"):\n'
            '    sys.stderr.write("error: authentication required\\n")\n'
            "    sys.exit(1)\n"
            'if args[:1] == ["usage"]:',
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv("AGY_NO_SIGNIN", "1")
    plan.forget_status()
    status = await plan.check(refresh=True)
    assert status["signed_in"] is False
    problem = plan.config_issue(["architect", "research"])
    assert problem is not None and problem[0] == "gemini_plan_signed_out"
    assert problem[2] == {"roles": "architect, research"}


async def test_a_quota_that_cannot_be_read_is_no_proof_of_a_sign_out(fake, monkeypatch):
    monkeypatch.setenv("PATH", str(fake))
    plan.forget_status()
    # The usage JSON is not one: the plan may still answer, no issue is raised.
    script = fake / ("fake_agy.py" if WINDOWS else "agy")
    script.write_text(
        script.read_text(encoding="utf-8").replace(
            'if args[:1] == ["usage"]:',
            'if args[:1] == ["usage"] and os.environ.get("AGY_BAD_USAGE"):\n'
            "    print('not json')\n"
            "    sys.exit(0)\n"
            'if args[:1] == ["usage"]:',
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv("AGY_BAD_USAGE", "1")
    status = await plan.check(refresh=True)
    assert status["signed_in"] is None
    assert status["error"] == "usage_not_json"
    assert plan.config_issue(["architect"]) is None


async def test_a_missing_program_is_not_installed(tmp_path, monkeypatch):
    plan.reset_for_tests()
    monkeypatch.setenv(plan.PATH_SETTING, str(tmp_path / "agy"))
    status = await plan.check(refresh=True)
    assert (status["installed"], status["signed_in"], status["error"]) == (False, False, None)
    assert plan.login_command() == "agy login"


# ==============================================================================
# A TURN
# ==============================================================================


async def test_a_turn_answers_with_the_plan_and_counts_its_tokens(fake):
    model = adapter.build_model("default", timeout=30)
    assert model.model_name == "gemini_plan:default"
    response = await model_request(model, ask("Say hello."), model_request_parameters=params())
    assert [part.content for part in response.parts if isinstance(part, TextPart)] == ["Hello from Antigravity."]
    assert response.usage == RequestUsage(input_tokens=12, output_tokens=5)

    given = seen(fake)
    args = given["args"]
    # The command is one headless turn in JSON, no slash commands; `default`
    # names no model: the program answers with its own.
    assert args[args.index("-p") + 1] == "--output-format"
    assert args[args.index("--output-format") + 1] == "json"
    assert "--disable-slash-commands" in args
    assert "--model" not in args
    assert "--dangerously-skip-permissions" not in args, "nothing is auto-approved"
    # The prompt arrives on stdin, with the system prompt at its head.
    assert given["prompt"].startswith("Be brief.")
    assert "[user]\nSay hello." in given["prompt"]

    pieces: List[str] = []
    async with model_request_stream(model, ask("Say hello."), model_request_parameters=params()) as stream:
        async for event in stream:
            started = getattr(event, "part", None)
            delta = getattr(getattr(event, "delta", None), "content_delta", None)
            if type(event).__name__ == "PartStartEvent" and isinstance(started, TextPart):
                pieces.append(started.content)
            elif delta:
                pieces.append(delta)
        final = stream.get()
    assert "".join(pieces) == "Hello from Antigravity."
    assert isinstance(final, ModelResponse)


async def test_a_named_model_is_this_turn_s_model_only(fake):
    model = adapter.build_model("gemini-4-neon-xhigh", timeout=30)
    await model_request(model, ask("Say hello."), model_request_parameters=params())
    args = seen(fake)["args"]
    assert args[args.index("--model") + 1] == "gemini-4-neon-xhigh"


async def test_the_conversation_is_written_out_as_one_prompt():
    messages = [
        ModelRequest(parts=[UserPromptPart(content=["What time is it?"])]),
        ModelResponse(parts=[TextPart(content="Let me look.")]),
        ModelRequest(parts=[ToolReturnPart("read_clock", {"time": "10:00"}, "c1")]),
    ]
    prompt = adapter.prompt_of(messages)
    assert "[user]\nWhat time is it?" in prompt
    assert "[you]\nLet me look." in prompt
    assert "[result of tool read_clock, call c1]" in prompt
    assert '{"time": "10:00"}' in prompt


@pytest.mark.parametrize(
    "word,kind",
    [("SIGNED_OUT", "signed_out"), ("LIMIT", "limit"), ("NO_RESULT", "error"), ("EXIT3", "limit")],
)
async def test_a_refused_turn_says_why(fake, word, kind):
    model = adapter.build_model("default", timeout=30)
    with pytest.raises(adapter.GeminiPlanError) as refused:
        await model_request(model, ask(word), model_request_parameters=params())
    assert refused.value.kind == kind
    assert "test-gemini-key" not in str(refused.value)
    limit = plan.status()["limit"]
    assert limit is not None and limit["kind"] == kind
    if kind == "signed_out":
        assert plan.cached_status() is None, "the next look asks the program again"


async def test_a_turn_that_hangs_is_stopped(fake):
    with pytest.raises(asyncio.TimeoutError):
        await adapter.run_turn("default", "", ask("HANG"), timeout=2)


async def test_no_program_no_turn(tmp_path, monkeypatch):
    plan.reset_for_tests()
    monkeypatch.setenv(plan.PATH_SETTING, str(tmp_path / "agy"))
    with pytest.raises(adapter.GeminiPlanError) as refused:
        await adapter.run_turn("default", "", ask("hi"), timeout=5)
    assert refused.value.kind == "not_installed"


async def test_a_success_forgot_the_last_refusal(fake):
    model = adapter.build_model("default", timeout=30)
    with pytest.raises(adapter.GeminiPlanError):
        await model_request(model, ask("LIMIT"), model_request_parameters=params())
    assert plan.status()["limit"] is not None
    await model_request(model, ask("Say hello."), model_request_parameters=params())
    assert plan.status()["limit"] is None
