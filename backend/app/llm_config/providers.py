"""
@file backend/app/llm_config/providers.py
@description The model providers (ADR-032, ADR-081): their names, the
variable (keyring or environment) holding each key, and the default
addresses. Pure data, read by the settings and by the model adapter.

claude_code (ADR-100) is the owner's Claude plan through the Claude Code
program installed and signed in on this computer: no key, ÆHub never sees
the sign-in. mistral is Mistral's API with a key from Mistral AI Studio: on a
Pro plan its calls use the plan's included API allowance.
"""

from __future__ import annotations

from typing import Dict

OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"
MISTRAL_BASE_URL = "https://api.mistral.ai"
LOCAL_BASE_URL = "http://localhost:11434/v1"

# Provider -> the variable (keyring or environment) holding its key.
PROVIDER_KEYS: Dict[str, str] = {
    "openai": "OPENAI_API_KEY",
    "openrouter": "OPENROUTER_API_KEY",
    "groq": "GROQ_API_KEY",
    "anthropic": "ANTHROPIC_API_KEY",
    "google": "GEMINI_API_KEY",
    "mistral": "MISTRAL_API_KEY",
}

# The local server needs no key, but the OpenAI SDK requires one.
LOCAL_KEY_VARIABLE = "AEHUB_LOCAL_API_KEY"
# chatgpt: the owner's ChatGPT plan, signed in from SETTINGS instead of a
# key (ADR-092, app.llm_config.chatgpt_plan).
# claude_code: the Claude plan through the Claude Code program (ADR-100,
# app.llm_config.claude_code).
# vibe: the Mistral plan through the Vibe program (ADR-101,
# app.llm_config.vibe).
# gemini_plan: the Gemini plan through the Antigravity CLI (ADR-102,
# app.llm_config.gemini_plan).
PROVIDERS = (
    "openai",
    "openrouter",
    "local",
    "groq",
    "anthropic",
    "google",
    "chatgpt",
    "claude_code",
    "mistral",
    "vibe",
    "gemini_plan",
)
# The providers that run on a plan, not on tokens: their usage costs 0 and is
# recorded as "<provider>:<model>".
CLI_PLAN_PROVIDERS = ("claude_code", "vibe", "gemini_plan")
PLAN_PROVIDERS = ("chatgpt", *CLI_PLAN_PROVIDERS)


__all__ = [
    "CLI_PLAN_PROVIDERS",
    "LOCAL_BASE_URL",
    "LOCAL_KEY_VARIABLE",
    "MISTRAL_BASE_URL",
    "OPENROUTER_BASE_URL",
    "PLAN_PROVIDERS",
    "PROVIDERS",
    "PROVIDER_KEYS",
]
