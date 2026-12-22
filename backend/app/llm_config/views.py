"""
@file backend/app/llm_config/views.py
@description Model and role summaries for the settings page.
"""

from __future__ import annotations

import json
from typing import Dict, List, Optional

from app.core.runtime_config import config_value
from app.llm_config.providers import PLAN_PROVIDERS


def routed_models() -> List[Dict[str, object]]:
    """
    Every model the current routing can call, with its roles and whether it
    has a configured price. Empty when the routing is invalid.
    """
    from app.llm_config.price_catalog import price_of
    from app.llm_config.pricing import price_for, price_in_use
    from app.llm_config.routing import RoutingConfig, RoutingConfigError

    try:
        routing = RoutingConfig.from_env()
    except RoutingConfigError:
        return []

    models: Dict[str, Dict[str, object]] = {}
    providers: Dict[str, List[str]] = {}
    roles: Dict[str, List[str]] = {}

    for role, chain in routing.chains.items():
        for target in chain:
            if target.model not in models:
                providers[target.model] = []
                roles[target.model] = []
                models[target.model] = {
                    "model": target.model,
                    "providers": providers[target.model],
                    "roles": roles[target.model],
                    "priced": True,
                }
                # The price in use and where it comes from (point 8).
                models[target.model]["price"] = price_in_use(target.model, target.provider)
            if target.provider not in PLAN_PROVIDERS and price_for(target.model, target.provider)[2]:
                models[target.model]["priced"] = False
            if target.provider not in providers[target.model]:
                providers[target.model].append(target.provider)
            if role.value not in roles[target.model]:
                roles[target.model].append(role.value)

    for model, entry in models.items():
        rates = {price_of(provider, model) for provider in providers[model] if provider not in PLAN_PROVIDERS}
        rate = next(iter(rates)) if len(rates) == 1 else None
        entry["catalog_price"] = {"input": rate[0], "output": rate[1]} if rate is not None else None
    return sorted(models.values(), key=lambda entry: str(entry["model"]))


def role_view() -> Dict[str, Dict[str, object]]:
    """
    Each role's chain as the engine would use it now, and whether it is set
    in AEHUB_MODEL_ROLES ("custom") or falls back to the default model. Empty
    chains when the routing is invalid (the issue says why).
    """
    from app.llm_config.routing import Role, RoutingConfig, RoutingConfigError

    try:
        routing: Optional[RoutingConfig] = RoutingConfig.from_env()
    except RoutingConfigError:
        routing = None

    try:
        configured = json.loads(config_value("AEHUB_MODEL_ROLES") or "{}")
    except ValueError:
        configured = {}

    if not isinstance(configured, dict):
        configured = {}

    return {
        role.value: {
            "chain": [target.label for target in routing.chain(role)] if routing else [],
            "custom": role.value in configured,
        }
        for role in Role
    }
