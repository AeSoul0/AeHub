"""
@file backend/app/agent_engine/adapters/pydantic_ai_adapter.py
@description The one model adapter of the engine (P1, ADR-032): Pydantic AI
as the layer that talks to the models, A.U.R.O.R.A. as the loop.

`generate` makes exactly one model request (`pydantic_ai.direct.model_request`)
and returns the text, the proposed tool calls as ToolProposal, the usage and
the response id. Pydantic AI runs no tool: the tool definitions only let the
model propose calls, and every proposal goes to the Tool Gateway (policy,
guardrails, approvals, budget, audit).

Providers, each with its native Pydantic AI model:
- openai: OpenAI Responses API;
- openrouter and local (an OpenAI-compatible server on this machine, such
  as Ollama or LM Studio): Chat Completions on their address;
- groq, anthropic, google (Gemini);
- chatgpt: the owner's ChatGPT plan, signed in from SETTINGS (ADR-092):
  OpenAI Responses API with the plan's OAuth token, always streamed and
  with `store: false`; its usage costs 0 and is recorded as `chatgpt:<model>`;
- claude_code: the owner's Claude plan through the Claude Code program they
  installed and signed in (ADR-100, adapters/claude_code.py); its usage costs
  0 and is recorded as `claude_code:<model>`;
- mistral: Mistral's API with its key (ADR-100).

Every request carries the effort chosen in the settings (AEHUB_MODEL_EFFORT:
a level, or "auto" for one per role and step, ADR-087; or the one a quick
call asks for), as Pydantic AI's `thinking` setting, and
asks the provider to cache its stable prefix (Pydantic AI's `cache` setting,
ADR-087; AEHUB_PROMPT_CACHE=0 turns it off).

The input is rebuilt from the durable context on every turn
(`model_input.build_input`), so a run can change provider mid-way.

While a draft is open for the command (N1, `agent_engine.reply.streaming`), the
request is streamed and its text goes to the draft as it arrives; the result
is the same. A provider that cannot stream is asked again without it.
"""

from __future__ import annotations

import asyncio
import base64
import logging
import os
import time
from typing import Any, Dict, List, Optional

from app.agent_engine.adapters.base import ModelProvider
from app.agent_engine.image_input import model_reads_images
from app.agent_engine.model_input import DEFAULT_SYSTEM_PROMPT, build_input, tool_proposals
from app.agent_engine.reply.streaming import DraftStream, current_draft
from app.agent_engine.timings import model_time
from app.core.environment import positive_seconds
from app.core.runtime_config import config_value
from app.llm_config.pricing import usage_from_response
from app.llm_config.providers import (
    CLI_PLAN_PROVIDERS,
    LOCAL_BASE_URL,
    LOCAL_KEY_VARIABLE,
    MISTRAL_BASE_URL,
    OPENROUTER_BASE_URL,
    PLAN_PROVIDERS,
    PROVIDER_KEYS,
    PROVIDERS,
)

logger = logging.getLogger(__name__)

DEFAULT_TIMEOUT_SECONDS = 60.0

# What a model that cannot read images gets in place of one (roadmap point 4b).
IMAGE_NOT_READ = "(An image is attached here, but this model cannot read images: only its name is given.)"


# How hard the model thinks (IMPOSTAZIONI -> Modelli), from the least to the
# most. Pydantic AI's `thinking` setting sends it in each provider's own form;
# a level a model lacks goes to the nearest one it has, and a model that does
# not reason is sent nothing (ADR-079).
EFFORTS = ("low", "medium", "high", "xhigh", "max")
# Quick calls (the spoken version, "Fatto: ...") always think as little as possible.
QUICK_EFFORT = "low"


# The setting that lets ÆHub choose per role and step (ADR-087).
AUTO_EFFORT = "auto"
# "auto": the lowest effort that does the step well. Triage and quick work
# think little; the Critic and the implementers think enough; a step that
# comes back (the Critic sent the answer back, or the last tool call
# failed) thinks harder. The ARES principle (arXiv 2603.07915), without its
# router model: the signals are the run's own.
AUTO_BY_ROLE = {"triage": "low", "fast_worker": "low", "critic": "medium", "architect": "medium", "research": "medium"}
AUTO_DEFAULT = "medium"


def effort_setting() -> str:
    """AEHUB_MODEL_EFFORT as written: a level, "auto", or empty."""
    return (config_value("AEHUB_MODEL_EFFORT") or "").strip().lower()


def auto_effort(role: str, context: Dict[str, Any]) -> str:
    """The effort "auto" picks for one step of a role."""
    effort = AUTO_BY_ROLE.get(role, AUTO_DEFAULT)
    observations = context.get("observations") or []
    last = observations[-1] if observations else None
    failed = last is not None and (
        last.get("succeeded") is False if isinstance(last, dict) else getattr(last, "succeeded", True) is False
    )
    if context.get("feedback") or failed:
        # One level up, never past high: a step that came back gets another look, not the most expensive one.
        effort = EFFORTS[min(EFFORTS.index(effort) + 1, EFFORTS.index("high"))]
    return effort


def effort_level(requested: Optional[str] = None) -> Optional[str]:
    """The effort of a request: the one asked, else the setting; None for the model's own default."""
    value = (requested or effort_setting()).strip().lower()
    return value if value in EFFORTS else None


def prompt_cache_enabled() -> bool:
    """Whether requests ask the provider to cache their stable prefix (ADR-087); on unless AEHUB_PROMPT_CACHE=0."""
    value = (config_value("AEHUB_PROMPT_CACHE") or "1").strip().lower()
    return value not in {"0", "false", "no", "off"}


# Roles whose calls are one request each: a cache write (1.25x the input
# price) would never be read back. Their tools change with every task (the
# skill index picks them), so not even the prefix is shared across commands.
ONE_SHOT_ROLES = frozenset({"triage", "fast_worker", "critic"})


def caches_role(role: str) -> bool:
    """Whether a role's requests ask for the prompt cache: only the roles that loop over turns."""
    return role not in ONE_SHOT_ROLES


def model_settings(timeout: float, requested_effort: Optional[str] = None, cache: bool = True) -> Dict[str, Any]:
    """The settings of one request: its timeout, its prompt cache and, when one is chosen, its effort."""
    settings: Dict[str, Any] = {"timeout": timeout}
    if cache and prompt_cache_enabled():
        # The tools, the instructions and the conversation so far are read
        # back at about a tenth of the price on the next turn. Pydantic AI
        # places the cache points for Anthropic, OpenRouter (Anthropic and
        # Gemini) and OpenAI; the other providers cache on their own or not
        # at all, and ignore it.
        settings["cache"] = True
    effort = effort_level(requested_effort)
    if effort is not None:
        settings["thinking"] = effort
    return settings


def _prepared_model(adapter: "PydanticAIAdapter") -> Any:
    """The adapter's model, with the modules a request needs already imported (in a worker thread)."""
    import pydantic_ai.direct  # noqa: F401 - imported here, off the event loop
    import pydantic_ai.messages  # noqa: F401
    import pydantic_ai.models  # noqa: F401

    return adapter._get_model()


class PydanticAIAdapter(ModelProvider):
    """
    ModelProvider for every provider, through Pydantic AI.

    `client` is the provider's own SDK client (AsyncOpenAI, AsyncGroq,
    AsyncAnthropic, google-genai Client). It is built on the first request
    from the key, unless one is given, as the tests do.
    """

    def __init__(
        self,
        model_name: str,
        provider: str = "openai",
        *,
        api_key: Optional[str] = None,
        base_url: Optional[str] = None,
        timeout: float = DEFAULT_TIMEOUT_SECONDS,
        client: Any = None,
        **kwargs: Any,
    ) -> None:
        if provider not in PROVIDERS:
            raise ValueError(f"Unknown provider '{provider}': expected one of {', '.join(PROVIDERS)}.")

        super().__init__(model_name=model_name, **kwargs)

        self.provider = provider
        self._api_key = api_key
        self._base_url = base_url
        self._timeout = timeout
        self._client = client
        self._model: Any = None
        self._model_client: Any = None

    # ==========================================================================
    # CONSTRUCTION
    # ==========================================================================

    @classmethod
    def for_provider(cls, provider: str, model_name: str, **kwargs: Any) -> "PydanticAIAdapter":
        """
        The adapter of `provider:model_name`, with the key and the address of
        the current configuration.
        """
        if provider == "openai":
            if model_name == "default":
                model_name = config_value("OPENAI_MODEL") or "gpt-5.5"
            kwargs.setdefault("base_url", os.getenv("OPENAI_BASE_URL") or None)
        elif provider == "openrouter":
            kwargs.setdefault("base_url", os.getenv("OPENROUTER_BASE_URL", OPENROUTER_BASE_URL))
        elif provider == "mistral":
            kwargs.setdefault("base_url", os.getenv("MISTRAL_BASE_URL") or MISTRAL_BASE_URL)
        elif provider == "local":
            kwargs.setdefault("base_url", config_value("AEHUB_LOCAL_BASE_URL") or LOCAL_BASE_URL)
            kwargs.setdefault("api_key", os.getenv(LOCAL_KEY_VARIABLE, "local"))
            # A model on a CPU can take minutes for one answer.
            kwargs.setdefault("timeout", positive_seconds("AEHUB_LOCAL_TIMEOUT_SECONDS", DEFAULT_TIMEOUT_SECONDS))

        if provider in PROVIDER_KEYS:
            kwargs.setdefault("api_key", os.getenv(PROVIDER_KEYS[provider]))

        return cls(model_name=model_name, provider=provider, **kwargs)

    @property
    def _on_plan(self) -> bool:
        return self.provider in PLAN_PROVIDERS

    def _require_key(self) -> str:
        if not self._api_key:
            variable = PROVIDER_KEYS.get(self.provider, LOCAL_KEY_VARIABLE)
            raise RuntimeError(f"An API key is required for the '{self.provider}' provider ({variable}).")
        return self._api_key

    def _openai_client(self) -> Any:
        if self._client is not None:
            return self._client

        from openai import AsyncOpenAI

        options: Dict[str, Any] = {"api_key": self._require_key(), "timeout": self._timeout}

        if self._base_url:
            options["base_url"] = self._base_url

        if self.provider == "openai":
            from app.llm_config.provider_limits import api_rate_http_client

            options["http_client"] = api_rate_http_client(self.provider, self.model_name, options["api_key"])

        return AsyncOpenAI(**options)

    def _cli_model(self) -> Any:
        """Load only the selected subscription adapter."""
        if self.provider == "claude_code":
            from app.agent_engine.adapters.claude_code import build_model
        elif self.provider == "vibe":
            from app.agent_engine.adapters.vibe import build_model
        elif self.provider == "gemini_plan":
            from app.agent_engine.adapters.gemini_plan import build_model
        else:
            raise ValueError(f"No CLI adapter for {self.provider}")
        return build_model(self.model_name, self._timeout)

    def _build_model(self) -> Any:
        provider = self.provider

        if provider == "openai":
            from pydantic_ai.models.openai import OpenAIResponsesModel
            from pydantic_ai.providers.openai import OpenAIProvider

            return OpenAIResponsesModel(self.model_name, provider=OpenAIProvider(openai_client=self._openai_client()))

        if provider == "chatgpt":
            from pydantic_ai.models.openai import OpenAIResponsesModel
            from pydantic_ai.providers.openai_chatgpt import OpenAIChatGPTProvider

            from app.llm_config import chatgpt_plan

            if self._client is not None:
                return OpenAIResponsesModel(self.model_name, provider=OpenAIChatGPTProvider(openai_client=self._client))
            return OpenAIResponsesModel(self.model_name, provider=chatgpt_plan.provider())

        if provider in CLI_PLAN_PROVIDERS:
            return self._cli_model()

        if provider == "mistral":
            from pydantic_ai.models.mistral import MistralModel
            from pydantic_ai.providers.mistral import MistralProvider

            if self._client is not None:
                return MistralModel(self.model_name, provider=MistralProvider(mistral_client=self._client))
            return MistralModel(
                self.model_name, provider=MistralProvider(api_key=self._require_key(), base_url=self._base_url)
            )

        if provider == "openrouter" and "/" in self.model_name:
            # OpenRouter's own model: it sends the effort as OpenRouter
            # expects it (`reasoning: {effort}`), which plain Chat Completions
            # do not. It refuses names without a vendor prefix, which
            # OpenRouter itself accepts: those go on as plain Chat Completions.
            from pydantic_ai.models.openrouter import OpenRouterModel
            from pydantic_ai.providers.openrouter import OpenRouterProvider

            return OpenRouterModel(self.model_name, provider=OpenRouterProvider(openai_client=self._openai_client()))

        if provider in ("openrouter", "local"):
            # Plain Chat Completions on the provider's address.
            from pydantic_ai.models.openai import OpenAIChatModel
            from pydantic_ai.providers.openai import OpenAIProvider

            return OpenAIChatModel(self.model_name, provider=OpenAIProvider(openai_client=self._openai_client()))

        if provider == "groq":
            from pydantic_ai.models.groq import GroqModel
            from pydantic_ai.providers.groq import GroqProvider

            if self._client is not None:
                return GroqModel(self.model_name, provider=GroqProvider(groq_client=self._client))
            from app.llm_config.provider_limits import api_rate_http_client

            key = self._require_key()
            return GroqModel(
                self.model_name,
                provider=GroqProvider(
                    api_key=key,
                    base_url=self._base_url,
                    http_client=api_rate_http_client(provider, self.model_name, key),
                ),
            )

        if provider == "anthropic":
            from pydantic_ai.models.anthropic import AnthropicModel
            from pydantic_ai.providers.anthropic import AnthropicProvider

            if self._client is not None:
                return AnthropicModel(self.model_name, provider=AnthropicProvider(anthropic_client=self._client))
            from app.llm_config.provider_limits import anthropic_http_client

            # The official SDK's client, keeping the rate limits each answer
            # reports for SETTINGS (ADR-099).
            return AnthropicModel(
                self.model_name,
                provider=AnthropicProvider(
                    api_key=self._require_key(), base_url=self._base_url, http_client=anthropic_http_client()
                ),
            )

        from pydantic_ai.models.google import GoogleModel
        from pydantic_ai.providers.google import GoogleProvider

        if self._client is not None:
            return GoogleModel(self.model_name, provider=GoogleProvider(client=self._client))
        return GoogleModel(
            self.model_name, provider=GoogleProvider(api_key=self._require_key(), base_url=self._base_url)
        )

    def _get_model(self) -> Any:
        # Rebuilt when a test (or a key rotation) swaps the client.
        if self._model is None or self._model_client is not self._client:
            self._model = self._build_model()
            self._model_client = self._client
        return self._model

    # ==========================================================================
    # MESSAGES
    # ==========================================================================

    @staticmethod
    def to_messages(system_prompt: str, items: List[Dict[str, Any]], images: bool = True) -> List[Any]:
        """
        The input items as Pydantic AI messages: user text and tool outputs
        in requests, the model's earlier tool calls in responses, in order.
        With `images` False (a model known not to read them, roadmap point
        4b) an image is named instead of sent, so the provider does not
        refuse the whole request.
        """
        from pydantic_ai.messages import (
            BinaryContent,
            ModelRequest,
            ModelResponse,
            ToolCallPart,
            ToolReturnPart,
            UserPromptPart,
        )

        names = {item["call_id"]: item["name"] for item in items if item.get("type") == "function_call"}
        messages: List[Any] = []
        request_parts: List[Any] = []
        response_parts: List[Any] = []

        def flush_request() -> None:
            if request_parts:
                messages.append(ModelRequest(parts=list(request_parts), instructions=system_prompt))
                request_parts.clear()

        def flush_response() -> None:
            if response_parts:
                messages.append(ModelResponse(parts=list(response_parts)))
                response_parts.clear()

        for item in items:
            kind = item.get("type")

            if kind == "function_call":
                flush_request()
                response_parts.append(
                    ToolCallPart(
                        tool_name=item["name"], args=item.get("arguments") or "{}", tool_call_id=item["call_id"]
                    )
                )
            elif kind == "function_call_output":
                flush_response()
                request_parts.append(
                    ToolReturnPart(
                        tool_name=names.get(item["call_id"], "tool"),
                        content=item["output"],
                        tool_call_id=item["call_id"],
                    )
                )
            elif kind == "input_image" and not images:
                flush_response()
                request_parts.append(UserPromptPart(content=f"{item['content']}\n{IMAGE_NOT_READ}"))
            elif kind == "input_image":
                flush_response()
                request_parts.append(
                    UserPromptPart(
                        content=[
                            str(item["content"]),
                            BinaryContent(
                                data=base64.b64decode(item["data"], validate=True), media_type=item["media_type"]
                            ),
                        ]
                    )
                )
            else:
                flush_response()
                request_parts.append(UserPromptPart(content=str(item.get("content", ""))))

        flush_response()
        flush_request()

        if not messages or not hasattr(messages[-1], "instructions"):
            # The last message must be a request; an empty one carries the prompt.
            messages.append(ModelRequest(parts=[], instructions=system_prompt))

        return messages

    @staticmethod
    def to_tools(tools: List[Dict[str, Any]]) -> List[Any]:
        from pydantic_ai.tools import ToolDefinition

        return [
            ToolDefinition(
                name=tool["name"],
                description=tool.get("description") or "",
                parameters_json_schema=tool.get("parameters") or {"type": "object", "properties": {}},
                # As before P1: no strict mode, which some OpenRouter and
                # local models reject; the Tool Gateway validates arguments.
                strict=False,
            )
            for tool in tools
        ]

    # ==========================================================================
    # MODEL EXECUTION
    # ==========================================================================

    async def _streamed(self, draft: DraftStream, arguments: Dict[str, Any]) -> Any:
        """The same request, streamed: its text goes to the draft as it arrives."""
        from pydantic_ai.direct import model_request_stream
        from pydantic_ai.messages import PartDeltaEvent, PartStartEvent, TextPart, TextPartDelta

        async with model_request_stream(**arguments) as stream:
            async for event in stream:
                if isinstance(event, PartStartEvent) and isinstance(event.part, TextPart):
                    await draft.delta(event.part.content)
                elif isinstance(event, PartDeltaEvent) and isinstance(event.delta, TextPartDelta):
                    await draft.delta(event.delta.content_delta)
            return stream.get()

    @staticmethod
    def _effort(context: Dict[str, Any]) -> Optional[str]:
        """The effort asked by the call, else "auto"'s choice for its role, else the setting's."""
        requested = context.get("effort")
        if requested:
            return str(requested)
        if effort_setting() == AUTO_EFFORT:
            return auto_effort(str(context.get("model_role") or context.get("role") or ""), context)
        return None

    async def generate(self, context: Dict[str, Any]) -> Dict[str, Any]:
        # The first request of a provider imports its SDK and builds its
        # client: seconds on a cold start (Anthropic's alone is about two on
        # Linux, far more on Windows with the antivirus reading every file).
        # Done on the event loop, it froze every other request meanwhile: the
        # session check of a page opened while Aurora was thinking waited
        # with it (point 1). It runs in a worker thread instead.
        model = await asyncio.to_thread(_prepared_model, self)

        from pydantic_ai.direct import model_request
        from pydantic_ai.messages import TextPart, ToolCallPart
        from pydantic_ai.models import ModelRequestParameters

        system_prompt = str(context.get("system_prompt", DEFAULT_SYSTEM_PROMPT))
        run_id = str(context.get("run_id", ""))

        arguments: Dict[str, Any] = {
            "model": model,
            "messages": self.to_messages(
                system_prompt,
                build_input(context),
                images=model_reads_images(self.provider, self.model_name) is not False,
            ),
            "model_settings": model_settings(
                self._timeout,
                self._effort(context),
                cache=caches_role(str(context.get("model_role") or context.get("role") or "")),
            ),
            "model_request_parameters": ModelRequestParameters(
                function_tools=self.to_tools(context.get("tools") or [])
            ),
            "instrument": False,
        }

        draft = current_draft()
        response = None
        # The time of the request goes to the command's clock (Z1, ADR-048).
        asked = time.monotonic()
        try:
            if draft is not None:
                try:
                    response = await self._streamed(draft, arguments)
                except Exception as exc:  # noqa: BLE001 - the draft is optional: the answer comes unstreamed
                    if self.provider in CLI_PLAN_PROVIDERS:
                        # The program refused the turn itself: asking again would only repeat it.
                        raise
                    logger.info("Streaming from %s failed, asking without it: %s", self.model_name, exc)
                    await draft.reset()
            if response is None:
                response = await model_request(**arguments)
        except Exception as exc:
            if self.provider == "chatgpt":
                # Limit reached, not eligible, unavailable: shown on SETTINGS;
                # the chain's next model takes the run on (ADR-092).
                from app.llm_config import chatgpt_plan

                chatgpt_plan.note_failure(exc)
            raise
        finally:
            model_time(time.monotonic() - asked)

        if self.provider == "chatgpt":
            from app.llm_config import chatgpt_plan

            chatgpt_plan.note_success()

        text = "".join(part.content for part in response.parts if isinstance(part, TextPart))
        calls = [
            (part.tool_call_id, part.tool_name, part.args) for part in response.parts if isinstance(part, ToolCallPart)
        ]

        if draft is not None:
            # A turn that calls tools was not the answer: its words leave the draft.
            if calls:
                await draft.reset()
            else:
                await draft.finish()

        return {
            "output": text,
            "tool_proposals": tool_proposals(calls, run_id=run_id),
            "response_id": response.provider_response_id,
            "usage": usage_from_response(
                f"{self.provider}:{self.model_name}" if self._on_plan else self.model_name,
                response.usage,
                provider=self.provider,
            ).to_dict(),
        }


__all__ = [
    "AUTO_BY_ROLE",
    "AUTO_EFFORT",
    "EFFORTS",
    "LOCAL_BASE_URL",
    "OPENROUTER_BASE_URL",
    "PROVIDERS",
    "PROVIDER_KEYS",
    "PydanticAIAdapter",
    "QUICK_EFFORT",
    "auto_effort",
    "caches_role",
    "effort_level",
    "effort_setting",
    "model_settings",
    "prompt_cache_enabled",
]
