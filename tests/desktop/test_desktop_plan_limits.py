"""
@file tests/desktop/test_desktop_plan_limits.py
@description The five-hour and weekly windows of the Claude and ChatGPT
plans, read between runs (ADR-120), on the system the desktop app runs on.

- **Claude**, on the real engine with PostgreSQL and a fake `claude` (a
  `.cmd` on Windows): ÆHub asks Claude Code itself with the Agent SDK's
  `get_usage` control request, never with a credential of its own. The
  windows reach the card before any run, in English and Italian, with the
  weekly windows per model told apart; the answer is cached; an account
  without plan limits, a program that answers garbage, and Claude Code
  signed out all leave the card working with no window.
- **ChatGPT**, in the engine's own code against a real HTTP server on
  127.0.0.1 standing in for chatgpt.com: the request carries the plan's
  token, the account id from the ID token and Codex's client headers; the
  primary and secondary windows are read with their length and reset;
  impossible numbers are clamped; a refusal, an error page, JSON of another
  shape or a closed port give no window and back off; a sign-in without an
  account id is never sent. SETTINGS'
  limits list the plan as "ok" with both windows.

Needs PostgreSQL with pgvector for the Claude part; the browser part needs
the static export (frontend/out) and Playwright's Chromium
(AEHUB_BROWSER_SMOKE=1 makes them required).
"""

from __future__ import annotations

import asyncio
import base64
import json
import socket
import threading
import time
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable, Dict, Iterator, List, Optional

import desktop_harness as harness
import pytest
from desktop_browser import browser_page
from test_desktop_claude_code import fake_claude, plan_env, set_state

from app.core import split_secret
from app.llm_config import chatgpt_plan, provider_limits

ACCOUNT = "acct-1234"


def _iso(seconds: float) -> str:
    return (datetime.now(timezone.utc) + timedelta(seconds=seconds)).isoformat().replace("+00:00", "Z")


def claude_usage() -> Dict[str, Any]:
    # Made when a test asks: in the full suite the file is imported minutes earlier.
    return {
        "five_hour": {"utilization": 24, "utilization_precise": 24.5, "resets_at": _iso(7200)},
        "seven_day": {"utilization": 61, "resets_at": _iso(3 * 86400)},
        "seven_day_sonnet": {"utilization": 92, "resets_at": None},
        "extra_usage": {"is_enabled": False},
    }


def usage_calls(folder: Path) -> List[Dict[str, Any]]:
    path = folder / "usage_calls.jsonl"
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


# CLAUDE: ASKED TO CLAUDE CODE, NEVER WITH A CREDENTIAL OF ÆHUB


@harness.requires_engine()
def test_claude_windows_between_runs(tmp_path):
    folder = tmp_path / "claude-code"
    program = fake_claude(folder, signed_in=True)
    set_state(folder, usage=claude_usage())

    with harness.FakeModelServer() as model:
        engine = harness.Engine(tmp_path / "app", model, harness.EXPORT, env=plan_env(program))
        with harness.running_engine(engine), engine.client() as client:
            harness.onboard_client(client)
            status = client.get("/api/models/claude-code", params={"refresh": "true"}).json()
            windows = {window["name"]: window for window in status["windows"]}
            assert set(windows) == {"five_hour", "seven_day", "seven_day_sonnet"}, status
            assert windows["five_hour"]["used_percent"] == 24.5, "the precise value wins"
            assert windows["five_hour"]["window_minutes"] == 300
            assert 7000 < windows["five_hour"]["resets_in_seconds"] <= 7200
            assert windows["seven_day"]["used_percent"] == 61.0
            assert windows["seven_day"]["window_minutes"] == 10080
            assert windows["seven_day_sonnet"]["resets_in_seconds"] is None
            assert status["windows_at"] is not None

            # Claude Code reads claude.ai itself: ÆHub's key never reaches it.
            calls = usage_calls(folder)
            assert len(calls) == 1, calls
            assert calls[0] == {"api_key": False, "entrypoint": "aehub", "builtin_tools": "", "persist": False}

            # Cached: the card's next look does not start Claude Code again.
            client.get("/api/models/claude-code")
            assert len(usage_calls(folder)) == 1

            limits = client.get("/api/settings/provider-limits").json()["providers"]
            plan = next(entry for entry in limits if entry["provider"] == "claude_code")
            assert plan["state"] == "ok", plan
            assert {window["name"] for window in plan["windows"]} == set(windows)


@harness.requires_engine()
@pytest.mark.parametrize("usage", [None, "garbage"], ids=["no-plan-limits", "garbage-answer"])
def test_claude_windows_missing(tmp_path, usage):
    folder = tmp_path / "claude-code"
    program = fake_claude(folder, signed_in=True)
    set_state(folder, usage=usage)

    with harness.FakeModelServer() as model:
        engine = harness.Engine(tmp_path / "app", model, harness.EXPORT, env=plan_env(program))
        with harness.running_engine(engine), engine.client() as client:
            harness.onboard_client(client)
            status = client.get("/api/models/claude-code", params={"refresh": "true"}).json()
            assert status["check"]["plan"] is True, "the plan still works"
            assert status["windows"] == []
            assert len(usage_calls(folder)) == 1
            # Backed off: a refresh right after does not ask again.
            client.get("/api/models/claude-code", params={"refresh": "true"})
            assert len(usage_calls(folder)) == 1


@harness.requires_engine()
def test_claude_signed_out_is_not_asked(tmp_path):
    folder = tmp_path / "claude-code"
    program = fake_claude(folder, signed_in=False)
    set_state(folder, usage=claude_usage())

    with harness.FakeModelServer() as model:
        engine = harness.Engine(tmp_path / "app", model, harness.EXPORT, env=plan_env(program))
        with harness.running_engine(engine), engine.client() as client:
            harness.onboard_client(client)
            status = client.get("/api/models/claude-code", params={"refresh": "true"}).json()
            assert status["check"]["plan"] is False
            assert status["windows"] == []
            assert usage_calls(folder) == [], "Claude Code was asked while signed out"


@harness.requires_engine()
@harness.requires_browser()
@harness.window_sizes(tall=True)
def test_claude_windows_on_the_card(tmp_path, language, size):
    from playwright.sync_api import expect

    folder = tmp_path / "claude-code"
    program = fake_claude(folder, signed_in=True)
    set_state(folder, usage=claude_usage())
    it = language == "it"
    title = "Piano Claude (Claude Code)" if it else "Claude plan (Claude Code)"
    lines = (
        ["5 ore: 25% usato", "Settimana: 61% usato", "Settimana · Sonnet: 92% usato"]
        if it
        else ["5 hours: 25% used", "Week: 61% used", "Week · Sonnet: 92% used"]
    )

    with harness.FakeModelServer() as model:
        engine = harness.Engine(tmp_path / "app", model, harness.EXPORT, env=plan_env(program))
        with harness.running_engine(engine):
            with browser_page(language, size, init_script=harness.AGENT_ON) as (_, page):
                put = harness.onboard_page(page, engine)
                put("/api/settings", {"values": {"AEHUB_UI_LANGUAGE": language}})
                page.goto(f"{engine.origin}/control-plane/settings")
                card = page.get_by_role("region", name=title)
                # No run yet: the windows come from Claude Code's own answer.
                for line in lines:
                    expect(card.get_by_role("progressbar", name=line, exact=True)).to_be_visible(timeout=30_000)
                expect(card.locator("progress")).to_have_count(3)
                width = page.evaluate("() => document.documentElement.scrollWidth")
                assert width <= size[0], width
                # Every bar spans its panel, thin; a window near its end is red.
                bars = card.locator("progress").evaluate_all(
                    """(bars) => bars.map((bar) => {
                        const row = bar.parentElement.getBoundingClientRect();
                        const box = bar.getBoundingClientRect();
                        return { gap: row.width - box.width, height: box.height, level: bar.parentElement.dataset.level };
                    })"""
                )
                assert all(abs(bar["gap"]) <= 1 and bar["height"] == 6 for bar in bars), bars
                assert [bar.get("level") for bar in bars] == [None, None, "high"], bars
                # Nothing of the card is cut at its right edge.
                past = card.evaluate(
                    """(card) => {
                        const edge = card.getBoundingClientRect().right;
                        return [...card.querySelectorAll("*")]
                            .filter((item) => item.getBoundingClientRect().right > edge - 1)
                            .map((item) => item.className);
                    }"""
                )
                assert past == [], past
                # A window tall enough that the sticky navigation covers nothing.
                page.set_viewport_size({"width": size[0], "height": 1800})
                card.evaluate("(element) => element.scrollIntoView({ block: 'center' })")
                card.screenshot(path=str(tmp_path / f"claude-limits-{language}.png"))


# CHATGPT: THE USAGE ENDPOINT THE CODEX CLI USES


def _jwt(claims: Dict[str, Any]) -> str:
    def part(value: Dict[str, Any]) -> str:
        return base64.urlsafe_b64encode(json.dumps(value).encode()).decode().rstrip("=")

    return f"{part({'alg': 'none'})}.{part(claims)}.sig"


def _connect(account: Optional[str] = ACCOUNT, expires_in: float = 3600) -> None:
    auth = {"chatgpt_account_id": account} if account else {}
    split_secret.write_secret(
        chatgpt_plan.SECRET,
        json.dumps(
            {
                "client_id": "oaiapp_test",
                "access_token": _jwt({"exp": time.time() + expires_in}),
                "refresh_token": "r",
                "id_token": _jwt({"email": "owner@example.org", "https://api.openai.com/auth": auth}),
                "scope": "openid email chatgpt.tokens.use.direct",
            }
        ),
    )


class _ChatGPT:
    """chatgpt.com's usage endpoint on 127.0.0.1: answers what `reply` says, records the headers."""

    def __init__(self, reply: Callable[[], tuple[int, str]]) -> None:
        self.requests: List[Dict[str, str]] = []
        requests, answer = self.requests, reply

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:  # noqa: N802 - http.server's name
                requests.append({"path": self.path, **{key.lower(): value for key, value in self.headers.items()}})
                status, body = answer()
                data = body.encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *args: Any) -> None:
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.server.server_address[1]}/backend-api/wham/usage"

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()


def chatgpt_usage() -> Dict[str, Any]:
    # As above: its reset is a moment from now.
    return {
        "plan_type": "plus",
        "rate_limit": {
            "allowed": True,
            "limit_reached": False,
            "primary_window": {"used_percent": 37, "limit_window_seconds": 18000, "reset_after_seconds": 5400},
            "secondary_window": {"used_percent": 8.25, "limit_window_seconds": 604800, "reset_at": time.time() + 86400},
        },
    }


@pytest.fixture
def plan(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setattr("app.core.vault.key_store", lambda: None)
    split_secret._memory.clear()
    chatgpt_plan._state.windows, chatgpt_plan._state.windows_at = {}, None
    chatgpt_plan.reset_usage_for_tests()
    provider_limits.clear()
    yield
    split_secret._memory.clear()
    chatgpt_plan._state.windows, chatgpt_plan._state.windows_at = {}, None
    chatgpt_plan.reset_usage_for_tests()
    provider_limits.clear()


def _serve(monkeypatch: pytest.MonkeyPatch, reply: Callable[[], tuple[int, str]]) -> _ChatGPT:
    server = _ChatGPT(reply)
    monkeypatch.setenv(chatgpt_plan.USAGE_URL_SETTING, server.url)
    return server


def test_chatgpt_windows_like_codex(plan, monkeypatch):
    server = _serve(monkeypatch, lambda: (200, json.dumps(chatgpt_usage())))
    try:
        _connect()
        assert asyncio.run(chatgpt_plan.read_usage()) is True
        sent = server.requests[0]
        assert sent["path"] == "/backend-api/wham/usage"
        assert sent["authorization"].startswith("Bearer ") and sent["chatgpt-account-id"] == ACCOUNT
        assert sent["originator"] == "codex_cli_rs" and sent["user-agent"].startswith("codex_cli_rs/")

        status = chatgpt_plan.status()
        windows = {window["name"]: window for window in status["windows"]}
        assert windows["primary"] == {
            "name": "primary",
            "used_percent": 37.0,
            "window_minutes": 300,
            "resets_in_seconds": 5400,
        }
        assert windows["secondary"]["window_minutes"] == 10080
        assert 86000 < windows["secondary"]["resets_in_seconds"] <= 86400
        assert status["windows_at"] is not None

        # Cached for a few minutes; `refresh` asks again.
        assert asyncio.run(chatgpt_plan.read_usage()) is False
        assert len(server.requests) == 1
        assert asyncio.run(chatgpt_plan.read_usage(refresh=True)) is True
        assert len(server.requests) == 2

        # SETTINGS' limits: the plan is "ok" with both windows.
        entries = asyncio.run(provider_limits.limits(refresh=True))
        entry = next(entry for entry in entries if entry["provider"] == "chatgpt")
        assert entry["state"] == "ok", entry
        assert [window["name"] for window in entry["windows"]] == ["primary", "secondary"]
    finally:
        server.close()


def test_chatgpt_impossible_numbers_are_clamped(plan, monkeypatch):
    odd = {
        "rate_limit": {
            "primary_window": {"used_percent": 140, "limit_window_seconds": -5, "reset_after_seconds": -30},
            "secondary_window": {"used_percent": -3, "limit_window_seconds": "weekly"},
        }
    }
    server = _serve(monkeypatch, lambda: (200, json.dumps(odd)))
    try:
        _connect()
        assert asyncio.run(chatgpt_plan.read_usage()) is True
        windows = {window["name"]: window for window in chatgpt_plan.status()["windows"]}
        assert windows["primary"]["used_percent"] == 100.0
        assert windows["primary"]["window_minutes"] is None
        assert windows["primary"]["resets_in_seconds"] == 0
        assert windows["secondary"]["used_percent"] == 0.0
    finally:
        server.close()


@pytest.mark.parametrize(
    "answer",
    [
        (401, '{"detail": "Unauthorized"}'),
        (403, "<html>Cloudflare</html>"),
        (200, "not json"),
        (200, '{"rate_limit": {"primary_window": {"used_percent": "a lot"}}}'),
        (200, '{"plan_type": "plus"}'),
    ],
    ids=["refused", "error-page", "not-json", "bad-number", "other-shape"],
)
def test_chatgpt_no_windows_and_back_off(plan, monkeypatch, answer):
    server = _serve(monkeypatch, lambda: answer)
    try:
        _connect()
        chatgpt_plan._state.windows = {"primary": chatgpt_plan.UsageWindow(name="primary", used_percent=5.0)}
        assert asyncio.run(chatgpt_plan.read_usage()) is False
        assert chatgpt_plan.usage_error() is not None
        # The last good values stay; the next refresh waits for the back-off.
        assert [window["name"] for window in chatgpt_plan.status()["windows"]] == ["primary"]
        assert asyncio.run(chatgpt_plan.read_usage(refresh=True)) is False
        assert len(server.requests) == 1
    finally:
        server.close()


def test_chatgpt_offline(plan, monkeypatch):
    with socket.socket() as closed:
        closed.bind(("127.0.0.1", 0))
        port = closed.getsockname()[1]
    monkeypatch.setenv(chatgpt_plan.USAGE_URL_SETTING, f"http://127.0.0.1:{port}/backend-api/wham/usage")
    _connect()
    assert asyncio.run(chatgpt_plan.read_usage()) is False
    assert chatgpt_plan.usage_error() == "ConnectError"
    assert chatgpt_plan.status()["windows"] == []


def test_chatgpt_without_account_id_is_never_sent(plan, monkeypatch):
    server = _serve(monkeypatch, lambda: (200, json.dumps(chatgpt_usage())))
    try:
        _connect(account=None)
        assert asyncio.run(chatgpt_plan.read_usage()) is False
        assert chatgpt_plan.usage_error() == "no_account"
        assert server.requests == []
    finally:
        server.close()
