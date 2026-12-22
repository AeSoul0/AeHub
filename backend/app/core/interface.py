"""
@file backend/app/core/interface.py
@description The interface of the app as Aurora and the pages see it
(ADR-034): its language, the language of the chosen voice, the warning when
the two differ, and the context the agent gets about the app itself.

- AEHUB_UI_LANGUAGE: the language of the pages, en (default) or it.
- The voice language follows the chosen voice: the locale of the Piper voice
  (it_IT-paola-medium -> it), or the language label of the ElevenLabs voice
  when its account listed one; None when it cannot be known.
- AEHUB_VOICE_LANGUAGE_WARNING: on (default) shows a notice when the voice
  and the interface speak different languages; off hides it. The notice's
  "do not show again" turns it off; IMPOSTAZIONI or Aurora turn it back on.
- AEHUB_BUSY_MESSAGES: what the Nucleo does with a message written while
  Aurora works: queue (default), steer or parallel (roadmap point 5).
"""

from __future__ import annotations

from typing import Any, Dict, Optional

from app.core.attachment_limits import attachment_limits
from app.core.runtime_config import INTERFACE_LANGUAGES, config_value
from app.core.runtime_config import voice_enabled as voice_enabled
from app.voice.languages import elevenlabs_language

LANGUAGE_SETTING = "AEHUB_UI_LANGUAGE"
WARNING_SETTING = "AEHUB_VOICE_LANGUAGE_WARNING"

LANGUAGES = INTERFACE_LANGUAGES
BUSY_MODES = ("queue", "steer", "parallel")
DEFAULT_LANGUAGE = "en"

LANGUAGE_NAMES = {"en": "English", "it": "Italian", "es": "Spanish", "fr": "French", "de": "German", "pt": "Portuguese"}


def interface_language() -> str:
    value = (config_value(LANGUAGE_SETTING, DEFAULT_LANGUAGE) or DEFAULT_LANGUAGE).strip().lower()
    return value if value in LANGUAGES else DEFAULT_LANGUAGE


def voice_warning_enabled() -> bool:
    return (config_value(WARNING_SETTING, "on") or "on").strip().lower() != "off"


def voice_language() -> Optional[str]:
    """
    The language the chosen voice speaks, or None when it cannot be known.
    """
    engine = config_value("AEHUB_TTS_ENGINE", "piper") or "piper"

    if engine == "elevenlabs":
        voice_id = config_value("AEHUB_ELEVENLABS_VOICE", "") or ""
        return elevenlabs_language(voice_id)

    if engine == "spacexai":
        # Always an explicit code (ADR-038): the language the voice reads in.
        return (config_value("AEHUB_SPACEXAI_LANGUAGE", "it") or "it").strip().lower()

    voice = config_value("AEHUB_TTS_VOICE", "it_IT-paola-medium") or ""
    code = voice.split("_", 1)[0].lower()
    return code if len(code) in (2, 3) and code.isalpha() else None


def barge_in_enabled() -> bool:
    """Speaking over a spoken answer stops it (Z6, ADR-066)."""
    return (config_value("AEHUB_BARGE_IN", "on") or "on").strip().lower() != "off"


def busy_messages() -> str:
    """What the Nucleo does with a message written while Aurora works (roadmap point 5)."""
    mode = (config_value("AEHUB_BUSY_MESSAGES", "queue") or "queue").strip().lower()
    return mode if mode in BUSY_MODES else "queue"


def interface_state() -> Dict[str, Any]:
    """
    What every page needs to know, for GET /api/interface.
    """
    from app.voice.wake import wake_state

    engine = config_value("AEHUB_TTS_ENGINE", "piper") or "piper"
    name = (
        config_value("AEHUB_ELEVENLABS_VOICE", "")
        if engine == "elevenlabs"
        else config_value("AEHUB_SPACEXAI_VOICE", "eve")
        if engine == "spacexai"
        else config_value("AEHUB_TTS_VOICE", "it_IT-paola-medium")
    ) or ""

    return {
        "language": interface_language(),
        "languages": list(LANGUAGES),
        "voice_language_warning": voice_warning_enabled(),
        "attachments": attachment_limits(),
        "busy_messages": busy_messages(),
        "voice": {
            "enabled": voice_enabled(),
            "engine": engine,
            "name": name,
            "language": voice_language(),
            "barge_in": barge_in_enabled(),
        },
        # The wake word (N2, ADR-041): the Nucleo listens for it in the page.
        "wake": wake_state(),
    }


def _name(code: Optional[str]) -> str:
    return LANGUAGE_NAMES.get(code or "", code or "unknown")


def app_context() -> str:
    """
    What Aurora knows about the app she runs in, added to the worker's
    instructions on every turn. Only trusted values: settings, no user text.
    """
    language = interface_language()
    voice = voice_language()
    voice_text = "off" if not voice_enabled() else _name(voice) if voice else "unknown language"
    warning = "on" if voice_warning_enabled() else "off"

    # Kept short: it is part of every turn of every run.
    return (
        "You are Aurora, the agent of the ÆHub app on the user's computer: the Nucleo takes commands by text "
        "or voice; the Control Plane has Approvals, Runs, Memory, Documents, Home, Tools, Skills, Security, "
        f"Voice, Settings and System. Interface: {_name(language)}. Voice: {voice_text}. "
        f"Voice language notice: {warning}. Reply in the user's language. set_interface_language and "
        "set_voice_language_warning change the interface language and the notice."
    )


__all__ = [
    "DEFAULT_LANGUAGE",
    "LANGUAGES",
    "LANGUAGE_SETTING",
    "WARNING_SETTING",
    "app_context",
    "interface_language",
    "interface_state",
    "voice_language",
    "voice_warning_enabled",
]
