"""
@file backend/app/agent_engine/warm_up.py
@description The model libraries, loaded in the background after the start
(ADR-119).

Pydantic AI and a provider's SDK take seconds to import, and were loaded by
the first command: the owner's first question waited for them before the model
was even asked. Only the providers of the configured chains are loaded, and
nothing is sent: a model object is built and dropped.
"""

from __future__ import annotations

import asyncio
import logging
import time
from typing import Dict, List

from app.agent_engine.adapters.pydantic_ai_adapter import PydanticAIAdapter, _prepared_model
from app.agent_engine.routing import ModelTarget, Role, RoutingConfig

logger = logging.getLogger(__name__)

# The first page loads before the imports compete with it for the CPU.
WARM_UP_DELAY_SECONDS = 1.0
# Chat answers with the triage role unless the request asks for another.
ROLE_ORDER = (Role.TRIAGE, *(role for role in Role if role is not Role.TRIAGE))


def _targets() -> List[ModelTarget]:
    """One model for each configured provider, the first a command would use."""
    config = RoutingConfig.from_env()
    first: Dict[str, ModelTarget] = {}
    for role in ROLE_ORDER:
        for target in config.chain(role):
            first.setdefault(target.provider, target)
    return list(first.values())


def load_model_libraries() -> List[str]:
    """Import what the configured providers need; the providers that are ready."""
    ready = []
    for target in _targets():
        try:
            _prepared_model(PydanticAIAdapter.for_provider(target.provider, target.model))
        except Exception as exc:  # noqa: BLE001 - no key or no sign-in yet: the command itself will say so
            logger.debug("%s not warmed up: %s", target.provider, type(exc).__name__)
            continue
        ready.append(target.provider)
    return ready


async def warm_up(delay: float = WARM_UP_DELAY_SECONDS) -> None:
    """Load the model libraries off the event loop, once the start is over."""
    await asyncio.sleep(delay)
    started = time.monotonic()
    try:
        ready = await asyncio.to_thread(load_model_libraries)
    except Exception as exc:  # noqa: BLE001 - an invalid routing is reported by the settings, not here
        logger.debug("Warm-up skipped: %s", type(exc).__name__)
        return
    logger.info("Model libraries ready in %.1f s: %s", time.monotonic() - started, ", ".join(ready) or "none")
