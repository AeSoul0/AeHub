"""
@file backend/app/skills/interface_skill.py
@description The app itself, as tools of Aurora (ADR-034): inspect the
voice, choose a Piper voice, and change the interface language or notice.

These are ordinary settings:
saved through settings_service, so they are validated and written to the
audit chain like a change from IMPOSTAZIONI, by the principal of the run.
The pages hear an `interface.changed` event and switch at once.

Low risk: nothing leaves the computer and the change is undone the same way.
"""

from __future__ import annotations

import re
from typing import Any, Callable, Dict, List

from app.core.interface import (
    LANGUAGE_NAMES,
    LANGUAGE_SETTING,
    LANGUAGES,
    WARNING_SETTING,
    interface_language,
    interface_state,
)
from app.core.principal import Permission
from app.core.runtime_config import ATTACHMENT_SETTINGS, SPEC_BY_NAME, config_value

from .base import BuiltinSkill, RiskLevel, SkillMetadata, ToolMetadata, object_schema, tool_map

SKILL_NAME = "interface"
PIPER_VOICE = "AEHUB_TTS_VOICE"
_APP_SETTINGS = (
    LANGUAGE_SETTING,
    WARNING_SETTING,
    "AEHUB_VOICE",
    "AEHUB_TTS_ENGINE",
    PIPER_VOICE,
    "AEHUB_STT_LANGUAGE",
    "AEHUB_STT_MODEL",
    "AEHUB_BARGE_IN",
    "AEHUB_VOICE_IDLE_MINUTES",
    "AEHUB_MODEL_EFFORT",
    "AEHUB_TERSE_STYLE",
    "AEHUB_PROMPT_CACHE",
    *ATTACHMENT_SETTINGS,
)


def get_voice_settings() -> Dict[str, Any]:
    """The active configuration and locally cached Piper models, with no keys or paths."""
    from app.voice import engines

    tts = engines.tts_config()
    pattern = SPEC_BY_NAME[PIPER_VOICE].pattern
    downloaded = [
        name
        for model in engines.downloaded_models()["piper"]
        if isinstance(name := model["name"], str) and re.fullmatch(pattern, name)
    ]
    return {
        "interface_language": interface_language(),
        "voice_enabled": engines.voice_enabled(),
        "engine": tts[0],
        "piper_voice": tts[-1],
        "piper_available": "piper-tts" not in engines.missing_packages(),
        "piper_downloads_voice_on_first_use": True,
        "downloaded_piper_voices": downloaded,
    }


def get_app_state() -> Dict[str, Any]:
    """Current app settings and run activity visible to the authenticated caller."""
    from app.agent_engine.control import run_registry

    from .memory_skill import current_memory_scope

    scope = current_memory_scope()
    return {
        "settings": {name: config_value(name, SPEC_BY_NAME[name].default) for name in _APP_SETTINGS},
        "engine_stopped": run_registry.halted,
        "active_runs": sum(run.principal_id == scope.principal_id for run in run_registry.active(scope.workspace_id)),
    }


def _save(changes: Dict[str, str]) -> None:
    from app.core.db import SessionLocal
    from app.core.settings_service import save_settings

    from .memory_skill import current_memory_scope

    scope = current_memory_scope()

    with SessionLocal() as db:
        save_settings(db, changes, principal_id=scope.principal_id or "agent", workspace_id=scope.workspace_id)


async def _announce() -> None:
    from app.core.event_bus import event_bus

    from .memory_skill import current_memory_scope

    scope = current_memory_scope()
    await event_bus.publish(scope.session_id, "interface.changed", interface_state(), workspace_id=scope.workspace_id)


async def set_interface_language(language: str) -> str:
    """
    Show the app in another language, from the next page view on.
    """
    language = language.strip().lower()
    if language not in LANGUAGES:
        raise ValueError(f"The interface is available in: {', '.join(LANGUAGES)}.")

    _save({LANGUAGE_SETTING: language})
    await _announce()
    return f"The interface is now in {LANGUAGE_NAMES[language]}."


async def set_voice_language_warning(enabled: bool) -> str:
    """
    Show (or stop showing) the notice when the voice and the interface speak
    different languages.
    """
    _save({WARNING_SETTING: "on" if enabled else "off"})
    await _announce()
    return (
        "The notice about the voice and interface languages is on again."
        if enabled
        else "The notice about the voice and interface languages is off."
    )


async def set_piper_voice(voice: str) -> str:
    """Select a local Piper voice via the same audited settings as the Voice page."""
    voice = voice.strip()
    _save({"AEHUB_TTS_ENGINE": "piper", PIPER_VOICE: voice})
    await _announce()
    return f"The Piper voice is set to {voice}. ÆHub downloads its model on first use if needed."


async def set_app_setting(name: str, value: str) -> str:
    """Change one supported setting using the Control Plane validator and audit log."""
    if name not in _APP_SETTINGS:
        raise ValueError("This setting is not available through Aurora.")
    _save({name: value})
    await _announce()
    return f"{SPEC_BY_NAME[name].label} is now {config_value(name, SPEC_BY_NAME[name].default)}."


class InterfaceSkill(BuiltinSkill):
    _definition = SkillMetadata(
        name=SKILL_NAME,
        description="The app itself: its language, voice settings and voice language notice.",
        version="1.0.0",
        author="ÆHub",
    )

    @property
    def tools(self) -> List[Callable[..., Any]]:
        return [
            set_interface_language,
            set_voice_language_warning,
            get_voice_settings,
            set_piper_voice,
            get_app_state,
            set_app_setting,
        ]

    def get_tool_metadata(self) -> Dict[str, ToolMetadata]:
        return tool_map(
            ToolMetadata(
                name="get_app_state",
                description="Inspect ÆHub's current Control Plane settings and running activity for this request.",
                input_schema=object_schema({}),
                examples=["show the app settings", "check what ÆHub is doing", "mostrami le impostazioni di ÆHub"],
            ),
            ToolMetadata(
                name="set_app_setting",
                description="Ask for one-time approval to change an ÆHub setting the user requested.",
                risk_level=RiskLevel.MEDIUM,
                permissions_required=[Permission.EXECUTE_SENSITIVE_TOOL.value],
                requires_approval=True,
                input_schema=object_schema(
                    {
                        "name": {"type": "string", "enum": list(_APP_SETTINGS)},
                        "value": {"type": "string", "description": "The desired setting value."},
                    },
                    ["name", "value"],
                ),
                examples=[
                    "change ÆHub app settings",
                    "disable the microphone in app settings",
                    "cambia le impostazioni",
                ],
            ),
            ToolMetadata(
                name="get_voice_settings",
                description="Read ÆHub's voice engine, selected and downloaded Piper voices, and whether Piper is installed.",
                input_schema=object_schema({}),
                examples=[
                    "what voice am I using is Piper installed how does Piper work in this app",
                    "che voce sto usando, Piper è già installato, controlla le impostazioni voce",
                ],
            ),
            ToolMetadata(
                name="set_piper_voice",
                description=(
                    "Select Piper and set its voice when the user asks to change it. "
                    "The model downloads on first use. The interface and microphone language are separate."
                ),
                permissions_required=[Permission.EXECUTE_SENSITIVE_TOOL.value],
                requires_approval=True,
                input_schema=object_schema(
                    {"voice": {"type": "string", "description": "Piper voice ID, e.g. en_US-lessac-medium."}}, ["voice"]
                ),
                examples=[
                    "set install select configure Piper voice Lessac Medium en_US-lessac-medium English",
                    "imposta installa seleziona la voce Piper Lessac Medium in inglese",
                ],
            ),
            ToolMetadata(
                name="set_interface_language",
                description="Change the language of the ÆHub interface (the pages of the app).",
                risk_level=RiskLevel.LOW,
                input_schema=object_schema(
                    {
                        "language": {
                            "type": "string",
                            "enum": list(LANGUAGES),
                            "description": "en: English, it: Italian.",
                        }
                    },
                    ["language"],
                ),
                examples=[
                    "change the language of the app interface to English Italian",
                    "cambia la lingua dell'app dell'interfaccia in inglese italiano",
                    "metti l'app in italiano, switch the app to English",
                ],
            ),
            ToolMetadata(
                name="set_voice_language_warning",
                description=(
                    "Turn on or off the notice shown when the chosen voice and the interface speak different languages."
                ),
                risk_level=RiskLevel.LOW,
                input_schema=object_schema(
                    {"enabled": {"type": "boolean", "description": "true shows the notice again."}}, ["enabled"]
                ),
                examples=[
                    "show again the warning notice popup about the voice language",
                    "riattiva l'avviso il popup della lingua della voce, non mostrare più l'avviso",
                ],
            ),
        )


_skill = InterfaceSkill()


def get_skill() -> InterfaceSkill:
    return _skill


__all__ = [
    "InterfaceSkill",
    "SKILL_NAME",
    "get_skill",
    "get_voice_settings",
    "set_interface_language",
    "set_piper_voice",
    "set_voice_language_warning",
]
