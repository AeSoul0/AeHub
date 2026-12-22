"""
@file backend/app/core/settings_validation.py
@description Validate proposed settings without writing them or replacing the live configuration.
"""

from __future__ import annotations

import json
import math
import os
import re
from typing import Dict, Mapping, Optional

from app.core.runtime_config import SPEC_BY_NAME, SettingSpec, candidate_values

MAX_VALUE_LENGTH = 10_000


class SettingsValidationError(ValueError):
    def __init__(self, errors: Dict[str, str]) -> None:
        super().__init__("; ".join(f"{name}: {message}" for name, message in errors.items()))
        self.errors = errors


def _check_number(spec: SettingSpec, value: str) -> Optional[str]:
    """Apply the shared numeric rules before the narrower limits of each setting."""
    try:
        number = int(value) if spec.kind == "integer" else float(value)
    except ValueError:
        return "Enter a whole number." if spec.kind == "integer" else "Enter a number."

    # An integer is always finite, even if it is too large to convert to float.
    if (isinstance(number, float) and not math.isfinite(number)) or number < 0:
        return "Enter a number greater than or equal to 0."

    if spec.kind == "ratio" and not 0 < number <= 1:
        return "Enter a number between 0 and 1."

    if spec.minimum is not None and number < spec.minimum:
        return f"Enter at least {spec.minimum:g}."

    if spec.maximum is not None and number > spec.maximum:
        return f"Enter at most {spec.maximum:g}."
    return None


def _check_structured(spec: SettingSpec, value: str) -> Optional[str]:
    """Reuse the runtime parsers so the settings form accepts the same formats."""
    try:
        if spec.kind == "roles":
            parsed = json.loads(value)
            if not isinstance(parsed, dict):
                return "Role routing must be a JSON object."

        elif spec.kind == "prices":
            from app.llm_config.pricing import parse_prices

            parse_prices(value)

        elif spec.name == "AEHUB_MODEL_CONTEXT":
            from app.llm_config.context_window import parse_windows

            parse_windows(value)

        elif spec.kind == "apps":
            from app.instant.apps import parse_apps

            parse_apps(value)

        elif spec.kind == "folders":
            from app.core.guardrails import parse_agent_folders

            missing = [folder for folder in parse_agent_folders(value) if not os.path.isdir(os.path.expanduser(folder))]
            if missing:
                return f"These folders do not exist here: {', '.join(missing)}."

        elif spec.kind == "price_pair":
            from app.llm_config.pricing import parse_price_pair

            parse_price_pair(value)
    except ValueError as exc:
        return "Role routing is not valid JSON." if spec.kind == "roles" else str(exc)

    return None


def _check_value(name: str, value: str) -> Optional[str]:
    spec = SPEC_BY_NAME[name]

    if len(value) > MAX_VALUE_LENGTH:
        return "The value is too long."

    if spec.kind == "choice" and value not in spec.options:
        return f"Choose one of: {', '.join(spec.options)}."

    if spec.pattern and not re.fullmatch(spec.pattern, value):
        return "The value does not have the expected form."

    if spec.kind in {"number", "integer", "ratio"}:
        return _check_number(spec, value)
    return _check_structured(spec, value)


def normalize_changes(changes: Mapping[str, Optional[str]]) -> Dict[str, Optional[str]]:
    """
    Trim values; an empty value means "back to the environment or default".
    """
    unknown = sorted(set(changes) - set(SPEC_BY_NAME))

    if unknown:
        raise SettingsValidationError({name: "Unknown setting." for name in unknown})

    return {name: (str(value).strip() or None) if value is not None else None for name, value in changes.items()}


# The settings the model routing is built from (RoutingConfig.from_env).
ROUTING_SETTINGS = frozenset({"OPENAI_MODEL", "AEHUB_CHECKER_MODEL", "AEHUB_MODEL_ROLES"})


def validate_changes(changes: Mapping[str, Optional[str]]) -> Dict[str, Optional[str]]:
    """
    Return the normalized changes or raise SettingsValidationError.
    """
    from app.llm_config.routing import RoutingConfig, RoutingConfigError, validate_critic_independence

    normalized = normalize_changes(changes)
    errors = {
        name: message
        for name, value in normalized.items()
        if value is not None and (message := _check_value(name, value))
    }

    if errors:
        raise SettingsValidationError(errors)

    # Only a change to the models can break the routing. On a new install the
    # Critic still shares the worker's model until the owner picks one, and
    # that must not block the language, the app list or any other setting.
    if ROUTING_SETTINGS.intersection(normalized):
        with candidate_values(normalized):
            try:
                validate_critic_independence(RoutingConfig.from_env())
            except RoutingConfigError as exc:
                raise SettingsValidationError({"routing": str(exc)}) from exc

    return normalized
