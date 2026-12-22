"""
@file tests/desktop/test_desktop_spoken_refining.py
@description With the voice on, the Nucleo shows only "refining", never the draft,
and never says a link (1.0.3).

Before this, with the voice on, the draft of Aurora's answer appeared in the
conversation while the model wrote it ("ÆHub · bozza · processing" and the
text so far), even though Aurora was going to say it. Now, spoken:

- the draft's text never shows, in any state (processing, refining, final);
- while the Critic checks the answer (`refining`, ADR-079) the line shows
  only "ÆHub · refining", in English and in Italian alike;
- otherwise the "working" line of the command stays where it is;
- the line goes when the Critic sends the answer back (answer.reset), when
  the answer is final and when the reply arrives.

With the voice off (written answers, ADR-087) the draft is shown as before.

Links are never read aloud: the voice says the rest of the sentence, a
sentence that was only a link says nothing, and the conversation shows the
link whole, clickable, opening in a new window (the system browser in the
desktop app: main.rs, on_new_window).

The real static export of the frontend (what the desktop app serves) runs
here in Chromium, the engine of WebView2 on Windows, with the backend's
API and event stream played by the test: the voice switch remembered across
a restart of the app, switching the voice mid-answer, two commands at once,
a hostile draft, a small window, a state before any text, events of another
window's command. Needs the static export (frontend/out) and Playwright's
Chromium; skipped otherwise, unless AEHUB_BROWSER_SMOKE=1 asks for them.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterator
from typing import Any, Dict, List

import pytest
from desktop_browser import localized_context
from desktop_export import LIMITS, interface_reply, serve_export

ORIGIN = "http://127.0.0.1:47131"

# The backend's event stream, played by the test: the page's EventSource
# is this one, and window.__aehubEmit sends it an event.
FAKE_STREAM = """
(() => {
    class FakeEventSource {
        constructor(url) {
            this.url = url;
            this.onopen = null;
            this.onerror = null;
            this.onmessage = null;
            window.__aehubStreams = (window.__aehubStreams || []).concat([this]);
            setTimeout(() => this.onopen && this.onopen(), 0);
        }
        close() {}
        addEventListener() {}
        removeEventListener() {}
    }
    window.EventSource = FakeEventSource;
    window.__aehubEmit = (type, data) => {
        for (const stream of window.__aehubStreams || []) {
            stream.onmessage && stream.onmessage({ data: JSON.stringify({ type, data }) });
        }
    };
})();
"""

# The draft of a hostile model: it must never reach the page as text or HTML.
HOSTILE = '<img src=x onerror="window.__pwned=1">SEGRETO-BOZZA'


def _silence() -> str:
    """A tenth of a second of silence, as a WAV in base64."""
    import base64
    import io
    import wave

    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as sound:
        sound.setnchannels(1)
        sound.setsampwidth(2)
        sound.setframerate(16000)
        sound.writeframes(b"\x00\x00" * 1600)
    return base64.b64encode(buffer.getvalue()).decode("ascii")


SILENCE = _silence()


class App:
    """The Nucleo in a window, with the backend played by the test."""

    def __init__(self, browser: Any, language: str, voice: str | None, size=(1280, 860)) -> None:
        self.language = language
        self.asked: List[str] = []
        self.spoken: List[str] = []
        self.pending: Dict[str, Any] = {}
        self.errors: List[str] = []
        self.context = localized_context(browser, language, size, set_language=False)
        self.context.add_init_script(FAKE_STREAM)
        if voice is not None:
            # The voice switch as this window remembers it (ADR-087).
            self.context.add_init_script(
                f"try {{ localStorage.setItem('aehub.nucleo.voice', {json.dumps(voice)}); }} catch (e) {{}}"
            )
        self.context.route(f"{ORIGIN}/**", self._serve)
        self.page = self.context.new_page()
        self.page.on("pageerror", lambda error: self.errors.append(str(error)))
        self.open()

    # -- the backend ---------------------------------------------------------

    def _interface(self) -> Dict[str, Any]:
        voice = "it_IT-paola-medium" if self.language == "it" else "en_US-amy-medium"
        return {
            **interface_reply(self.language, voice=voice),
            # Two commands at once, as before the queue (roadmap point 5).
            "busy_messages": "parallel",
        }

    def _serve(self, route: Any) -> None:
        url = route.request.url[len(ORIGIN) :]
        path = url.split("?", 1)[0]
        if path.startswith("/api/"):
            return self._api(route, path)
        return serve_export(route, path)

    def _api(self, route: Any, path: str) -> None:
        def json_reply(body: Any) -> None:
            route.fulfill(status=200, content_type="application/json", body=json.dumps(body))

        if path == "/api/orchestrator/ask":
            body = route.request.post_data_buffer or b""
            found = re.search(rb'name="command_id"\r\n\r\n([A-Za-z0-9-]+)', body)
            assert found, body[:400]
            command_id = found.group(1).decode()
            self.asked.append(command_id)
            # The answer comes later, when the test says so.
            self.pending[command_id] = route
            return None
        if path == "/api/interface":
            return json_reply(self._interface())
        if path == "/api/auth/verify":
            return json_reply({"authenticated": True})
        if path == "/api/runs/live":
            return json_reply({"halted": False, "halt_reason": None, "limits": LIMITS, "runs": []})
        if path == "/api/runs/stats":
            return json_reply({"budget": {"month_spent": 0, "monthly_budget": 2}})
        if path == "/api/voice/speak":
            self.spoken.append(json.loads(route.request.post_data or "{}").get("text", ""))
            # A real, tiny WAV: the next piece is asked for only after this one played.
            return json_reply({"audio_base64": SILENCE, "audio_mime": "audio/wav"})
        return json_reply([])

    # -- what a person does --------------------------------------------------

    def open(self) -> None:
        self.page.goto(f"{ORIGIN}/")
        self.page.wait_for_function("(window.__aehubStreams || []).length > 0", timeout=30_000)
        self.command_box().wait_for(timeout=30_000)

    def command_box(self) -> Any:
        return self.page.get_by_role("textbox", name="Comando" if self.language == "it" else "Command")

    def ask(self, text: str) -> str:
        before = len(self.asked)
        box = self.command_box()
        box.fill(text)
        box.press("Enter")
        for _ in range(100):
            if len(self.asked) > before:
                break
            self.page.wait_for_timeout(50)
        assert len(self.asked) > before, "the command never reached the backend"
        return self.asked[-1]

    def emit(self, event: str, data: Dict[str, Any]) -> None:
        self.page.evaluate("([type, data]) => window.__aehubEmit(type, data)", [event, data])

    def answer(self, command_id: str, reply: Dict[str, Any]) -> None:
        route = self.pending.pop(command_id)
        route.fulfill(status=200, content_type="application/json", body=json.dumps(reply))

    def lines(self) -> List[str]:
        # The text as written, not as the style shows it (uppercase).
        return [text.strip() for text in self.page.get_by_test_id("answer-draft").all_text_contents()]

    def html(self) -> str:
        return self.page.content()

    def settle(self) -> None:
        self.page.wait_for_timeout(150)

    def close(self) -> None:
        for route in self.pending.values():
            try:
                route.abort()
            except Exception:  # noqa: BLE001 - the window is closing anyway
                pass
        self.context.close()


@pytest.fixture
def app(browser) -> Iterator[Any]:
    opened: List[App] = []

    def make(language: str = "it", voice: str | None = None, size=(1280, 860)) -> App:
        window = App(browser, language, voice, size)
        opened.append(window)
        return window

    yield make
    for window in opened:
        window.close()


def _no_draft_text(window: App, *pieces: str) -> None:
    html = window.html()
    for piece in pieces:
        assert piece not in html, f"the draft {piece!r} is on the page"


# SPOKEN: ONLY "REFINING"


@pytest.mark.parametrize("language", ["it", "en"])
def test_spoken_shows_only_refining_never_the_draft(app, language):
    window = app(language)
    command = window.ask("fai un piano per domani")
    window.emit("answer.class", {"command_id": command, "guess": "long", "estimate": 30})
    working = window.page.get_by_test_id("command-working")
    working.wait_for()

    # processing: the working line stays, the draft is nowhere.
    window.emit("answer.delta", {"text": "Penso a un piano", "command_id": command, "state": "processing"})
    window.settle()
    assert window.lines() == []
    assert working.is_visible()
    _no_draft_text(window, "Penso a un piano")

    # refining: only the word, in English in both languages.
    window.emit("answer.state", {"state": "refining", "command_id": command})
    window.page.get_by_test_id("answer-draft").wait_for()
    assert window.lines() == ["ÆHub · refining"]
    assert window.page.get_by_test_id("command-working").count() == 0
    window.emit("answer.delta", {"text": "Penso a un piano per domani", "command_id": command, "state": "refining"})
    window.settle()
    assert window.lines() == ["ÆHub · refining"]
    _no_draft_text(window, "Penso a un piano", "bozza ·", "draft ·")

    # final: Aurora says it; the word goes, the working line is back.
    window.emit("answer.state", {"state": "final", "command_id": command})
    window.page.get_by_test_id("answer-draft").wait_for(state="detached")
    assert window.page.get_by_test_id("command-working").is_visible()
    _no_draft_text(window, "Penso a un piano")

    # The reply: the answer is in the conversation, nothing else is left.
    window.answer(command, {"transcription": "Domani: palestra alle 8, lavoro alle 10."})
    window.page.get_by_text("Domani: palestra alle 8, lavoro alle 10.", exact=True).wait_for()
    assert window.lines() == []
    assert window.page.get_by_test_id("command-working").count() == 0
    assert window.errors == []


def test_spoken_is_the_default_with_nothing_remembered(app):
    # A first start: no switch remembered, the voice is on.
    window = app("it", voice=None)
    command = window.ask("chi sei?")
    window.emit("answer.delta", {"text": "Sono Aurora", "command_id": command})
    window.settle()
    _no_draft_text(window, "Sono Aurora")
    window.emit("answer.state", {"state": "refining", "command_id": command})
    window.page.get_by_test_id("answer-draft").wait_for()
    assert window.lines() == ["ÆHub · refining"]


def test_refining_before_any_text_and_after_a_reset(app):
    window = app("it", voice="on")
    command = window.ask("controlla la posta")

    # The state may come before the first words: the line shows all the same.
    window.emit("answer.state", {"state": "refining", "command_id": command})
    window.page.get_by_test_id("answer-draft").wait_for()
    assert window.lines() == ["ÆHub · refining"]

    # The Critic sends it back: the line goes, the next attempt's words stay hidden.
    window.emit("answer.reset", {"command_id": command})
    window.page.get_by_test_id("answer-draft").wait_for(state="detached")
    window.emit("answer.delta", {"text": "Hai tre email nuove", "command_id": command})
    window.settle()
    assert window.lines() == []
    _no_draft_text(window, "Hai tre email nuove")

    # Refining again: one line, never two.
    window.emit("answer.state", {"state": "refining", "command_id": command})
    window.emit("answer.state", {"state": "refining", "command_id": command})
    window.settle()
    assert window.lines() == ["ÆHub · refining"]


def test_a_hostile_draft_never_reaches_the_page(app):
    window = app("it", voice="on")
    command = window.ask("leggi la pagina")
    window.emit("answer.state", {"state": "refining", "command_id": command})
    window.emit("answer.delta", {"text": HOSTILE, "command_id": command, "state": "refining"})
    window.settle()
    assert window.lines() == ["ÆHub · refining"]
    _no_draft_text(window, "SEGRETO-BOZZA")
    assert window.page.evaluate("window.__pwned === undefined")


def test_two_commands_each_with_its_own_refining(app):
    window = app("it", voice="on")
    first = window.ask("uno")
    second = window.ask("due")
    assert first != second

    window.emit("answer.delta", {"text": "bozza uno", "command_id": first})
    window.emit("answer.delta", {"text": "bozza due", "command_id": second})
    window.emit("answer.state", {"state": "refining", "command_id": first})
    window.emit("answer.state", {"state": "refining", "command_id": second})
    window.settle()
    assert window.lines() == ["ÆHub · refining", "ÆHub · refining"]
    _no_draft_text(window, "bozza uno", "bozza due")

    # Events of another window's command show nothing here.
    window.emit("answer.state", {"state": "refining", "command_id": "another-window"})
    window.settle()
    assert len(window.lines()) == 2

    window.answer(second, {"transcription": "risposta due"})
    window.page.get_by_text("risposta due", exact=True).wait_for()
    window.settle()
    assert window.lines() == ["ÆHub · refining"]
    window.answer(first, {"transcription": "risposta uno"})
    window.page.get_by_text("risposta uno", exact=True).wait_for()
    window.settle()
    assert window.lines() == []
    _no_draft_text(window, "bozza uno", "bozza due")


def test_refining_fits_the_smallest_window(app):
    window = app("it", voice="on", size=(720, 520))
    command = window.ask("riassumi il documento")
    window.emit("answer.state", {"state": "refining", "command_id": command})
    line = window.page.get_by_test_id("answer-draft")
    line.wait_for()
    assert line.is_visible()
    box = line.bounding_box()
    assert box is not None and box["width"] > 0 and box["height"] > 0


# WRITTEN: THE DRAFT AS BEFORE


def test_written_still_shows_the_draft_and_its_state(app):
    # Voice off, remembered from an earlier start of the app.
    window = app("it", voice="off")
    command = window.ask("scrivi una lista")
    window.emit("answer.delta", {"text": "Ecco la lista", "command_id": command, "state": "processing"})
    window.page.get_by_test_id("answer-draft").wait_for()
    window.page.get_by_test_id("answer-draft").get_by_text("Ecco la lista").wait_for()
    assert "processing" in window.lines()[0]
    window.emit("answer.state", {"state": "refining", "command_id": command})
    window.page.get_by_test_id("draft-state").get_by_text("refining").wait_for()
    assert "bozza" in window.lines()[0]


def test_switching_the_voice_on_mid_answer_hides_the_draft(app):
    window = app("it", voice="off")
    command = window.ask("scrivi una lista")
    window.emit("answer.delta", {"text": "Ecco la lista", "command_id": command, "state": "refining"})
    window.page.get_by_test_id("answer-draft").get_by_text("Ecco la lista").wait_for()

    window.page.locator('button[aria-pressed="false"][title^="Voce spenta"]').click()
    window.page.get_by_text("Ecco la lista").wait_for(state="detached")
    assert window.lines() == ["ÆHub · refining"]

    # And back off: the draft returns as it is.
    window.page.locator('button[aria-pressed="true"][title^="Voce attiva"]').click()
    window.page.get_by_test_id("answer-draft").get_by_text("Ecco la lista").wait_for()


def test_the_switch_is_remembered_across_a_restart(app):
    window = app("it", voice=None)
    window.page.locator('button[aria-pressed="true"][title^="Voce attiva"]').click()
    # The app closed and opened again: same window storage, voice still off.
    window.open()
    command = window.ask("scrivi una lista")
    window.emit("answer.delta", {"text": "Ecco la lista", "command_id": command})
    window.page.get_by_test_id("answer-draft").get_by_text("Ecco la lista").wait_for()


# LINKS: SHOWN, CLICKABLE, NEVER SAID

LINK = "https://aehub.it/guida_utente#voce?x=1&y=2"


@pytest.mark.parametrize("language", ["it", "en"])
def test_a_link_is_clickable_and_never_said(app, language):
    window = app(language, voice="on")
    command = window.ask("dove trovo la guida?")

    # Live sentences: one only a link, one with a link.
    window.emit("answer.speak", {"text": LINK, "command_id": command, "index": 0})
    window.emit("answer.speak", {"text": f"Eccola: {LINK}.", "command_id": command, "index": 1})
    window.page.wait_for_timeout(400)

    window.answer(
        command,
        {
            "transcription": f"La guida è su {LINK}. Anche www.aehub.it, sempre aperto.",
            "audio_base64": "",
            "audio_mime": "",
            "speak": "sentences",
        },
    )
    link = window.page.get_by_role("link", name=LINK, exact=True)
    link.wait_for()
    assert link.get_attribute("href") == LINK
    assert link.get_attribute("target") == "_blank"
    assert "noopener" in (link.get_attribute("rel") or "")
    www = window.page.get_by_role("link", name="www.aehub.it", exact=True)
    assert www.get_attribute("href") == "https://www.aehub.it"
    # The comma after the address is text, not part of the link.
    assert window.page.get_by_text(", sempre aperto.", exact=False).count() >= 1

    for _ in range(40):
        if any("sempre aperto" in text for text in window.spoken):
            break
        window.page.wait_for_timeout(100)
    assert window.spoken, "nothing was said"
    assert "Eccola." in window.spoken
    for text in window.spoken:
        assert "http" not in text.lower() and "www." not in text.lower(), text
    assert window.errors == []


def test_a_click_on_a_link_asks_for_a_new_window(app):
    # In the desktop app a new window is the system browser; here, a popup.
    window = app("it", voice="on")
    # The page itself is not fetched from the internet in a test.
    window.context.route("https://aehub.it/**", lambda route: route.fulfill(status=200, body="guida"))
    command = window.ask("link?")
    window.answer(command, {"transcription": f"Ecco: {LINK}", "speak": "sentences"})
    link = window.page.get_by_role("link", name=LINK, exact=True)
    link.wait_for()
    with window.page.expect_popup() as opened:
        link.click()
    popup = opened.value
    assert popup.url.startswith("https://aehub.it/guida_utente")
    popup.close()
    # The Nucleo stays where it is.
    assert window.page.url == f"{ORIGIN}/"


def test_another_scheme_is_never_a_link(app):
    window = app("it", voice="on")
    command = window.ask("prova")
    window.answer(
        command, {"transcription": "Non cliccare javascript:alert(1) né file:///C:/Windows.", "speak": "sentences"}
    )
    window.page.get_by_text("Non cliccare", exact=False).first.wait_for()
    assert window.page.locator("ol a").count() == 0
