"""
@file tests/unit/test_model_effort.py
@description ADR-079: the effort chosen in IMPOSTAZIONI -> Modelli
(AEHUB_MODEL_EFFORT) reaches every provider in its own form. Each test reads
the HTTP body the adapter really sends, through a transport that answers
nothing: the request is what is checked.
"""

from __future__ import annotations

import json
from typing import Any, Dict, List

import httpx
import pytest

from app.agent_engine.adapters.pydantic_ai_adapter import (
    EFFORTS,
    QUICK_EFFORT,
    PydanticAIAdapter,
    effort_level,
    model_settings,
)

CONTEXT: Dict[str, Any] = {"prompt": "ciao", "system_prompt": "Sei ÆHub."}


@pytest.fixture
def bodies() -> List[Dict[str, Any]]:
    return []


def _handler(bodies: List[Dict[str, Any]]):
    def handle(request: Any) -> Any:
        bodies.append(json.loads(request.content or b"{}"))
        # A refusal ends the call at once: only the request matters here.
        if type(request).__module__.startswith("httpx2"):
            return _httpx2_response()
        return httpx.Response(400, json={"error": {"type": "invalid_request_error", "message": "test"}})

    return handle


def _httpx2_response() -> Any:
    import httpx2

    return httpx2.Response(400, json={"error": {"type": "invalid_request_error", "message": "test"}})


def _client(provider: str, bodies: List[Dict[str, Any]]) -> Any:
    if provider in ("openai", "openrouter", "local"):
        from openai import AsyncOpenAI

        base = {"openrouter": "https://openrouter.ai/api/v1", "local": "http://localhost:11434/v1"}.get(provider)
        return AsyncOpenAI(
            api_key="test-only",
            base_url=base,
            max_retries=0,
            http_client=httpx.AsyncClient(transport=httpx.MockTransport(_handler(bodies))),
        )
    if provider == "groq":
        from groq import AsyncGroq

        return AsyncGroq(
            api_key="test-only",
            max_retries=0,
            http_client=httpx.AsyncClient(transport=httpx.MockTransport(_handler(bodies))),
        )
    if provider == "anthropic":
        import httpx2
        from anthropic import AsyncAnthropic

        return AsyncAnthropic(
            api_key="test-only",
            max_retries=0,
            http_client=httpx2.AsyncClient(transport=httpx2.MockTransport(_handler(bodies))),
        )
    from google import genai
    from google.genai.types import HttpOptions

    return genai.Client(
        api_key="test-only",
        http_options=HttpOptions(httpx_async_client=httpx.AsyncClient(transport=httpx.MockTransport(_handler(bodies)))),
    )


async def _sent(provider: str, model: str, bodies: List[Dict[str, Any]], effort: str | None = None) -> Dict[str, Any]:
    adapter = PydanticAIAdapter(model, provider, api_key="test-only", client=_client(provider, bodies))
    context = dict(CONTEXT, effort=effort) if effort else CONTEXT
    before = len(bodies)
    with pytest.raises(Exception):  # noqa: B017 - any failure counts: the body must differ from the previous call
        await adapter.generate(context)
    # A new body, not the one of the call before: a call that fails before
    # sending (a warning turned into an error) must not pass for this one.
    assert len(bodies) == before + 1, f"{provider} sent no request for {model}"
    return bodies[-1]


# THE SETTING


def test_the_levels_are_auto_and_the_five_of_the_settings(monkeypatch):
    from app.core.runtime_config import SPECS

    [spec] = [spec for spec in SPECS if spec.name == "AEHUB_MODEL_EFFORT"]
    assert spec.options == ("auto", *EFFORTS)
    assert EFFORTS == ("low", "medium", "high", "xhigh", "max")
    # Empty: each model keeps its own default.
    assert spec.default == "" and spec.group == "models"


def test_the_effort_of_a_request(monkeypatch):
    monkeypatch.delenv("AEHUB_MODEL_EFFORT", raising=False)
    monkeypatch.setenv("AEHUB_PROMPT_CACHE", "off")
    assert effort_level() is None
    assert model_settings(30.0) == {"timeout": 30.0}

    monkeypatch.setenv("AEHUB_MODEL_EFFORT", "XHigh ")
    assert effort_level() == "xhigh"
    assert model_settings(30.0) == {"timeout": 30.0, "thinking": "xhigh"}
    # A quick call asks for its own, whatever the setting.
    assert effort_level(QUICK_EFFORT) == "low"

    # Anything else is not sent: the model keeps its default.
    monkeypatch.setenv("AEHUB_MODEL_EFFORT", "hard")
    assert effort_level() is None


# EVERY PROVIDER, IN ITS OWN FORM


async def test_openai_gets_reasoning_effort(monkeypatch, bodies):
    monkeypatch.setenv("AEHUB_MODEL_EFFORT", "high")
    assert (await _sent("openai", "gpt-5.5", bodies))["reasoning"]["effort"] == "high"
    # A quick call thinks little, whatever the setting.
    assert (await _sent("openai", "gpt-5.5", bodies, effort="low"))["reasoning"]["effort"] == "low"


async def test_openrouter_gets_its_reasoning_object(monkeypatch, bodies):
    monkeypatch.setenv("AEHUB_MODEL_EFFORT", "max")
    body = await _sent("openrouter", "anthropic/claude-sonnet-4.5", bodies)
    assert body["reasoning"] == {"effort": "max", "enabled": True}
    assert body["model"] == "anthropic/claude-sonnet-4.5"


async def test_an_openrouter_name_without_vendor_still_works(monkeypatch, bodies):
    """'openrouter/auto' style names go on as plain Chat Completions, as before."""
    monkeypatch.setenv("AEHUB_MODEL_EFFORT", "high")
    body = await _sent("openrouter", "auto", bodies)
    assert body["model"] == "auto"


async def test_groq_gets_reasoning_effort_where_the_model_takes_it(monkeypatch, bodies):
    monkeypatch.setenv("AEHUB_MODEL_EFFORT", "medium")
    assert (await _sent("groq", "openai/gpt-oss-120b", bodies))["reasoning_effort"] == "medium"
    # Groq's levels end at high: max goes to the nearest one.
    monkeypatch.setenv("AEHUB_MODEL_EFFORT", "max")
    assert (await _sent("groq", "openai/gpt-oss-120b", bodies))["reasoning_effort"] == "high"


async def test_anthropic_gets_effort_or_a_thinking_budget(monkeypatch, bodies):
    monkeypatch.setenv("AEHUB_MODEL_EFFORT", "xhigh")
    body = await _sent("anthropic", "claude-opus-4-8", bodies)
    assert body["output_config"] == {"effort": "xhigh"}
    # Adaptive thinking. Since Pydantic AI 2.77 it also asks for a readable
    # summary of the thinking (`display`): a valid field of the Messages API
    # ("summarized" or "omitted", the default on Opus 4.7 and later), which
    # changes only what is shown, not what is thought or billed (CI-001).
    thinking = dict(body["thinking"])
    assert thinking.pop("display", "omitted") in ("summarized", "omitted")
    assert thinking == {"type": "adaptive"}
    # An older model takes a budget of thinking tokens instead. Haiku 4.5: Sonnet
    # 4.5 was retired on 2026-11-30, and Pydantic AI warns before sending.
    body = await _sent("anthropic", "claude-haiku-4-5", bodies)
    assert body["thinking"]["type"] == "enabled" and body["thinking"]["budget_tokens"] > 0


async def test_gemini_gets_a_thinking_level(monkeypatch, bodies):
    monkeypatch.setenv("AEHUB_MODEL_EFFORT", "low")
    body = await _sent("google", "gemini-3-pro-preview", bodies)
    assert body["generationConfig"]["thinkingConfig"]["thinking_level"] == "LOW"


async def test_no_setting_sends_no_effort(monkeypatch, bodies):
    monkeypatch.delenv("AEHUB_MODEL_EFFORT", raising=False)
    # OpenAI always gets its reasoning context, but no effort.
    assert "effort" not in (await _sent("openai", "gpt-5.5", bodies)).get("reasoning", {})
    assert "reasoning" not in await _sent("openrouter", "anthropic/claude-sonnet-4.5", bodies)
    assert "output_config" not in await _sent("anthropic", "claude-opus-4-8", bodies)


def test_every_request_asks_for_the_prompt_cache_unless_it_is_off(monkeypatch):
    # ADR-087: the stable prefix and the conversation are read back cheaply.
    monkeypatch.delenv("AEHUB_MODEL_EFFORT", raising=False)
    monkeypatch.delenv("AEHUB_PROMPT_CACHE", raising=False)
    assert model_settings(30.0) == {"timeout": 30.0, "cache": True}
    monkeypatch.setenv("AEHUB_PROMPT_CACHE", "on")
    assert model_settings(30.0)["cache"] is True
    for off in ("off", "0", "false", "No"):
        monkeypatch.setenv("AEHUB_PROMPT_CACHE", off)
        assert "cache" not in model_settings(30.0)


def test_auto_picks_the_lowest_effort_that_does_each_step(monkeypatch):
    # ADR-087: by role, one level up when a step comes back, never past high.
    from app.agent_engine.adapters.pydantic_ai_adapter import PydanticAIAdapter, auto_effort

    assert auto_effort("triage", {}) == "low"
    assert auto_effort("fast_worker", {}) == "low"
    assert auto_effort("critic", {}) == "medium"
    assert auto_effort("architect", {}) == "medium"
    assert auto_effort("agent", {}) == "medium"
    # The Critic sent the answer back.
    assert auto_effort("architect", {"feedback": "The total is wrong."}) == "high"
    assert auto_effort("fast_worker", {"feedback": "Missing the date."}) == "medium"
    # The last tool call failed.
    failed = {"observations": [{"succeeded": True}, {"succeeded": False}]}
    assert auto_effort("research", failed) == "high"
    assert auto_effort("research", {"observations": [{"succeeded": False}, {"succeeded": True}]}) == "medium"

    monkeypatch.setenv("AEHUB_MODEL_EFFORT", "auto")
    assert PydanticAIAdapter._effort({"model_role": "triage"}) == "low"
    assert PydanticAIAdapter._effort({"model_role": "architect", "feedback": "no"}) == "high"
    # A quick call keeps its own.
    assert PydanticAIAdapter._effort({"model_role": "architect", "effort": QUICK_EFFORT}) == "low"
    # "auto" is not a level a provider knows: never sent as it is.
    assert effort_level() is None

    monkeypatch.setenv("AEHUB_MODEL_EFFORT", "high")
    assert PydanticAIAdapter._effort({"model_role": "triage"}) is None
    assert effort_level() == "high"


def test_one_shot_roles_never_pay_for_a_cache_write(monkeypatch):
    # A one-request role would write the cache at 1.25x and never read it back.
    from app.agent_engine.adapters.pydantic_ai_adapter import ONE_SHOT_ROLES, caches_role

    monkeypatch.delenv("AEHUB_PROMPT_CACHE", raising=False)
    monkeypatch.delenv("AEHUB_MODEL_EFFORT", raising=False)
    assert ONE_SHOT_ROLES == {"triage", "fast_worker", "critic"}
    for role in ("architect", "research", "agent", ""):
        assert caches_role(role)
    for role in ONE_SHOT_ROLES:
        assert not caches_role(role)
    assert "cache" not in model_settings(30.0, cache=False)
    assert model_settings(30.0, cache=True)["cache"] is True
