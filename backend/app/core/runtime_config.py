"""
@file backend/app/core/runtime_config.py
@description Settings that change without a restart (M12).

Model roles, prices, run limits, voice, tools, memory, documents and the home broker can be edited from the Control Plane. An
edited value is stored in the `app_settings` table and wins over the
environment; a value never edited falls back to the environment variable of
the same name, then to the built-in default. So CI, tests and an existing
`backend/.env` keep working unchanged.

Every value is a string, exactly as it would appear in the environment, so the
existing parsers (routing, pricing, limits) read both sources the same way.

Only the static catalog is imported here. The engine can read settings
without initializing the database or importing the settings service.

Secrets (provider API keys, the login key) are not settings: they come from
the environment only, injected by the launcher from the OS keyring.
"""

from __future__ import annotations

import os
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Dict, Iterator, Literal, Mapping, Optional

from app.core.setting_specs import ATTACHMENT_SETTINGS as ATTACHMENT_SETTINGS
from app.core.setting_specs import INTERFACE_LANGUAGES as INTERFACE_LANGUAGES
from app.core.setting_specs import SPEC_BY_NAME, SPECS, SettingGroup, SettingKind, SettingSpec

Source = Literal["database", "environment", "default"]


# Values stored in the database, loaded at startup and after every edit. The
# dict is replaced, never mutated, so a reader always sees one whole version.
_stored: Dict[str, str] = {}

# Values being validated before they are saved (see candidate_values).
_candidate: ContextVar[Optional[Dict[str, str]]] = ContextVar("aehub_candidate_settings", default=None)


def config_value(name: str, default: Optional[str] = None) -> Optional[str]:
    """
    The current value of a setting: candidate, then database, then
    environment, then `default`.
    """
    candidate = _candidate.get()

    if candidate is not None and name in candidate:
        return candidate[name]

    stored = _stored

    if name in stored:
        return stored[name]

    return os.getenv(name, default)


def voice_enabled() -> bool:
    return (config_value("AEHUB_VOICE", "local") or "local").strip().lower() != "off"


def source_of(name: str) -> Source:
    if name in _stored:
        return "database"

    if os.getenv(name) is not None:
        return "environment"

    return "default"


def stored_values() -> Dict[str, str]:
    return dict(_stored)


def replace_stored(values: Mapping[str, str]) -> None:
    """
    Install a new version of the database values (unknown names are ignored).
    """
    global _stored
    _stored = {name: str(value) for name, value in values.items() if name in SPEC_BY_NAME}


@contextmanager
def candidate_values(values: Mapping[str, Optional[str]]) -> Iterator[None]:
    """
    Read settings as if `values` were saved. None means "not stored", so the
    environment or default shows through. Only this context sees them.
    """
    base = dict(_candidate.get() or {})

    for name, value in values.items():
        if value is None:
            base[name] = os.getenv(name, SPEC_BY_NAME[name].default if name in SPEC_BY_NAME else "")
        else:
            base[name] = value

    token = _candidate.set(base)

    try:
        yield
    finally:
        _candidate.reset(token)


# fmt: off
__all__ = [
    "SPECS", "SPEC_BY_NAME", "SettingGroup", "SettingKind", "SettingSpec", "candidate_values",
    "config_value", "replace_stored", "source_of", "stored_values", "voice_enabled",
]
# fmt: on
