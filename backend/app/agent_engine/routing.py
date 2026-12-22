"""
@file backend/app/agent_engine/routing.py
@description Multi-model routing (spec 4.1, roadmap M5).

Roles are fixed, the models behind them are chosen by the user:

    AEHUB_MODEL_ROLES='{
        "architect":   ["openrouter:<model>", "openai:<model>"],
        "research":    ["openrouter:<model>"],
        "critic":      ["openrouter:<model>"],
        "fast_worker": ["openrouter:<model>"],
        "triage":      ["openrouter:<model>", "local:<model>"]
    }'

Each role is an ordered chain "provider:model": the first entry is the
primary, the others are fallbacks. Providers, all through Pydantic AI
(ADR-032): "openai" (Responses API), "openrouter", "local" (an
OpenAI-compatible server such as Ollama), "groq", "anthropic", "google".
A role left out uses the default chain: OPENAI_MODEL on "openai" (the
critic uses AEHUB_CHECKER_MODEL when set).

- triage_role(): deterministic, free routing of a task to a role, so simple
  tasks run on the cheap models (no model call involved).
- FailoverProvider: tries the chain in order behind per-target circuit
  breakers. The runtime rebuilds the model input from durable observations
  on every turn, so a switch mid-run never repeats an executed tool.
- validate_critic_independence(): the Critic must never share a model with
  an Implementer role (fail closed).
"""

from __future__ import annotations

import logging
import re
import threading
import time
from typing import Any, Callable, Dict, List, Optional, Tuple

from app.agent_engine.adapters.base import ModelProvider
from app.core.runtime_config import config_value
from app.core.settings_service import on_engine_rebuild

# The configuration half lives in app.llm_config.routing (ADR-081).
from app.llm_config.routing import (
    IMPLEMENTER_ROLES,
    ModelTarget,
    ProviderUnavailableError,
    Role,
    RoutingConfig,
    RoutingConfigError,
    ensure_distinct_models,
    validate_critic_independence,
)

logger = logging.getLogger(__name__)


# TRIAGE


def _hints(*stems: str) -> "re.Pattern[str]":
    # Word starts only: "test" matches "tests" but not "latest".
    return re.compile(r"\b(?:" + "|".join(re.escape(stem) for stem in stems) + ")")


_RESEARCH_HINTS = _hints(
    "research",
    "ricerca",
    "analy",
    "analizz",
    "analisi",
    "compar",
    "confront",
    "investigat",
    "approfond",
    "why",
    "perché",
    "perche",
)
_ARCHITECT_HINTS = _hints(
    "architect",
    "architettur",
    "refactor",
    "design",
    "progett",
    "pianific",
    "implement",
    "migrat",
    "migra",
    "debug",
    "codebase",
    "modul",
)
_FAST_WORKER_HINTS = _hints(
    "test", "doc", "json", "pars", "estra", "extract", "boilerplate", "format", "conver", "script"
)

# Short tasks without other hints go to the triage (cheapest) models.
TRIAGE_MAX_CHARS = 280
ARCHITECT_MIN_CHARS = 1500


def command_role(value: Optional[str]) -> Optional[Role]:
    """
    The role chosen for one command or one subagent (F8); None when nothing
    was chosen and triage picks. Only an implementer role: the Critic never
    works on the task it judges.
    """
    text = (value or "").strip().lower()

    if not text:
        return None

    if text not in {role.value for role in IMPLEMENTER_ROLES}:
        raise ValueError(
            f"Unknown role '{value}': choose one of " + ", ".join(role.value for role in IMPLEMENTER_ROLES) + "."
        )

    return Role(text)


def command_model(value: Optional[str]) -> Optional[ModelTarget]:
    """
    The model chosen in the Nucleo for a command (roadmap point 6),
    "provider:model": it answers first, the role's chain follows. None when
    none was chosen. ValueError when it is not a model of a known provider,
    or when the Critic reviews with it: the Critic stays independent of
    every model that implements (spec 4.1).
    """
    text = (value or "").strip()
    if not text:
        return None
    try:
        target = ModelTarget.parse(text)
    except RoutingConfigError as exc:
        raise ValueError(str(exc)) from exc
    try:
        critic = {entry.model for entry in RoutingConfig.from_env().chain(Role.CRITIC)}
    except RoutingConfigError as exc:
        raise ValueError(str(exc)) from exc
    if target.model in critic:
        raise ValueError(f"The Critic reviews the answers with {target.model}: choose another model to answer.")
    return target


def triage_role(task: str, role: Optional[str] = None) -> Role:
    """
    Pick the role for a task from its text, without a model call.

    A role chosen for the command wins, then AEHUB_FORCE_ROLE. Otherwise the
    order matters: architecture/coding hints win over research, which wins
    over repetitive work; short plain requests go to triage; anything long
    and unclassified goes to the architect.
    """
    chosen = command_role(role)
    if chosen is not None:
        return chosen

    forced = (config_value("AEHUB_FORCE_ROLE") or "").strip().lower()
    if forced:
        try:
            return Role(forced)
        except ValueError:
            logger.error("AEHUB_FORCE_ROLE '%s' is not a role; using triage.", forced)

    text = task.lower()

    if _ARCHITECT_HINTS.search(text):
        return Role.ARCHITECT

    if _RESEARCH_HINTS.search(text):
        return Role.RESEARCH

    if _FAST_WORKER_HINTS.search(text):
        return Role.FAST_WORKER

    if len(task) <= TRIAGE_MAX_CHARS:
        return Role.TRIAGE

    if len(task) >= ARCHITECT_MIN_CHARS:
        return Role.ARCHITECT

    return Role.FAST_WORKER


# CIRCUIT BREAKER AND FAILOVER


class CircuitBreaker:
    """
    Opens after `threshold` consecutive failures; after `cooldown` seconds
    one trial call is let through (half-open).
    """

    def __init__(self, threshold: int = 3, cooldown: float = 60.0, clock: Callable[[], float] = time.monotonic) -> None:
        self.threshold = threshold
        self.cooldown = cooldown
        self._clock = clock
        self._lock = threading.Lock()
        self.failures = 0
        self.opened_at: Optional[float] = None

    @property
    def state(self) -> str:
        if self.opened_at is None:
            return "closed"
        if self._clock() - self.opened_at >= self.cooldown:
            return "half_open"
        return "open"

    def allow(self) -> bool:
        return self.state != "open"

    def record_success(self) -> None:
        with self._lock:
            self.failures = 0
            self.opened_at = None

    def record_failure(self) -> None:
        with self._lock:
            self.failures += 1
            if self.failures >= self.threshold or self.opened_at is not None:
                # A failed half-open trial re-opens for a full cooldown.
                self.opened_at = self._clock()


_breakers: Dict[str, CircuitBreaker] = {}
_breakers_lock = threading.Lock()


def breaker_for(label: str) -> CircuitBreaker:
    """
    Process-wide breaker per provider target, shared across runs.
    """
    with _breakers_lock:
        if label not in _breakers:
            _breakers[label] = CircuitBreaker(
                threshold=int(config_value("AEHUB_BREAKER_THRESHOLD") or "3"),
                cooldown=float(config_value("AEHUB_BREAKER_COOLDOWN_SECONDS") or "60"),
            )
        return _breakers[label]


@on_engine_rebuild
def reset_breakers() -> None:
    with _breakers_lock:
        _breakers.clear()


class FailoverProvider(ModelProvider):
    """
    Try each provider of a role chain in order.

    A provider error or timeout records a breaker failure and moves on to
    the next target; the first success is returned. Cancellation (kill
    switch) is never swallowed.
    """

    def __init__(self, role: Role, providers: List[Tuple[str, ModelProvider]]) -> None:
        if not providers:
            raise RoutingConfigError(f"Role '{role.value}' has no provider.")

        super().__init__(model_name=providers[0][1].model_name)
        self.role = role
        self.providers = providers

    @property
    def model_names(self) -> List[str]:
        return [provider.model_name for _, provider in self.providers]

    async def generate(self, context: Dict[str, Any]) -> Dict[str, Any]:
        errors: List[str] = []

        for label, provider in self.providers:
            breaker = breaker_for(label)

            if not breaker.allow():
                errors.append(f"{label}: circuit open")
                continue

            try:
                # The role, for the effort "auto" chooses (ADR-087).
                result = await provider.generate({**context, "model_role": self.role.value})
            except Exception as exc:  # noqa: BLE001 - any provider error moves to the next target of the chain
                breaker.record_failure()
                errors.append(f"{label}: {type(exc).__name__}")
                logger.warning(
                    "Provider %s failed for role %s (%s); trying the next one.",
                    label,
                    self.role.value,
                    type(exc).__name__,
                )
                continue

            breaker.record_success()

            if isinstance(result, dict):
                result = {**result, "provider": label, "role": self.role.value, "failed_over": bool(errors)}

            return result

        raise ProviderUnavailableError(f"No provider available for role '{self.role.value}': " + "; ".join(errors))


ProviderFactory = Callable[[ModelTarget], ModelProvider]


def default_provider_factory(target: ModelTarget) -> ModelProvider:
    from app.agent_engine.adapters.pydantic_ai_adapter import PydanticAIAdapter

    return PydanticAIAdapter.for_provider(target.provider, target.model)


class ModelRouter:
    """
    Builds the failover provider of each role from a validated config.
    """

    def __init__(
        self, config: Optional[RoutingConfig] = None, factory: ProviderFactory = default_provider_factory
    ) -> None:
        self.config = config or RoutingConfig.from_env()
        validate_critic_independence(self.config)
        self._factory = factory
        self._providers: Dict[Role, FailoverProvider] = {}

    def provider_for(self, role: Role, first: Optional[ModelTarget] = None) -> FailoverProvider:
        """
        The role's failover chain; with `first`, the model chosen for the
        command (roadmap point 6) answers first and the role's chain
        follows it, without repeating it.
        """
        if first is not None:
            rest = [target for target in self.config.chain(role) if target != first]
            return FailoverProvider(role, [(target.label, self._factory(target)) for target in (first, *rest)])
        if role not in self._providers:
            self._providers[role] = FailoverProvider(
                role, [(target.label, self._factory(target)) for target in self.config.chain(role)]
            )
        return self._providers[role]


def check_routing_at_startup() -> Optional[str]:
    """
    Validate the routing config once at startup. Returns the error message
    (the agent refuses runs) or None when the configuration is safe.
    """
    try:
        validate_critic_independence(RoutingConfig.from_env())
    except RoutingConfigError as exc:
        logger.critical("Model routing rejected: %s", exc)
        return str(exc)

    return None


__all__ = [
    "CircuitBreaker",
    "FailoverProvider",
    "IMPLEMENTER_ROLES",
    "ModelRouter",
    "ModelTarget",
    "ProviderUnavailableError",
    "Role",
    "RoutingConfig",
    "RoutingConfigError",
    "breaker_for",
    "check_routing_at_startup",
    "command_model",
    "command_role",
    "default_provider_factory",
    "ensure_distinct_models",
    "reset_breakers",
    "triage_role",
    "validate_critic_independence",
]
