"""
@file tests/desktop/test_desktop_provider_limits.py
@description What is left of each provider (ADR-099), on the system the
desktop app runs on (Windows and Linux), where it goes wrong:

- **offline**: OpenRouter unreachable (a closed port on this machine, a
  server that never answers), with the other providers still listed;
- **an expired or refused key**: OpenRouter's 401/403, a ChatGPT sign-in
  OpenAI ended, a plan sign-in without plan use;
- **a provider with no official endpoint**: OpenAI, Groq and Gemini credit,
  the ChatGPT plan's windows before an answer carried them, Anthropic's
  credit: "not available", never a guess;
- **an unexpected answer**: an error page, text that is not JSON, JSON of
  another shape, negative or impossible numbers, Anthropic headers that do
  not parse;
- the keyring: a ChatGPT sign-in that cannot be read, a key pasted with a
  new line;
- the official Anthropic SDK, for real, with the network replaced by its
  answer: the rate limits it reports are kept, and the adapter's client
  keeps them;
- the cache, and the route SETTINGS calls.

OpenRouter is a real HTTP server on 127.0.0.1 (real sockets, as on the
owner's PC), or httpx's MockTransport for the shapes.
"""

from __future__ import annotations

import json
import os
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Callable, Dict, Iterator, List, Optional, Tuple

import httpx
import httpx2
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api import settings as settings_api
from app.core import split_secret
from app.core.security import resolve_principal
from app.llm_config import chatgpt_plan, claude_code, gemini_plan, provider_limits, vibe

# The plans used through a program on this machine (Claude Code, Mistral
# Vibe, Gemini CLI): a test never sees the ones installed where it runs.
CLI_PLANS = (claude_code, vibe, gemini_plan)

KEYS = (
    "OPENAI_API_KEY",
    "OPENROUTER_API_KEY",
    "GROQ_API_KEY",
    "ANTHROPIC_API_KEY",
    "GEMINI_API_KEY",
    "MISTRAL_API_KEY",
)

KEY_ANSWER = {
    "data": {
        "label": "sk-or-v1-abc...xyz",
        "limit": 20,
        "limit_remaining": 12.5,
        "limit_reset": "monthly",
        "usage": 7.5,
        "usage_daily": 0.4,
        "usage_weekly": 2,
        "usage_monthly": 7.5,
        "is_free_tier": False,
    }
}


@pytest.fixture(autouse=True)
def clean(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    # No key of this machine, no keyring of this machine.
    for name in KEYS:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.delenv("OPENROUTER_BASE_URL", raising=False)
    monkeypatch.setattr("app.core.vault.key_store", lambda: None)
    # No program of this machine either: on a PC with Claude Code installed
    # (signed in or not) its plan would be listed in every answer.
    for plan in CLI_PLANS:
        monkeypatch.setattr(plan, "cli_path", lambda: None)
        plan.reset_for_tests()
    split_secret._memory.clear()
    chatgpt_plan._state.limit = None
    chatgpt_plan._state.windows = {}
    chatgpt_plan._state.windows_at = None
    provider_limits.clear()
    yield
    split_secret._memory.clear()
    chatgpt_plan._state.limit = None
    chatgpt_plan._state.windows = {}
    for plan in CLI_PLANS:
        plan.reset_for_tests()
    provider_limits.clear()


def _by_provider(entries: List[Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
    return {entry["provider"]: entry for entry in entries}


def _connect_plan(scope: str = "openid email chatgpt.tokens.use.direct") -> None:
    split_secret.write_secret(
        chatgpt_plan.SECRET,
        json.dumps({"client_id": "oaiapp_test", "access_token": "a", "refresh_token": "r", "scope": scope}),
    )


def _mock(handler: Callable[[httpx.Request], httpx.Response]) -> httpx.MockTransport:
    return httpx.MockTransport(handler)


class _Server:
    """A real OpenRouter stand-in on 127.0.0.1: answers what `reply` says."""

    def __init__(self, reply: Callable[[BaseHTTPRequestHandler], None]) -> None:
        handler_reply = reply
        self.paths: List[Tuple[str, Optional[str]]] = []
        paths = self.paths

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:  # noqa: N802 - http.server's name
                paths.append((self.path, self.headers.get("Authorization")))
                handler_reply(self)

            def log_message(self, *args: Any) -> None:
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.server.server_address[1]}/api/v1"

    def __enter__(self) -> "_Server":
        self.thread.start()
        return self

    def __exit__(self, *exc: Any) -> None:
        self.server.shutdown()
        self.server.server_close()


def _json_reply(status: int, body: Any) -> Callable[[BaseHTTPRequestHandler], None]:
    def reply(handler: BaseHTTPRequestHandler) -> None:
        data = (body if isinstance(body, str) else json.dumps(body)).encode()
        handler.send_response(status)
        handler.send_header("Content-Type", "application/json")
        handler.send_header("Content-Length", str(len(data)))
        handler.end_headers()
        handler.wfile.write(data)

    return reply


# A transport of its own: real sockets, and no proxy of this machine's environment.
def _direct() -> httpx.AsyncHTTPTransport:
    return httpx.AsyncHTTPTransport()


# NOTHING IN USE, AND PROVIDERS WITH NO OFFICIAL ENDPOINT


async def test_no_provider_in_use_lists_nothing() -> None:
    assert await provider_limits.limits() == []


async def test_programs_of_this_machine_on_the_path_are_not_seen(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Any
) -> None:
    # The owner's PC often has Claude Code, Vibe or the Gemini CLI on PATH:
    # with the programs left out by the fixture, nothing is listed anyway.
    for name in ("claude", "vibe", "gemini", "claude.cmd", "gemini.cmd"):
        program = tmp_path / name
        program.write_text("#!/bin/sh\nexit 0\n")
        program.chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}{os.pathsep}{os.environ.get('PATH', '')}")

    assert await provider_limits.limits(refresh=True) == []


async def test_providers_without_a_balance_endpoint_say_not_available(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("OPENAI_API_KEY", "GROQ_API_KEY", "GEMINI_API_KEY", "ANTHROPIC_API_KEY"):
        monkeypatch.setenv(name, "k-123")

    found = _by_provider(await provider_limits.limits())

    assert list(found) == ["anthropic", "openai", "groq", "google"]
    for provider in ("openai", "groq", "google", "anthropic"):
        assert found[provider]["state"] == "unavailable"
        assert found[provider]["reason"] == "no_balance_endpoint"
        assert found[provider]["balance"] is None
    # Anthropic before any answer: no rate limits invented either.
    assert found["anthropic"]["windows"] == []
    assert found["anthropic"]["at"] is None


async def test_local_models_have_no_limits_and_are_not_listed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AEHUB_LOCAL_API_KEY", "local")
    assert await provider_limits.limits() == []


def test_groq_headers_attach_the_actual_model_and_reset():
    windows = provider_limits.api_rate_windows(
        "groq",
        "example-model",
        {
            "x-ratelimit-limit-requests": "14000",
            "x-ratelimit-remaining-requests": "13000",
            "x-ratelimit-reset-requests": "2m59.56s",
            "x-ratelimit-limit-tokens": "18000",
            "x-ratelimit-remaining-tokens": "unknown",
        },
        now=0,
    )
    assert windows == [
        provider_limits.Window(
            name="requests",
            model="example-model",
            limit=14000,
            remaining=13000,
            window_minutes=1440,
            resets_at="1970-01-01T00:02:59.560000+00:00",
        )
    ]


async def test_chatgpt_plan_without_reported_windows_is_not_available_with_the_usage_page() -> None:
    _connect_plan()

    (entry,) = await provider_limits.limits()

    assert entry["provider"] == "chatgpt"
    assert entry["kind"] == "plan"
    assert entry["state"] == "unavailable"
    assert entry["reason"] == "no_official_endpoint"
    assert entry["windows"] == []
    assert entry["manage_url"] == chatgpt_plan.USAGE_PAGE


async def test_chatgpt_plan_shows_the_five_hour_and_weekly_windows_openai_reported() -> None:
    _connect_plan()
    chatgpt_plan.note_headers(
        httpx.Headers(
            {
                "x-codex-primary-used-percent": "42.5",
                "x-codex-primary-window-minutes": "300",
                "x-codex-primary-reset-after-seconds": "3600",
                "x-codex-secondary-used-percent": "130",  # impossible: kept within 0..100
                "x-codex-secondary-window-minutes": "10080",
            }
        )
    )

    (entry,) = await provider_limits.limits()

    assert entry["state"] == "ok"
    windows = {window["window_minutes"]: window for window in entry["windows"]}
    assert windows[300]["used_percent"] == 42.5
    assert windows[300]["resets_in_seconds"] == 3600
    assert windows[10080]["used_percent"] == 100.0
    assert windows[10080]["resets_in_seconds"] is None
    assert entry["at"] is not None


# EXPIRED OR REFUSED SIGN-INS AND KEYS


async def test_chatgpt_sign_in_ended_by_openai_is_signed_out() -> None:
    _connect_plan()
    chatgpt_plan.note_failure(RuntimeError("401 subscription_sharing_invalid_user"))

    (entry,) = await provider_limits.limits()

    assert entry["state"] == "signed_out"
    assert entry["reason"] == "subscription_sharing_invalid_user"


async def test_chatgpt_limit_reached_is_shown_with_its_time() -> None:
    _connect_plan()
    chatgpt_plan.note_failure(RuntimeError("429 subscription_sharing_usage_limit_exceeded"))

    (entry,) = await provider_limits.limits()

    assert entry["state"] == "limited"
    assert entry["reason"] == "subscription_sharing_usage_limit_exceeded"
    assert entry["at"] == pytest.approx(time.time(), abs=5)


async def test_chatgpt_sign_in_without_plan_use_is_unauthorized() -> None:
    _connect_plan(scope="openid email")

    (entry,) = await provider_limits.limits()

    assert entry["state"] == "unauthorized"
    assert entry["reason"] == "plan_use_not_allowed"


async def test_chatgpt_sign_in_the_keyring_cannot_read_is_not_listed(monkeypatch: pytest.MonkeyPatch) -> None:
    def broken(name: str) -> str:
        raise OSError("keyring locked")

    monkeypatch.setattr(split_secret, "read_secret", broken)
    assert await provider_limits.limits() == []


@pytest.mark.parametrize("status", [401, 403])
async def test_openrouter_key_refused_or_expired_is_unauthorized(monkeypatch: pytest.MonkeyPatch, status: int) -> None:
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-expired")
    with _Server(_json_reply(status, {"error": {"code": status, "message": "User not found."}})) as server:
        monkeypatch.setenv("OPENROUTER_BASE_URL", server.url)
        (entry,) = await provider_limits.limits(transport=_direct())

    assert entry["state"] == "unauthorized"
    assert entry["reason"] == str(status)
    assert entry["balance"] is None


# OPENROUTER: THE KEY'S CREDIT, FOR REAL ON THIS MACHINE


async def test_openrouter_credit_left_on_the_key(monkeypatch: pytest.MonkeyPatch) -> None:
    # Pasted with a new line, as from a password manager on Windows.
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-v1-good\r\n")
    with _Server(_json_reply(200, KEY_ANSWER)) as server:
        monkeypatch.setenv("OPENROUTER_BASE_URL", server.url + "/")
        (entry,) = await provider_limits.limits(transport=_direct())
        paths = list(server.paths)

    # The documented endpoint, with the same key the models use, and nothing else.
    assert paths == [("/api/v1/key", "Bearer sk-or-v1-good")]
    assert entry["state"] == "ok"
    assert entry["balance"] == {
        "currency": "USD",
        "remaining": 12.5,
        "limit": 20.0,
        "used": 7.5,
        "used_month": 7.5,
        "resets": "monthly",
    }
    assert entry["source"].endswith("/api/v1/key")


async def test_openrouter_key_without_a_limit_says_the_account_credit_is_not_available(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or")
    answer = {"data": {**KEY_ANSWER["data"], "limit": None, "limit_remaining": None, "limit_reset": None}}

    (entry,) = await provider_limits.limits(transport=_mock(lambda request: httpx.Response(200, json=answer)))

    assert entry["state"] == "ok"
    assert entry["reason"] == "no_key_limit"
    assert entry["balance"]["remaining"] is None
    assert entry["balance"]["used"] == 7.5


async def test_openrouter_offline_on_a_closed_port_and_the_others_still_listed(monkeypatch: pytest.MonkeyPatch) -> None:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    monkeypatch.setenv("OPENROUTER_BASE_URL", f"http://127.0.0.1:{port}/api/v1")
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or")
    monkeypatch.setenv("OPENAI_API_KEY", "sk")

    found = _by_provider(await provider_limits.limits(transport=_direct()))

    assert found["openrouter"]["state"] == "offline"
    assert found["openrouter"]["reason"] == "ConnectError"
    assert found["openai"]["state"] == "unavailable"


async def test_openrouter_that_never_answers_is_offline_within_the_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    release = threading.Event()

    def hang(handler: BaseHTTPRequestHandler) -> None:
        release.wait(10)

    monkeypatch.setattr(provider_limits, "TIMEOUT_SECONDS", 0.5)
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or")
    with _Server(hang) as server:
        monkeypatch.setenv("OPENROUTER_BASE_URL", server.url)
        started = time.monotonic()
        try:
            (entry,) = await provider_limits.limits(transport=_direct())
        finally:
            release.set()

    assert entry["state"] == "offline"
    assert entry["reason"] == "ReadTimeout"
    assert time.monotonic() - started < 5


@pytest.mark.parametrize(
    ("status", "body", "reason"),
    [
        (500, {"error": {"code": 500, "message": "Internal"}}, "500"),
        (502, "<html>Bad gateway</html>", "502"),
        (200, "<html>captive portal</html>", "shape"),
        (200, {"data": None}, "shape"),
        (200, ["not", "an", "object"], "shape"),
        (200, {"data": {"label": "x"}}, "shape"),
        (200, {"data": {"limit": 10, "usage": "lots"}}, "shape"),
        (200, {"data": {"limit": 10, "usage": -1}}, "shape"),
    ],
)
async def test_openrouter_unexpected_answers_are_unexpected_never_a_number(
    monkeypatch: pytest.MonkeyPatch, status: int, body: Any, reason: str
) -> None:
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or")
    content = body if isinstance(body, str) else json.dumps(body)

    (entry,) = await provider_limits.limits(
        transport=_mock(lambda request: httpx.Response(status, content=content.encode()))
    )

    assert entry["state"] == "unexpected"
    assert entry["reason"] == reason
    assert entry["balance"] is None


async def test_openrouter_impossible_remaining_is_left_out(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or")
    answer = {"data": {"limit": 10, "limit_remaining": "NaN", "usage": 4}}

    (entry,) = await provider_limits.limits(transport=_mock(lambda request: httpx.Response(200, json=answer)))

    # Not readable: worked out from the limit and the usage, both documented.
    assert entry["balance"]["remaining"] == 6.0


async def test_one_provider_failing_never_hides_the_others(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or")
    monkeypatch.setenv("GROQ_API_KEY", "gsk")

    def broken(*args: Any, **kwargs: Any) -> Any:
        raise RuntimeError("bug")

    monkeypatch.setattr(provider_limits, "_openrouter_balance", broken)

    found = _by_provider(
        await provider_limits.limits(transport=_mock(lambda request: httpx.Response(200, json=KEY_ANSWER)))
    )

    assert found["openrouter"]["state"] == "unexpected"
    assert found["openrouter"]["reason"] == "error"
    assert found["groq"]["state"] == "unavailable"


# ANTHROPIC: THE OFFICIAL PYTHON SDK

RATE_HEADERS = {
    "anthropic-ratelimit-requests-limit": "50",
    "anthropic-ratelimit-requests-remaining": "49",
    "anthropic-ratelimit-requests-reset": "2026-12-13T15:31:00Z",
    "anthropic-ratelimit-tokens-limit": "30000",
    "anthropic-ratelimit-tokens-remaining": "27000",
    "anthropic-ratelimit-tokens-reset": "2026-12-13T15:31:00Z",
    "anthropic-ratelimit-input-tokens-limit": "not-a-number",
    "anthropic-ratelimit-input-tokens-remaining": "1",
    "anthropic-ratelimit-output-tokens-limit": "8000",
    "anthropic-ratelimit-output-tokens-remaining": "9000",
    "anthropic-ratelimit-output-tokens-reset": "tomorrow",
}

MESSAGE = {
    "id": "msg_1",
    "type": "message",
    "role": "assistant",
    "model": "claude-sonnet-5-5",
    "content": [{"type": "text", "text": "Hi"}],
    "stop_reason": "end_turn",
    "stop_sequence": None,
    "usage": {"input_tokens": 3, "output_tokens": 1},
}


async def test_anthropic_sdk_answer_keeps_its_rate_limits(monkeypatch: pytest.MonkeyPatch) -> None:
    from anthropic import AsyncAnthropic

    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant")
    sent: List[str] = []

    def answer(request: httpx2.Request) -> httpx2.Response:
        # The key goes only to Anthropic (the SDK sends it as it chooses).
        key = request.headers.get("x-api-key") or request.headers.get("authorization", "").removeprefix("Bearer ")
        sent.append(f"{request.url.host} {key}")
        return httpx2.Response(200, json=MESSAGE, headers=RATE_HEADERS)

    client = AsyncAnthropic(
        api_key="sk-ant", http_client=provider_limits.anthropic_http_client(transport=httpx2.MockTransport(answer))
    )
    await client.messages.create(model="claude-sonnet-5-5", max_tokens=8, messages=[{"role": "user", "content": "Hi"}])
    await client.close()

    (entry,) = await provider_limits.limits()

    assert sent == ["api.anthropic.com sk-ant"]
    assert entry["provider"] == "anthropic"
    # The credit left: still not available, Anthropic has no endpoint for it.
    assert entry["state"] == "unavailable"
    assert entry["reason"] == "no_balance_endpoint"
    windows = {window["name"]: window for window in entry["windows"]}
    # input-tokens did not parse: left out, not guessed.
    assert set(windows) == {"requests", "tokens", "output-tokens"}
    assert windows["requests"]["remaining"] == 49
    assert windows["requests"]["used_percent"] == 2.0
    assert windows["tokens"]["resets_at"] == "2026-12-13T15:31:00Z"
    # More remaining than the limit: capped; a reset that is not a date: none.
    assert windows["output-tokens"]["remaining"] == 8000
    assert windows["output-tokens"]["used_percent"] == 0.0
    assert windows["output-tokens"]["resets_at"] is None


async def test_anthropic_answer_without_rate_limit_headers_keeps_the_last_ones() -> None:
    provider_limits.note_anthropic_headers(RATE_HEADERS)
    provider_limits.note_anthropic_headers({"content-type": "application/json"})
    provider_limits.note_anthropic_headers({"anthropic-ratelimit-requests-limit": "0"})

    assert [window.name for window in provider_limits._seen["anthropic"][1]] == ["requests", "tokens", "output-tokens"]


async def test_the_adapter_builds_the_anthropic_model_on_the_client_that_keeps_the_limits(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.agent_engine.adapters.pydantic_ai_adapter import PydanticAIAdapter

    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant")
    adapter = PydanticAIAdapter.for_provider("anthropic", "claude-sonnet-5-5")
    model = adapter._get_model()
    http_client = model.client._client

    assert any(getattr(hook, "__name__", "") == "keep" for hook in http_client.event_hooks["response"])


# THE CACHE AND THE ROUTE


async def test_answers_are_cached_and_refresh_asks_again(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or")
    calls: List[str] = []

    def answer(request: httpx.Request) -> httpx.Response:
        calls.append(str(request.url))
        return httpx.Response(200, json=KEY_ANSWER)

    transport = _mock(answer)
    await provider_limits.limits(transport=transport)
    await provider_limits.limits(transport=transport)
    assert len(calls) == 1
    await provider_limits.limits(refresh=True, transport=transport)
    assert len(calls) == 2


def test_settings_route_lists_the_limits(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "g")
    _connect_plan()
    app = FastAPI()
    app.include_router(settings_api.router)
    app.dependency_overrides[resolve_principal] = lambda: object()

    answer = TestClient(app).get("/api/settings/provider-limits", params={"refresh": "true"})

    assert answer.status_code == 200
    found = _by_provider(answer.json()["providers"])
    assert found["chatgpt"]["state"] == "unavailable"
    assert found["google"]["reason"] == "no_balance_endpoint"
