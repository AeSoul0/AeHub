"""
@file backend/app/llm_config/plan_switch.py
@description Disconnect, in ÆHub only, a plan that a provider's own program
signs in to: Claude Code (ADR-100), Vibe (ADR-101), Antigravity (ADR-102).

SETTINGS → AI subscriptions offers Disconnect on every plan, as the ChatGPT
plan does (ADR-092). For these plans the sign-in belongs to the program, and
the owner may use it outside ÆHub: Disconnect never signs the program out.
It only tells ÆHub to stop using the plan until the owner continues again:
the roles skip it and its turns are refused before the program is started.

The choice is kept in the settings table under a name that starts with "_",
like the onboarding date, so it is not a setting of the registry and survives
a restart. ÆHub reads it into memory at startup and after each change.
"""

from __future__ import annotations

import threading
from typing import Iterable, Mapping

PROVIDERS = ("claude_code", "vibe", "gemini_plan")
ROW_PREFIX = "_plan_disconnected:"

_lock = threading.Lock()
_off: set[str] = set()


def row_name(provider: str) -> str:
    return f"{ROW_PREFIX}{provider}"


def load(rows: Mapping[str, str] | Iterable[str]) -> None:
    """Install the plans the settings table marks as disconnected."""
    names = rows.keys() if isinstance(rows, Mapping) else rows
    found = {name[len(ROW_PREFIX) :] for name in names if name.startswith(ROW_PREFIX)}
    with _lock:
        _off.clear()
        _off.update(found & set(PROVIDERS))


def disconnected(provider: str) -> bool:
    with _lock:
        return provider in _off


def set_disconnected(provider: str, value: bool, principal_id: str) -> bool:
    """
    Store the choice and apply it. Returns whether it changed anything.
    Unknown providers are refused: only the plans above have a program's
    sign-in that ÆHub must leave alone.
    """
    if provider not in PROVIDERS:
        raise ValueError(f"Unknown plan: {provider}")
    from app.core.db import SessionLocal
    from app.domain.models.settings import AppSetting

    name = row_name(provider)
    with SessionLocal() as db:
        row = db.get(AppSetting, name)
        if value and row is None:
            db.add(AppSetting(key=name, value="1", updated_by=principal_id or "owner"))
        elif not value and row is not None:
            db.delete(row)
        else:
            with _lock:
                (_off.add if value else _off.discard)(provider)
            return False
        db.commit()
    with _lock:
        (_off.add if value else _off.discard)(provider)
    return True


def reset_for_tests() -> None:
    with _lock:
        _off.clear()


__all__ = ["PROVIDERS", "ROW_PREFIX", "disconnected", "load", "reset_for_tests", "row_name", "set_disconnected"]
