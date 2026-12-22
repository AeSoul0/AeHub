"""
@file tests/desktop/test_desktop_claude_code.py
@description The owner's Claude plan through Claude Code, and Mistral, as
model providers of the desktop app (ADR-100).

The real engine on real PostgreSQL, with a fake `claude` program in place
of the one the owner installs (a `.cmd` on Windows, as npm installs it). The
fake speaks Claude Code's stream-json protocol and records what it was given.

- signed in with the plan: a run answers through Claude Code, its tool call
  goes through ÆHub's Gateway (the approval), never runs inside Claude Code;
  ÆHub's Anthropic API key and the variables of a Claude Code session that
  started ÆHub are not passed on; the plan's windows reach SETTINGS;
- the plan's limit reached: the run moves to the next model of the chain,
  SETTINGS says the limit was reached;
- signed out on the way: the configuration check says so;
- SETTINGS, in a browser: Claude Code installed but signed out, "Sign in"
  launches the provider browser sign-in without a terminal,
  the card follows by itself, the roles offer the plan, the Nucleo answers;
- Claude Code missing: the card says so, in Italian, with no Sign in;
- Mistral with its key: a run answers through Mistral's API (a fake).

Needs PostgreSQL with pgvector; the browser parts need the static export
(frontend/out) and Playwright's Chromium (AEHUB_BROWSER_SMOKE=1 makes them
required).
"""

from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path
from typing import Any, Dict, List

import pytest
from desktop_browser import launch_chromium

sys.path.insert(0, str(Path(__file__).resolve().parent))
from desktop_harness import (  # noqa: E402 - the folder is put on the path above
    AGENT_ON,
    ANSWER,
    AVAILABLE,
    BROWSER_REASON,
    CRITIC,
    EXPORT,
    WORKER,
    Engine,
    FakeModelServer,
    approved_run,
    browser_ready,
    configure_models,
    require_or_skip_reason,
    running_engine,
)

WINDOWS = os.name == "nt"
API_KEY = "test-anthropic-key-never-for-claude-code"
PLAN_ANSWER = "Answered through your Claude plan."

FAKE_CLAUDE = r"""
import json
import os
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
STATE = HERE / "state.json"
LOG = HERE / "calls.jsonl"
ANSWER = __ANSWER__


def state():
    return json.loads(STATE.read_text(encoding="utf-8")) if STATE.exists() else {}


def out(event):
    sys.stdout.write(json.dumps(event) + "\n")
    sys.stdout.flush()


args = sys.argv[1:]
if args[:1] == ["--version"]:
    print("2.1.346 (Claude Code)")
    sys.exit(0)
if args[:2] == ["auth", "status"]:
    method = state().get("method")
    print(json.dumps({"loggedIn": bool(method), "authMethod": method or "none"}))
    sys.exit(0)
if args[:2] == ["auth", "login"]:
    current = state()
    current.update(method="claude.ai", login_args=args)
    STATE.write_text(json.dumps(current), encoding="utf-8")
    print("Login successful.")
    sys.exit(0)

# One model turn.
current = state()
message = json.loads(sys.stdin.readline())
text = message["message"]["content"][0]["text"]
server = json.loads(Path(args[args.index("--mcp-config") + 1]).read_text(encoding="utf-8"))["mcpServers"]["aehub"]
tools = [tool["name"] for tool in json.loads(Path(server["args"][-1]).read_text(encoding="utf-8"))]
system = Path(args[args.index("--system-prompt-file") + 1]).read_text(encoding="utf-8")
with LOG.open("a", encoding="utf-8") as log:
    log.write(json.dumps({
        "api_key": "ANTHROPIC_API_KEY" in os.environ or "ANTHROPIC_AUTH_TOKEN" in os.environ,
        "host_session": "CLAUDECODE" in os.environ or "CLAUDE_CODE_SESSION_ID" in os.environ,
        "entrypoint": os.environ.get("CLAUDE_CODE_ENTRYPOINT"),
        "model": args[args.index("--model") + 1],
        "builtin_tools": args[args.index("--tools") + 1],
        "persist": "--no-session-persistence" not in args,
        "tools": tools,
        "system": len(system),
        "cwd_empty_of_project": not (Path.cwd() / "backend").exists(),
    }) + "\n")

if not current.get("method"):
    out({"type": "result", "subtype": "success", "is_error": True, "api_error_status": 401,
         "result": "Not logged in · Please run /login"})
    sys.exit(1)
if current.get("limit"):
    out({"type": "rate_limit_event", "rate_limit_info": {
        "status": "rejected", "rateLimitType": "five_hour", "utilization": 1.0, "resetsAt": time.time() + 3600}})
    out({"type": "result", "subtype": "success", "is_error": True, "api_error_status": 429,
         "result": "Claude AI usage limit reached"})
    sys.exit(1)

out({"type": "system", "subtype": "init", "tools": ["mcp__aehub__" + name for name in tools]})
out({"type": "rate_limit_event", "rate_limit_info": {
    "status": "allowed", "rateLimitType": "five_hour", "utilization": 0.42, "resetsAt": time.time() + 7200}})
if "Run echo hello" in text and "[result of tool" not in text:
    out({"type": "assistant", "message": {"content": [{
        "type": "tool_use", "id": "toolu_1", "name": "mcp__aehub__execute_shell_script",
        "input": {"command": "echo hello"}}]}})
    out({"type": "result", "subtype": "success", "is_error": False, "usage": {"input_tokens": 50, "output_tokens": 9}})
else:
    answer = __DONE__ if "[result of tool" in text else ANSWER
    for piece in (answer[:12], answer[12:]):
        out({"type": "stream_event", "event": {"type": "content_block_delta", "index": 0,
             "delta": {"type": "text_delta", "text": piece}}})
    out({"type": "assistant", "message": {"content": [{"type": "text", "text": answer}]}})
    out({"type": "result", "subtype": "success", "is_error": False, "usage": {"input_tokens": 80, "output_tokens": 12}})
"""

def fake_claude(folder: Path, signed_in: bool) -> Path:
    """The fake program, as the installer (POSIX) or npm (Windows) leaves it."""
    folder.mkdir(parents=True, exist_ok=True)
    script = folder / "fake_claude.py"
    script.write_text(
        FAKE_CLAUDE.replace("__ANSWER__", repr(PLAN_ANSWER)).replace("__DONE__", repr(ANSWER)), encoding="utf-8"
    )
    if signed_in:
        (folder / "state.json").write_text(json.dumps({"method": "claude.ai"}), encoding="utf-8")
    if WINDOWS:
        program = folder / "claude.cmd"
        program.write_text(f'@"{sys.executable}" "{script}" %*\r\n', encoding="utf-8")
    else:
        program = folder / "claude"
        program.write_text(f"#!{sys.executable}\n" + script.read_text(encoding="utf-8"), encoding="utf-8")
        program.chmod(0o755)
    return program


def state_of(folder: Path) -> Dict[str, Any]:
    path = folder / "state.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def set_state(folder: Path, **values: Any) -> None:
    current = state_of(folder)
    current.update(values)
    for name, value in values.items():
        if value is None:
            current.pop(name, None)
    (folder / "state.json").write_text(json.dumps(current), encoding="utf-8")


def calls_of(folder: Path) -> List[Dict[str, Any]]:
    path = folder / "calls.jsonl"
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def plan_env(program: Path) -> Dict[str, str]:
    env = {
        "AEHUB_CLAUDE_CODE_PATH": str(program),
        # ÆHub's own Anthropic key, and a Claude Code session that started
        # ÆHub: neither may reach the plan's turns.
        "ANTHROPIC_API_KEY": API_KEY,
        "CLAUDECODE": "1",
        "CLAUDE_CODE_SESSION_ID": "outer-session",
    }
    return env


def use_plan(put: Any, first: str = "claude_code:sonnet") -> Dict[str, Any]:
    """The implementers on the plan, the local model after it; the Critic stays local."""
    roles = {role: [first, f"local:{WORKER}"] for role in ("architect", "research", "fast_worker", "triage")}
    roles["critic"] = [f"local:{CRITIC}"]
    answer: Dict[str, Any] = put("/api/settings", {"values": {"AEHUB_MODEL_ROLES": json.dumps(roles)}})
    return answer


# ==============================================================================
# THE PLAN ANSWERS, ITS TOOLS GO THROUGH THE GATEWAY, ITS LIMIT MOVES THE RUN
# ==============================================================================


@pytest.mark.skipif(not AVAILABLE, reason=require_or_skip_reason())
def test_a_run_on_the_claude_plan(tmp_path):
    folder = tmp_path / "claude-code"
    program = fake_claude(folder, signed_in=True)

    with FakeModelServer() as model:
        engine = Engine(tmp_path / "app", model, EXPORT, env=plan_env(program))
        with running_engine(engine), engine.client() as client:

            def put(path: str, body: Dict[str, Any]) -> Any:
                return client.put(path, json=body).json()

            configure_models(put, lambda path: client.post(path).json())
            status = client.get("/api/models/claude-code", params={"refresh": "true"}).json()
            assert status["check"] == {
                "installed": True,
                "version": "2.1.346",
                "signed_in": True,
                "auth_method": "claude.ai",
                "plan": True,
                "error": None,
            }
            configured = use_plan(put)
            assert configured["ready"] is True, configured["issues"]
            assert configured["providers"]["claude_code"] == {"key": True, "needs_key": False}

            # 1. Signed in: the plan answers, the shell call waits for the owner.
            run = approved_run(client)
            assert run["status"] == "completed", run
            calls = calls_of(folder)
            assert len(calls) >= 2, calls
            assert all(call["model"] == "sonnet" for call in calls)
            assert not any(call["api_key"] for call in calls), "ÆHub's API key reached Claude Code"
            assert not any(call["host_session"] for call in calls), "the outer session leaked"
            assert all(call["entrypoint"] == "aehub" for call in calls)
            assert all(call["builtin_tools"] == "" for call in calls), "no built-in tool"
            assert not any(call["persist"] for call in calls), "nothing kept on disk"
            assert all("execute_shell_script" in call["tools"] for call in calls)
            assert all(call["system"] > 0 for call in calls)
            assert all(call["cwd_empty_of_project"] for call in calls)
            worker_turns = [body for body in model.requests if body["model"] != CRITIC]
            assert worker_turns == [], "the local model was not needed"

            status = client.get("/api/models/claude-code").json()
            assert [window["name"] for window in status["windows"]] == ["five_hour"]
            assert status["windows"][0]["used_percent"] == 42.0
            assert status["limit"] is None
            limits = client.get("/api/settings/provider-limits", params={"refresh": "true"}).json()["providers"]
            plan = next(entry for entry in limits if entry["provider"] == "claude_code")
            assert plan["state"] == "ok" and plan["manage_url"] == "https://claude.ai/settings/usage"

            # 2. The plan's limit: the chain's next model takes the run on.
            set_state(folder, limit=True)
            run = approved_run(client)
            assert run["status"] == "completed", run
            assert any(body["model"] == WORKER for body in model.requests), "the run moved on"
            status = client.get("/api/models/claude-code").json()
            assert status["limit"]["kind"] == "limit", status
            limits = client.get("/api/settings/provider-limits", params={"refresh": "true"}).json()["providers"]
            plan = next(entry for entry in limits if entry["provider"] == "claude_code")
            assert (plan["state"], plan["reason"]) == ("limited", "claude_limited")

            # 3. Signed out on the way: the configuration check says so.
            set_state(folder, limit=None, method=None)
            status = client.get("/api/models/claude-code", params={"refresh": "true"}).json()
            assert status["check"]["plan"] is False
            issues = {issue["code"] for issue in client.get("/api/settings").json()["issues"]}
            assert "claude_code_signed_out" in issues, issues

            # Only the owner may open a terminal; a missing program is a 404 there.
            log = engine.log.read_text(encoding="utf-8", errors="replace")
            assert API_KEY not in log


# ==============================================================================
# SETTINGS: SIGN IN, THE CARD FOLLOWS, THE ROLES OFFER IT, THE NUCLEO ANSWERS
# ==============================================================================


@pytest.mark.skipif(not AVAILABLE, reason=require_or_skip_reason())
@pytest.mark.skipif(not browser_ready(), reason=BROWSER_REASON)
def test_signing_in_from_settings(tmp_path):
    from playwright.sync_api import expect, sync_playwright

    folder = tmp_path / "claude-code"
    program = fake_claude(folder, signed_in=False)

    with FakeModelServer() as model:
        engine = Engine(tmp_path / "app", model, EXPORT, env=plan_env(program))
        with running_engine(engine), sync_playwright() as playwright:
            browser = launch_chromium(playwright)
            context = browser.new_context(viewport={"width": 1280, "height": 860})
            context.add_init_script(AGENT_ON)
            page = context.new_page()
            try:
                page.goto(engine.launch_url)
                page.wait_for_url(f"{engine.origin}/control-plane**")

                def put(path: str, body: Dict[str, Any]) -> Any:
                    return context.request.put(f"{engine.origin}{path}", data=body).json()

                configure_models(put, lambda path: context.request.post(f"{engine.origin}{path}").json())
                page.goto(f"{engine.origin}/control-plane/settings")
                card = page.get_by_role("region", name="Claude plan (Claude Code)")
                expect(card.get_by_text("Claude Code 2.1.346 is installed, but not signed in")).to_be_visible(
                    timeout=30_000
                )
                providers = page.get_by_role("combobox", name="Provider 1 of Architect")
                expect(providers.locator("option", has_text="Claude plan (Claude Code)")).to_have_count(0)

                card.get_by_role("button", name="Continue with Claude").click()
                expect(card.get_by_text("Using Claude plan · Claude Code 2.1.346")).to_be_visible(timeout=30_000)
                assert state_of(folder)["login_args"] == ["auth", "login", "--claudeai"]
                expect(card.get_by_role("button", name="Continue with Claude")).to_have_count(0)
                # The roles offer the plan now that it is signed in.
                expect(providers.locator("option", has_text="Claude plan (Claude Code)")).to_have_count(
                    1, timeout=15_000
                )
                configured = use_plan(put)
                assert configured["ready"] is True, configured["issues"]
                page.goto(f"{engine.origin}/")
                command = page.get_by_role("textbox", name="Command")
                expect(command).to_be_editable(timeout=30_000)
                command.fill("What does my plan answer?")
                page.get_by_role("button", name="SEND").click()
                conversation = page.get_by_role("complementary", name="Conversation")
                on_screen = page.locator(":not([data-testid=answer-announcement])")
                expect(conversation.get_by_text(PLAN_ANSWER).and_(on_screen)).to_be_visible(timeout=60_000)
                assert calls_of(folder), "the answer came through Claude Code"

                # The plan's window, as Claude Code reported it during the turn.
                page.goto(f"{engine.origin}/control-plane/settings")
                expect(card.get_by_text("5 hours · 42% used")).to_be_visible(timeout=30_000)
                card.scroll_into_view_if_needed()
                card.screenshot(path=str(tmp_path / "claude-code-card-1280.png"))
            finally:
                context.close()
                browser.close()


@pytest.mark.skipif(not AVAILABLE, reason=require_or_skip_reason())
@pytest.mark.skipif(not browser_ready(), reason=BROWSER_REASON)
def test_claude_code_missing(tmp_path):
    from playwright.sync_api import expect, sync_playwright

    missing = tmp_path / "nowhere" / ("claude.cmd" if WINDOWS else "claude")
    with FakeModelServer() as model:
        engine = Engine(tmp_path / "app", model, EXPORT, env=plan_env(missing))
        with running_engine(engine), sync_playwright() as playwright:
            browser = launch_chromium(playwright)
            context = browser.new_context(viewport={"width": 360, "height": 780}, locale="it-IT")
            context.add_init_script("try { localStorage.setItem('aehub.language', 'it'); } catch (e) {}")
            context.add_init_script(AGENT_ON)
            page = context.new_page()
            try:
                page.goto(engine.launch_url)
                page.wait_for_url(f"{engine.origin}/control-plane**")

                def put(path: str, body: Dict[str, Any]) -> Any:
                    return context.request.put(f"{engine.origin}{path}", data=body).json()

                configure_models(put, lambda path: context.request.post(f"{engine.origin}{path}").json())
                put("/api/settings", {"values": {"AEHUB_UI_LANGUAGE": "it"}})
                configured = use_plan(put)
                assert "claude_code_missing" in {issue["code"] for issue in configured["issues"]}
                login = context.request.post(f"{engine.origin}/api/models/claude-code/login", data={})
                assert login.status == 404

                page.goto(f"{engine.origin}/control-plane/settings")
                card = page.get_by_role("region", name="Piano Claude (Claude Code)")
                expect(card.get_by_text("Claude Code non è installato su questo computer.")).to_be_visible(
                    timeout=30_000
                )
                expect(card.get_by_role("link", name="Come installarlo")).to_have_attribute(
                    "href", "https://code.claude.com/docs/en/setup"
                )
                expect(card.get_by_role("button", name="Continua con Claude")).to_have_count(0)
                # The card fits the narrowest window: nothing wider than the page.
                width = page.evaluate("() => document.documentElement.scrollWidth")
                assert width <= 360, width
                card.scroll_into_view_if_needed()
                card.screenshot(path=str(tmp_path / "claude-code-card-360-it.png"))
            finally:
                context.close()
                browser.close()


# ==============================================================================
# MISTRAL WITH ITS KEY
# ==============================================================================


@pytest.mark.skipif(not AVAILABLE, reason=require_or_skip_reason())
def test_a_run_on_mistral(tmp_path):
    with FakeModelServer() as model:
        mistral_url = model.base_url.removesuffix("/v1")
        engine = Engine(
            tmp_path / "app",
            model,
            EXPORT,
            env={"MISTRAL_API_KEY": "mistral-test-key", "MISTRAL_BASE_URL": mistral_url},
        )
        with running_engine(engine), engine.client() as client:

            def put(path: str, body: Dict[str, Any]) -> Any:
                return client.put(path, json=body).json()

            configure_models(put, lambda path: client.post(path).json())
            configured = use_plan(put, first=f"mistral:{WORKER}")
            assert configured["ready"] is True, configured["issues"]
            assert configured["providers"]["mistral"]["key"] is True
            started = time.monotonic()
            run = approved_run(client)
            assert run["status"] == "completed", run
            assert time.monotonic() - started < 180
            assert any(body["model"] == WORKER for body in model.requests)
            limits = client.get("/api/settings/provider-limits", params={"refresh": "true"}).json()["providers"]
            mistral = next(entry for entry in limits if entry["provider"] == "mistral")
            assert (mistral["state"], mistral["reason"]) == ("unavailable", "no_balance_endpoint")
            assert "mistral-test-key" not in engine.log.read_text(encoding="utf-8", errors="replace")
