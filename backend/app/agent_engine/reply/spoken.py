"""
@file backend/app/agent_engine/reply/spoken.py
@description The spoken version of an answer (Z2b): the model that answers
also writes, in the same call, the few sentences to say aloud, after the full
answer, between <spoken> and </spoken>. The full answer is the run's result,
shown in the run's history with every step; the spoken one is what the
Nucleo shows in the conversation and reads aloud.

A short conversational answer has no block: it is said as it is ("chi sei?").
When an answer that cannot be read aloud (code, formulas, tables, lists, or a
long text) comes without the block, a rule without a model speaks its first
sentence and says that the rest is in the run's history.

The orchestrator opens a SpokenSlot for each command (`collecting_spoken`);
the runtime fills it when the top-level run is accepted. Subagents never
write into it: their answers are for the parent run, not for the user.
"""

from __future__ import annotations

import re
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Iterator, Optional, Tuple

# Read by the worker on every turn: kept short.
SPOKEN_INSTRUCTION = (
    "If your final answer has code, formulas, tables, lists or more than three sentences, end it with "
    "<spoken>one to three plain sentences with the outcome, in the user's language</spoken>."
)

# Read by the Critic: the spoken version must not say anything else.
CRITIC_RULE = (
    "A final <spoken>...</spoken> block is read aloud: if it contradicts the rest or adds facts, "
    "RETRY with code SPOKEN_MISMATCH. A shorter or simpler wording of the same answer is fine."
)

_BLOCK = re.compile(r"<spoken>(.*?)(?:</spoken>|$)", re.DOTALL | re.IGNORECASE)
_OPEN = "<spoken>"

# Beyond this many characters an answer is not read aloud whole.
SPEAKABLE_CHARS = 400
# An answer with these is not read aloud whole: code, formulas, tables, lists.
_NOT_SPEAKABLE = re.compile(
    r"```|`[^`]+`|\$[^$]+\$|\\\(|\\\[|^\s*\|.*\|\s*$|^\s*(?:[-*•]|\d+[.)])\s+\S|[=^√∑∫]\s*\S", re.MULTILINE
)
_SENTENCE = re.compile(r"(.+?[.!?…])(?:\s|$)", re.DOTALL)

REST_IN_HISTORY = {"it": "Il resto è nello storico della run.", "en": "The rest is in the run's history."}


def split_spoken(text: str) -> Tuple[str, Optional[str]]:
    """
    The full answer without the block, and the spoken version, or None when
    the model wrote none (or an empty one).
    """
    match = _BLOCK.search(text or "")
    if match is None:
        return (text or "").strip(), None
    full = (text[: match.start()] + text[match.end() :]).strip()
    spoken = " ".join(match.group(1).split())
    return full, spoken or None


def readable_aloud(text: str) -> bool:
    """Plain words, with no code, formulas, tables or lists, whatever the length.

    Links are not looked at: they are never said (1.0.3), so a "=" in an
    address does not make a plain answer unspeakable.
    """
    from app.voice.links import without_links

    return _NOT_SPEAKABLE.search(without_links(text)) is None


def spoken_by_rule(text: str) -> bool:
    """Whether the spoken version of this answer comes from the rule: no block, and too long or not plain."""
    full, spoken = split_spoken(text)
    return spoken is None and not speakable(full)


def speakable(text: str) -> bool:
    """A short, plain answer that can be read aloud as it is."""
    return len(text) <= SPEAKABLE_CHARS and readable_aloud(text)


def plain_words(text: str) -> str:
    """One line of words to say: no markdown marks, no space before a mark."""
    plain = " ".join(re.sub(r"[#*_`>|]+", " ", text or "").split())
    return re.sub(r"\s+([.,;:!?…])", r"\1", plain)


def first_sentence(text: str) -> str:
    """The first sentence of the text, without markdown marks."""
    plain = re.sub(r"[#*_`>|]+", " ", text)
    plain = " ".join(plain.split())
    match = _SENTENCE.match(plain)
    sentence = match.group(1) if match else plain
    return sentence if len(sentence) <= SPEAKABLE_CHARS else sentence[: SPEAKABLE_CHARS - 1].rstrip() + "…"


def spoken_answer(text: str, language: str) -> Tuple[str, str, bool]:
    """
    (full answer, spoken answer, whether the full answer says more).

    The model's spoken version when it wrote one; the whole answer when it can
    be read aloud; otherwise its first sentence and where the rest is.
    """
    full, spoken = split_spoken(text)
    if spoken is not None:
        return full, spoken, spoken != full
    if speakable(full):
        return full, full, False
    rest = REST_IN_HISTORY.get(language, REST_IN_HISTORY["en"])
    return full, f"{first_sentence(full)} {rest}".strip(), True


def visible_draft(text: str) -> str:
    """
    The draft as the Nucleo shows it while the model writes: the full answer,
    never the spoken block (nor the start of its tag).
    """
    index = text.lower().find(_OPEN)
    if index >= 0:
        return text[:index].rstrip()
    # "<", "<sp", "<spok": maybe the tag being written.
    tail = text.rfind("<")
    if tail >= 0 and _OPEN.startswith(text[tail:].lower()):
        return text[:tail].rstrip()
    return text


@dataclass
class SpokenSlot:
    """Where the runtime leaves the spoken answer of a command's own run."""

    run_id: Optional[str] = None
    spoken: Optional[str] = None
    more: bool = False
    # The full answer, and whether its spoken version came from the rule
    # (no <spoken> block): the fast worker then writes one (ADR-079).
    full: Optional[str] = None
    by_rule: bool = False
    # Keep the Critic's notice out of any later model rewrite.
    notice: str = ""


_current: ContextVar[Optional[SpokenSlot]] = ContextVar("aehub_spoken_slot", default=None)

# Voice off (ADR-087): the command is answered in writing only. The same
# loop; no spoken version is asked of the model or written after it, no
# sentence is said while it writes, no audio: the Nucleo shows the whole
# answer, formatted.
_by_voice: ContextVar[bool] = ContextVar("aehub_reply_by_voice", default=True)


def reply_by_voice() -> bool:
    """Whether the command being answered in this task is answered aloud too."""
    return _by_voice.get()


@contextmanager
def replying(by_voice: bool) -> Iterator[None]:
    """Answer the commands of this block aloud too, or in writing only."""
    token = _by_voice.set(by_voice)
    try:
        yield
    finally:
        _by_voice.reset(token)


def current_slot() -> Optional[SpokenSlot]:
    """The slot of the command being answered in this task, if any."""
    return _current.get()


@contextmanager
def collecting_spoken() -> Iterator[SpokenSlot]:
    """Answer one command, collecting the spoken version of its run."""
    slot = SpokenSlot()
    token = _current.set(slot)
    try:
        yield slot
    finally:
        _current.reset(token)


__all__ = [
    "CRITIC_RULE",
    "REST_IN_HISTORY",
    "SPEAKABLE_CHARS",
    "SPOKEN_INSTRUCTION",
    "SpokenSlot",
    "collecting_spoken",
    "current_slot",
    "replying",
    "reply_by_voice",
    "first_sentence",
    "plain_words",
    "readable_aloud",
    "speakable",
    "split_spoken",
    "spoken_by_rule",
    "spoken_answer",
    "visible_draft",
]
