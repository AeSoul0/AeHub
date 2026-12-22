"""
@file backend/app/llm_config/routing.py
@description The roles and their model chains (spec 4.1, ADR-081): the
configuration half of the routing, read by the settings and by the engine.
The engine's half (triage, failover, circuit breakers) is in
app.agent_engine.routing.

Each role is an ordered chain "provider:model" from AEHUB_MODEL_ROLES; a role
left out uses OPENAI_MODEL on "openai" (the Critic AEHUB_CHECKER_MODEL when
set). The Critic must never share a model with an Implementer role.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from enum import Enum
from typing import Any, Dict, List, Tuple

from app.core.runtime_config import config_value
from app.llm_config.providers import PROVIDERS


class Role(str, Enum):
    ARCHITECT = "architect"
    RESEARCH = "research"
    CRITIC = "critic"
    FAST_WORKER = "fast_worker"
    TRIAGE = "triage"


IMPLEMENTER_ROLES = (Role.ARCHITECT, Role.RESEARCH, Role.FAST_WORKER, Role.TRIAGE)


class RoutingConfigError(ValueError):
    """
    Raised for an invalid or unsafe model routing configuration.
    """


class ProviderUnavailableError(RuntimeError):
    """
    Raised when every provider in a role chain failed or is circuit-open.
    """


# CONFIGURATION


@dataclass(frozen=True)
class ModelTarget:
    provider: str
    model: str

    @property
    def label(self) -> str:
        return f"{self.provider}:{self.model}"

    @classmethod
    def parse(cls, raw: str) -> "ModelTarget":
        provider, separator, model = str(raw).partition(":")
        provider = provider.strip().lower()
        model = model.strip()

        if not separator or not model or provider not in PROVIDERS:
            raise RoutingConfigError(
                f"Invalid model target '{raw}': expected 'provider:model' with provider in {', '.join(PROVIDERS)}."
            )

        return cls(provider=provider, model=model)


def _default_chain(role: Role) -> List[ModelTarget]:
    model = config_value("OPENAI_MODEL") or "gpt-5.5"

    if role is Role.CRITIC:
        model = config_value("AEHUB_CHECKER_MODEL") or model

    return [ModelTarget("openai", model)]


@dataclass(frozen=True)
class RoutingConfig:
    chains: Dict[Role, Tuple[ModelTarget, ...]]

    @classmethod
    def from_env(cls) -> "RoutingConfig":
        raw = (config_value("AEHUB_MODEL_ROLES") or "").strip()
        configured: Dict[str, Any] = {}

        if raw:
            try:
                configured = json.loads(raw)
            except ValueError as exc:
                raise RoutingConfigError("AEHUB_MODEL_ROLES is not valid JSON.") from exc

            if not isinstance(configured, dict):
                raise RoutingConfigError("AEHUB_MODEL_ROLES must be a JSON object.")

            unknown = set(configured) - {role.value for role in Role}
            if unknown:
                raise RoutingConfigError(f"Unknown roles in AEHUB_MODEL_ROLES: {', '.join(sorted(unknown))}.")

        chains: Dict[Role, Tuple[ModelTarget, ...]] = {}

        for role in Role:
            entries = configured.get(role.value)

            if entries is None:
                chains[role] = tuple(_default_chain(role))
                continue

            if isinstance(entries, str):
                entries = [entries]

            if not isinstance(entries, list) or not entries:
                raise RoutingConfigError(f"Role '{role.value}' needs a non-empty list of 'provider:model'.")

            chains[role] = tuple(ModelTarget.parse(entry) for entry in entries)

        return cls(chains=chains)

    def chain(self, role: Role) -> Tuple[ModelTarget, ...]:
        return self.chains[role]


def validate_critic_independence(config: RoutingConfig) -> None:
    """
    Spec 4.1, "doppio controllo": the model that implements never reviews
    itself. No model of the critic chain may appear in an implementer chain.
    """
    critic_models = {target.model for target in config.chain(Role.CRITIC)}

    for role in IMPLEMENTER_ROLES:
        shared = critic_models & {target.model for target in config.chain(role)}

        if shared:
            raise RoutingConfigError(
                f"Critic and {role.value} share model(s) {', '.join(sorted(shared))}: "
                "the Critic must be independent of every Implementer. Configure "
                "AEHUB_MODEL_ROLES (or AEHUB_CHECKER_MODEL) with a different model."
            )


def ensure_distinct_models(implementer: Any, critic: Any) -> None:
    """
    Same rule for explicitly injected providers.
    """
    implementer_models = set(getattr(implementer, "model_names", None) or [getattr(implementer, "model_name", None)])
    critic_models = set(getattr(critic, "model_names", None) or [getattr(critic, "model_name", None)])
    shared = (implementer_models & critic_models) - {None}

    if shared:
        raise RoutingConfigError(f"Implementer and Critic use the same model ({', '.join(sorted(shared))}).")


__all__ = [
    "IMPLEMENTER_ROLES",
    "ModelTarget",
    "ProviderUnavailableError",
    "Role",
    "RoutingConfig",
    "RoutingConfigError",
    "ensure_distinct_models",
    "validate_critic_independence",
]
