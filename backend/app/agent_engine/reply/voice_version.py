"""
@file backend/app/agent_engine/reply/voice_version.py
@description Two quick calls to the fast worker, for the voice (ADR-079),
always at the lowest effort:

- `voice_version`: the spoken version of a final report that has none: one
  to three short sentences with the outcome, no markdown, in the user's
  language. It replaces the rule "first sentence, and the rest is in the
  run's history" when the model wrote no <spoken> block;
- `done_line`: what an instant command did, said as "Fatto: ..." ("Done:
  ...").

Both are best effort and bounded in time: on a timeout, a missing key or
any error the caller keeps what it had (the rule, or the instant command's
own fixed line). What they return passes the output guardrail, and is never
longer than the text it replaces says.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any, Optional

from app.core.environment import positive_seconds

logger = logging.getLogger(__name__)

# A cloud fast model answers in about a second; a model on a CPU does not,
# and the caller then keeps its own line.
VOICE_TIMEOUT_SECONDS = 6.0
DONE_TIMEOUT_SECONDS = 1.5
# The spoken version never runs long: about three sentences.
MAX_SPOKEN_CHARS = 400
# The report sent to the model: the start says the outcome.
MAX_REPORT_CHARS = 6000

_LANGUAGE = {"it": "Italian", "en": "English"}

VOICE_PROMPT = (
    "Rewrite the report below as what a voice assistant says aloud: one to three short sentences "
    "with the outcome, in {language}. No markdown, lists, code, links or numbers that are hard to "
    "hear. Do not add anything the report does not say. Reply with the sentences only."
)
DONE_PROMPT = (
    "A command was just carried out. Say what was done in one short sentence in {language}, "
    'starting with "{done}". No markdown. Do not add anything. Reply with the sentence only.'
)
DONE_WORD = {"it": "Fatto:", "en": "Done:"}


async def _ask(system_prompt: str, prompt: str, timeout: float) -> Optional[str]:
    """One answer of the fast worker at the lowest effort, or None."""
    from app.agent_engine.adapters.pydantic_ai_adapter import QUICK_EFFORT
    from app.agent_engine.reply.spoken import plain_words
    from app.agent_engine.reply.streaming import streaming_answer
    from app.agent_engine.routing import ModelRouter, Role
    from app.core.guardrails import OutputGuardrail

    try:
        provider: Any = ModelRouter().provider_for(Role.FAST_WORKER)
        # Never part of the draft the Nucleo shows.
        with streaming_answer(None):
            result = await asyncio.wait_for(
                provider.generate({"system_prompt": system_prompt, "prompt": prompt, "effort": QUICK_EFFORT}),
                timeout=timeout,
            )
    except asyncio.CancelledError:
        raise
    except Exception as exc:  # noqa: BLE001 - best effort: the caller keeps its own line
        logger.info("The fast worker gave no voice line (%s).", type(exc).__name__)
        return None
    text = plain_words(OutputGuardrail.validate(str((result or {}).get("output") or "")))
    return text or None


async def voice_version(report: str, language: str) -> Optional[str]:
    """The spoken version of a final report, or None to keep the rule."""
    report = (report or "").strip()
    if not report:
        return None
    spoken = await _ask(
        VOICE_PROMPT.format(language=_LANGUAGE.get(language, "English")),
        report[:MAX_REPORT_CHARS],
        positive_seconds("AEHUB_VOICE_VERSION_TIMEOUT_SECONDS", VOICE_TIMEOUT_SECONDS),
    )
    if spoken is None or len(spoken) > MAX_SPOKEN_CHARS:
        return None
    return spoken


async def done_line(fixed_line: str, language: str) -> str:
    """What an instant command did, as "Fatto: ...", or its own fixed line."""
    word = DONE_WORD.get(language, DONE_WORD["en"])
    line = await _ask(
        DONE_PROMPT.format(language=_LANGUAGE.get(language, "English"), done=word),
        fixed_line,
        positive_seconds("AEHUB_DONE_LINE_TIMEOUT_SECONDS", DONE_TIMEOUT_SECONDS),
    )
    # A line that does not start as asked, or runs long, is not used.
    if line is None or not line.startswith(word) or len(line) > MAX_SPOKEN_CHARS // 2:
        return fixed_line
    return line


__all__ = ["DONE_WORD", "done_line", "voice_version"]
