"""
@file tests/agent_engine/test_voice_links.py
@description 1.0.3: links are never read aloud; the conversation keeps them, clickable.

- `without_links`: the label of a Markdown link is said, a bare address
  (https, www, mailto, <autolink>) goes, with what was around it;
- the line the conversation shows keeps every address whole (its _, #, ?),
  a Markdown link as "label (address)";
- the speech engine never receives an address, whatever path calls it;
- the live voice skips a sentence that was only a link, and a "=" inside an
  address does not stop it.
"""

from __future__ import annotations

from typing import Any, List

import pytest

from app.agent_engine.reply.spoken import readable_aloud, spoken_answer
from app.agent_engine.reply.streaming import FINAL, DraftStream
from app.agents.command.speech import clean_text_for_speech
from app.voice import pipeline
from app.voice.links import find_links, without_links


@pytest.mark.parametrize(
    ("text", "said"),
    [
        ("Guarda qui: https://example.com/a_b?x=1.", "Guarda qui."),
        ("Leggi [la guida](https://docs.x.io/g#a) per i dettagli.", "Leggi la guida per i dettagli."),
        ("Ciao! https://a.b Come stai?", "Ciao! Come stai?"),
        ("Vedi (https://x.com/wiki/Foo_(bar)). Poi basta.", "Vedi. Poi basta."),
        ("Scrivi a mailto:a@b.it oppure <https://x.y/z>.", "Scrivi a oppure."),
        ("Il sito è www.aehub.it.", "Il sito è."),
        ("https://solo.link", ""),
        ("HTTPS://MAIUSCOLO.IT/X ecco", "ecco"),
        ("Nessun link qui: 3.14 e a.b.", "Nessun link qui: 3.14 e a.b."),
        ("", ""),
    ],
)
def test_the_voice_says_no_address(text, said):
    assert without_links(text) == said


def test_the_addresses_are_found_without_the_punctuation_after_them():
    assert find_links("Vai su https://x.com/a_b#c, poi www.y.it.") == ["https://x.com/a_b#c", "www.y.it"]


def test_the_conversation_keeps_the_links_whole():
    assert (
        clean_text_for_speech("**Leggi** [la guida](https://docs.x.io/g_a#b) per i dettagli.")
        == "Leggi la guida (https://docs.x.io/g_a#b) per i dettagli."
    )
    assert clean_text_for_speech("Vai su https://x.com/a_b#c, *poi*") == "Vai su https://x.com/a_b#c, poi"
    assert clean_text_for_speech("[https://a.it](https://a.it)") == "https://a.it"
    # Formatting around the links still goes.
    assert clean_text_for_speech("# Titolo_uno") == "Titolouno"


class Engine:
    def __init__(self) -> None:
        self.texts: List[str] = []

    def synthesize(self, text: str) -> Any:
        self.texts.append(text)
        return b"RIFF", "audio/wav"


async def test_the_speech_engine_never_receives_an_address(monkeypatch):
    engine = Engine()
    monkeypatch.setattr(pipeline, "text_to_speech", lambda: engine)

    audio, mime = await pipeline.speak("Eccola: https://aehub.it/guida. Buona lettura!")
    assert (audio, mime) != ("", "")
    assert engine.texts == ["Eccola. Buona lettura!"]

    # Only a link: nothing to say, no call at all.
    assert await pipeline.speak("https://aehub.it/guida") == ("", "")
    assert engine.texts == ["Eccola. Buona lettura!"]


@pytest.fixture
def published(monkeypatch, draft_events) -> List[tuple]:
    monkeypatch.setattr("app.agent_engine.reply.spoken.reply_by_voice", lambda: True)
    return draft_events


async def test_the_live_voice_skips_the_links(published):
    draft = DraftStream("s", "w", "c-1")
    draft.by_voice = True
    await draft.set_state(FINAL)
    await draft.delta("Eccola: https://aehub.it/guida?x=1&y=2. ")
    await draft.delta("https://aehub.it/altro. ")
    await draft.delta("Buona lettura!")
    await draft.finish()

    said = [data["text"] for kind, data in published if kind == "answer.speak"]
    assert said == ["Eccola.", "Buona lettura!"]
    # The "=" of the address did not stop the voice.
    assert "answer.hush" not in [kind for kind, _ in published]
    # The draft shows the links as they are.
    shown = [data["text"] for kind, data in published if kind == "answer.delta"][-1]
    assert "https://aehub.it/guida?x=1&y=2" in shown


def test_an_address_does_not_make_a_plain_answer_unspeakable():
    assert readable_aloud("La pagina è https://x.it/?q=1 e basta.")
    full, spoken, more = spoken_answer("La pagina è https://x.it/?q=1 e basta.", "it")
    assert spoken == full and more is False
    # A real formula still does.
    assert not readable_aloud("Calcola x = 2 + 3.")
