"""
@file backend/app/core/messages.py
@description The messages the backend shows to the user, in the language of
the interface (Z2).

The backend writes every message in English: logs, the database, the audit
and the model read them so, and code may look for words in them. They are
translated where they leave for the user:

- the detail of every HTTP error (the exception handler in main.py);
- a run's stop reason and errors, and the errors of its tool calls, when the
  RUN pages read them (a run stored in English reads in Italian once the
  interface is in Italian);
- the failure of a command and of a resumed run in the Nucleo;
- the reason of a stopped command in the conversation.

The Italian versions are in messages_it.py. A message is a template: its
values ({name}) are kept as they are, or translated when they are messages
themselves ("The voice failed: ELEVENLABS_API_KEY is not set."). A message
without a version stays in English.
"""

from __future__ import annotations

import re
from functools import lru_cache
from typing import Any, Dict, List, Optional, Pattern, Tuple

from app.core.messages_it import ITALIAN, VALUES

_FIELD = re.compile(r"\{([A-Za-z_][A-Za-z0-9_]*)\}")
# A value inside a value inside a message is as deep as it goes.
_DEPTH = 3


def fields(template: str) -> List[str]:
    """The names of the values in a template, in order."""
    return _FIELD.findall(template)


def _pattern(template: str) -> Pattern[str]:
    parts: List[str] = []
    seen: set[str] = set()
    position = 0
    for match in _FIELD.finditer(template):
        parts.append(re.escape(template[position : match.start()]))
        name = match.group(1)
        parts.append("(?:.*?)" if name in seen else f"(?P<{name}>.*?)")
        seen.add(name)
        position = match.end()
    parts.append(re.escape(template[position:]))
    return re.compile("^" + "".join(parts) + "$", re.DOTALL)


@lru_cache(maxsize=1)
def _catalog() -> Tuple[Dict[str, str], List[Tuple[Pattern[str], str]]]:
    """Messages without values by text; templates, the most specific first."""
    exact = {english: italian for english, italian in ITALIAN.items() if not fields(english)}
    exact.update(VALUES)
    templates = sorted(
        ((english, italian) for english, italian in ITALIAN.items() if fields(english)),
        key=lambda pair: len(_FIELD.sub("", pair[0])),
        reverse=True,
    )
    return exact, [(_pattern(english), italian) for english, italian in templates]


def matches(template: str, text: str) -> bool:
    """Whether `text` is the message `template` with some values."""
    return _pattern(template).match(text) is not None


def _language(language: Optional[str]) -> str:
    if language is not None:
        return language
    try:
        from app.core import interface

        return interface.interface_language()
    except Exception:  # noqa: BLE001 - a message is never lost to its translation
        return "en"


def _fill_fields(template: str, values: Dict[str, str]) -> str:
    return _FIELD.sub(lambda field: values.get(field.group(1), field.group(0)), template)


def _translate(text: str, depth: int) -> str:
    exact, templates = _catalog()
    stripped = text.strip()
    if stripped in exact:
        return text.replace(stripped, exact[stripped])
    if depth >= _DEPTH:
        return text
    for pattern, italian in templates:
        match = pattern.match(stripped)
        if match is None:
            continue
        values = {name: _translate(value, depth + 1) for name, value in match.groupdict().items()}
        return text.replace(stripped, _fill_fields(italian, values))
    return text


def translate(text: Any, language: Optional[str] = None) -> Any:
    """
    The message in `language` (the interface's when None). Anything that is
    not a message with a translation comes back as it is.
    """
    if not isinstance(text, str) or not text or _language(language) != "it":
        return text
    return _translate(text, 0)


def translate_detail(detail: Any, language: Optional[str] = None) -> Any:
    """
    The detail of an error, translated: a message, or the messages inside a
    dict or a list (the field errors of IMPOSTAZIONI: their keys stay).
    """
    language = _language(language)
    if isinstance(detail, str):
        return translate(detail, language)
    if isinstance(detail, dict):
        return {key: translate_detail(value, language) for key, value in detail.items()}
    if isinstance(detail, list):
        return [translate_detail(value, language) for value in detail]
    return detail


__all__ = ["fields", "matches", "translate", "translate_detail"]
