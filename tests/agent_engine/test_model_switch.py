"""
@file tests/agent_engine/test_model_switch.py
@description A model chosen in the Nucleo for a command (roadmap point 6):
validated, first in its role's chain, its window respected by the context
handed over.
"""

from __future__ import annotations

import json
from typing import Any, Dict

import pytest

from app.agent_engine.context import ContextBudget, ContextManager
from app.agent_engine.routing import ModelRouter, ModelTarget, Role, command_model
from app.llm_config.routing import RoutingConfig

ROLES = {
    "architect": ["openai:gpt-5.5", "local:qwen3"],
    "research": ["openai:gpt-5.5"],
    "fast_worker": ["groq:llama-3.3-70b"],
    "triage": ["groq:llama-3.3-70b", "local:qwen3"],
    "critic": ["anthropic:claude-opus-5-5"],
}


@pytest.fixture(autouse=True)
def roles(monkeypatch):
    monkeypatch.setenv("AEHUB_MODEL_ROLES", json.dumps(ROLES))
    monkeypatch.delenv("AEHUB_MODEL_CONTEXT", raising=False)


class Named:
    """A provider that only has a name: the order of the chain is what counts."""

    def __init__(self, target: ModelTarget) -> None:
        self.model_name = target.model
        self.label = target.label

    async def generate(self, context: Dict[str, Any]) -> Dict[str, Any]:
        return {"content": self.label}


# THE CHOICE


def test_no_choice_leaves_the_chain_as_it_is():
    assert command_model("") is None
    assert command_model("   ") is None
    assert command_model(None) is None


def test_a_choice_is_a_model_of_a_known_provider():
    assert command_model(" local:qwen3 ") == ModelTarget("local", "qwen3")
    for wrong in ("qwen3", "pirate:model", "openai:", ":gpt-5.5"):
        with pytest.raises(ValueError):
            command_model(wrong)


def test_the_critic_s_model_cannot_answer():
    with pytest.raises(ValueError, match="Critic"):
        command_model("anthropic:claude-opus-5-5")
    # Through another provider it is the same model: refused too.
    with pytest.raises(ValueError, match="Critic"):
        command_model("openrouter:claude-opus-5-5")


async def test_the_chosen_model_answers_first_and_the_chain_follows_without_repeating_it():
    router = ModelRouter(RoutingConfig.from_env(), factory=Named)

    plain = router.provider_for(Role.ARCHITECT)
    assert [label for label, _ in plain.providers] == ["openai:gpt-5.5", "local:qwen3"]

    chosen = router.provider_for(Role.ARCHITECT, ModelTarget("local", "qwen3"))
    assert [label for label, _ in chosen.providers] == ["local:qwen3", "openai:gpt-5.5"]
    assert (await chosen.generate({}))["provider"] == "local:qwen3"

    other = router.provider_for(Role.ARCHITECT, ModelTarget("mistral", "mistral-large"))
    assert [label for label, _ in other.providers] == ["mistral:mistral-large", "openai:gpt-5.5", "local:qwen3"]
    # The role's own chain is not changed by a choice.
    assert [label for label, _ in router.provider_for(Role.ARCHITECT).providers] == ["openai:gpt-5.5", "local:qwen3"]


# THE CONTEXT HANDED OVER FITS THE NEW MODEL


def test_the_budget_fits_a_chosen_model_with_a_smaller_window(monkeypatch):
    monkeypatch.setenv("AEHUB_MODEL_CONTEXT", json.dumps({"tiny": 8000}))
    budget = ContextBudget(total=88_000)
    assert budget.for_model("local:tiny").total == int(8000 * 0.85)
    # A larger window, no model or a malformed label: the same budget.
    assert budget.for_model("openai:gpt-5.5") is budget
    assert budget.for_model(None) is budget
    assert budget.for_model("tiny") is budget


def test_the_handed_over_conversation_is_cut_to_the_new_window_and_the_message_is_whole(monkeypatch):
    monkeypatch.setenv("AEHUB_MODEL_CONTEXT", json.dumps({"tiny": 8000}))
    manager = ContextManager(ContextBudget(total=88_000))
    message = "Summarize what we decided about the roadmap, in three lines."
    episodes = [
        {"content": f"Earlier turn {n}: " + "words " * 400, "kind": "episode", "trusted": True} for n in range(40)
    ]
    context = {"task": {"description": message}, "recalled": episodes}

    wide, wide_report = manager.build(context)
    narrow, narrow_report = manager.build({**context, "task": {"description": message, "model": "local:tiny"}})

    assert narrow_report.budget == int(8000 * 0.85) < wide_report.budget
    assert sum(narrow_report.tokens.values()) <= narrow_report.budget
    # The earlier turns go over, as many as the new window takes.
    assert 0 < narrow_report.recalled < wide_report.recalled
    # The new message is never cut.
    assert narrow["task"]["description"] == message
