"""
@file backend/app/llm_config/pricing.py
@description Model usage normalization and cost calculation.

Prices are USD per 1M tokens and come from configuration, because provider
prices change and must not be guessed in code:

    AEHUB_MODEL_PRICES='{"gpt-5.5": {"input": 1.25, "output": 10.0}}'

A model missing from the table is priced with the provider's price as
LiteLLM publishes it (roadmap point 8, `price_catalog`, refreshed daily).
Without that either, it is priced with AEHUB_DEFAULT_MODEL_PRICE
("input,output", deliberately high by default) and the usage is flagged as
estimated, so a misconfiguration overstates spend instead of hiding it.

Input read from the provider's prompt cache costs CACHE_READ_SHARE of the
input price, and input written to it CACHE_WRITE_SHARE (ADR-087): the
providers' own ratios for their default cache (Anthropic 0.1x and 1.25x;
OpenAI reads at 0.1x and writes at no extra cost, so this overstates it a
little).
"""

from __future__ import annotations

import json
import logging
import math
from dataclasses import dataclass
from typing import Any, Dict, Optional, Tuple

from app.core.runtime_config import config_value
from app.llm_config.providers import PLAN_PROVIDERS

logger = logging.getLogger(__name__)

# Conservative fallback (USD per 1M input / output tokens).
FALLBACK_PRICE: Tuple[float, float] = (15.0, 60.0)
# Price of cached input, as a share of the input price.
CACHE_READ_SHARE = 0.1
CACHE_WRITE_SHARE = 1.25


@dataclass(frozen=True)
class ModelUsage:
    """
    Token usage and cost of one model call.
    """

    model: str
    input_tokens: int = 0
    output_tokens: int = 0
    cost: float = 0.0
    estimated: bool = False
    # Part of input_tokens read from, or written to, the prompt cache.
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0

    @property
    def total_tokens(self) -> int:
        return self.input_tokens + self.output_tokens

    def to_dict(self) -> Dict[str, Any]:
        return {
            "model": self.model,
            "input_tokens": self.input_tokens,
            "output_tokens": self.output_tokens,
            "total_tokens": self.total_tokens,
            "cost": self.cost,
            "estimated": self.estimated,
            "cache_read_tokens": self.cache_read_tokens,
            "cache_write_tokens": self.cache_write_tokens,
        }


def parse_prices(raw: str) -> Dict[str, Tuple[float, float]]:
    """
    Parse AEHUB_MODEL_PRICES. Raises ValueError on anything but a JSON object
    of model -> {"input": USD, "output": USD} with non-negative prices.
    """
    raw = raw.strip()

    if not raw:
        return {}

    try:
        table = json.loads(raw)
        prices = {str(model): (float(price["input"]), float(price["output"])) for model, price in table.items()}
    except (ValueError, TypeError, KeyError, AttributeError) as exc:
        raise ValueError('Prices must be a JSON object: model -> {"input": USD, "output": USD}.') from exc

    if any(not math.isfinite(value) or value < 0 for pair in prices.values() for value in pair):
        raise ValueError("Prices must be finite and non-negative.")

    return prices


def parse_price_pair(raw: str) -> Tuple[float, float]:
    """
    Parse AEHUB_DEFAULT_MODEL_PRICE ("input,output"). Raises ValueError.
    """
    try:
        input_price, output_price = (float(part) for part in raw.split(","))
    except ValueError as exc:
        raise ValueError("The price must be 'input,output' in USD per 1M tokens.") from exc

    if any(not math.isfinite(value) or value < 0 for value in (input_price, output_price)):
        raise ValueError("Prices must be finite and non-negative.")

    return input_price, output_price


def _configured_prices() -> Dict[str, Tuple[float, float]]:
    try:
        return parse_prices(config_value("AEHUB_MODEL_PRICES") or "")
    except ValueError:
        logger.error("AEHUB_MODEL_PRICES is not valid JSON pricing; using the fallback price.")
        return {}


def _fallback_price() -> Tuple[float, float]:
    raw = (config_value("AEHUB_DEFAULT_MODEL_PRICE") or "").strip()

    if raw:
        try:
            return parse_price_pair(raw)
        except ValueError:
            logger.error("AEHUB_DEFAULT_MODEL_PRICE must be 'input,output'.")

    return FALLBACK_PRICE


# Requests on the owner's ChatGPT plan (ADR-092) or Claude plan through
# Claude Code (ADR-100) cost the plan, not tokens: their usage is recorded as
# `chatgpt:<model>` or `claude_code:<model>`. The same holds for the Mistral
# plan through Vibe (ADR-101) and the Gemini plan through Antigravity
# (ADR-102).
PLAN_PREFIX = "chatgpt:"
PLAN_PREFIXES = tuple(f"{name}:" for name in PLAN_PROVIDERS)


def _providers_of_models() -> Dict[str, str]:
    """Each routed model's provider: the first chain that names it."""
    from app.llm_config.routing import RoutingConfig, RoutingConfigError

    try:
        chains = RoutingConfig.from_env().chains
    except RoutingConfigError:
        return {}
    found: Dict[str, str] = {}
    for chain in chains.values():
        for target in chain:
            found.setdefault(target.model, target.provider)
    return found


def published_price(model: str, provider: str = "") -> Optional[Tuple[float, float]]:
    """LiteLLM's price of the model, for its provider in the routing (point 8)."""
    from app.llm_config import price_catalog

    return price_catalog.price_of(provider or _providers_of_models().get(model, ""), model)


def price_source(model: str, provider: str = "") -> Optional[str]:
    """
    Where a model's price comes from: "plan" (it costs the plan), "manual"
    (AEHUB_MODEL_PRICES), "litellm" (published), or None: price unknown.
    """
    if model.startswith(PLAN_PREFIXES) or provider in PLAN_PROVIDERS:
        return "plan"
    configured = _configured_prices()
    if f"{provider}:{model}" in configured or model in configured:
        return "manual"
    if published_price(model, provider) is not None:
        return "litellm"
    return None


def price_in_use(model: str, provider: str = "") -> Dict[str, Any]:
    """
    The price a model is charged at now and its source, for SETTINGS: the
    owner's, LiteLLM's, the plan's, or none (input and output null: "price
    unknown", never the estimate).
    """
    source = price_source(model, provider)
    if source not in ("manual", "litellm"):
        return {"input": None, "output": None, "source": source}
    input_price, output_price, _ = price_for(model, provider)
    return {"input": input_price, "output": output_price, "source": source}


def price_for(model: str, provider: str = "") -> Tuple[float, float, bool]:
    """
    Return (input price, output price, estimated) for a model: the owner's
    price first, then LiteLLM's, then the deliberately high fallback
    (estimated).
    """
    if model.startswith(PLAN_PREFIXES):
        return 0.0, 0.0, False

    prices = _configured_prices()

    # The owner's price for this provider's model, then for the model.
    rate = prices.get(f"{provider}:{model}") or prices.get(model)
    if rate is not None:
        return (*rate, False)

    published = published_price(model, provider)
    if published is not None:
        return (*published, False)

    input_price, output_price = _fallback_price()
    return input_price, output_price, True


def compute_cost(
    model: str,
    input_tokens: int,
    output_tokens: int,
    cache_read_tokens: int = 0,
    cache_write_tokens: int = 0,
    *,
    provider: str = "",
) -> Tuple[float, bool]:
    input_price, output_price, estimated = price_for(model, provider)
    # The cached part of the input is inside input_tokens; it is priced at its own rate.
    cache_read = min(max(cache_read_tokens, 0), input_tokens)
    cache_write = min(max(cache_write_tokens, 0), input_tokens - cache_read)
    plain = input_tokens - cache_read - cache_write
    weighted_input = plain + cache_read * CACHE_READ_SHARE + cache_write * CACHE_WRITE_SHARE
    cost = (weighted_input * input_price + output_tokens * output_price) / 1_000_000
    return round(cost, 8), estimated


def _read(source: Any, *names: str) -> Optional[int]:
    for name in names:
        value = source.get(name) if isinstance(source, dict) else getattr(source, name, None)

        if isinstance(value, (int, float)):
            return int(value)

    return None


def usage_from_response(model: str, raw_usage: Any, *, provider: str = "") -> ModelUsage:
    """
    Normalize a provider usage object (Responses API input/output tokens or
    Chat Completions prompt/completion tokens) and price it.
    """
    if raw_usage is None:
        return ModelUsage(model=model)

    input_tokens = _read(raw_usage, "input_tokens", "prompt_tokens") or 0
    output_tokens = _read(raw_usage, "output_tokens", "completion_tokens") or 0
    cache_read = _read(raw_usage, "cache_read_tokens") or 0
    cache_write = _read(raw_usage, "cache_write_tokens") or 0
    cost, estimated = compute_cost(model, input_tokens, output_tokens, cache_read, cache_write, provider=provider)

    return ModelUsage(
        model=model,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        cost=cost,
        estimated=estimated,
        cache_read_tokens=cache_read,
        cache_write_tokens=cache_write,
    )


__all__ = [
    "PLAN_PREFIX",
    "PLAN_PREFIXES",
    "CACHE_READ_SHARE",
    "CACHE_WRITE_SHARE",
    "FALLBACK_PRICE",
    "ModelUsage",
    "compute_cost",
    "price_for",
    "price_in_use",
    "price_source",
    "published_price",
    "usage_from_response",
]
