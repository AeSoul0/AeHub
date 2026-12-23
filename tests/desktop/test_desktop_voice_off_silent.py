"""
@file tests/desktop/test_desktop_voice_off_silent.py
@description With the Nucleo's voice switched off (ADR-087) Aurora says
nothing, also for the short replies that do not come from the engine.

Before this, with the voice off, a written message got a written answer,
but some replies were still read aloud: the question of a run waiting on an
approval ("Posso eliminare nota.txt? Sì o no."), the "Ok, procedo." after a
"sì", an instant command ("Fatto: ho aperto Spotify."), the offer of the
agents, a "riprova" with nothing to retry. They do not pass through the
engine's written reply, so they came back without `written` and the live
command marked them `speak: "sentences"`; the Nucleo then said them. And the
Nucleo said any reply marked to be spoken, even with its switch off.

Now:

- backend: with `output="text"` every reply is `written`, on the HTTP reply
  and on the answer.final event, also when the request stopped waiting and
  the answer comes later; with the voice on the same replies are still said;
- frontend: with the switch off nothing reaches /api/voice/speak, whatever
  the reply says: on the HTTP reply, on answer.final after a lost request,
  on run.resumed after an approval of a spoken command, and for a command
  sent with the voice on and switched off before its reply. The written
  reply is shown all the same, in Italian and in English, also in the
  smallest window.

The browser part runs the real static export (what the desktop app serves)
in Chromium, the engine of WebView2 on Windows, with the backend played by
the test. Needs frontend/out and Playwright's Chromium; skipped otherwise,
unless AEHUB_BROWSER_SMOKE=1 asks for them.
"""

from __future__ import annotations

import asyncio
import base64
import io
import json
import re
import wave
from collections.abc import Iterator
from typing import Any, Dict, List
from unittest.mock import AsyncMock

import pytest

from app.agent_engine.command import EngineResult
from app.agent_engine.reply.spoken import replying
from app.agents.command import live, respond, speech
from app.agents.command.channels import _mode
from app.core.security import Principal, RoleEnum

OWNER = Principal(id="owner-silent", role=RoleEnum.ADMIN, workspace_id="workspace-silent")

# The short replies that never pass through the engine's written answer.
CONFIRMATION = "Ok, procedo."
QUESTION = "Posso eliminare nota.txt? Sì o no."
INSTANT = "Fatto: ho aperto Spotify."


# BACKEND: EVERY REPLY WRITTEN WITH THE VOICE OFF


class _Engine:
    def __init__(self, result: Any = "Dall'engine.") -> None:
        self.result = result

    async def execute(self, command: Any) -> EngineResult:
        return EngineResult(self.result, "run-silent")


@pytest.fixture
def events(monkeypatch: pytest.MonkeyPatch) -> List[tuple]:
    seen: List[tuple] = []

    async def publish(session_id: str, event_type: str, data: Any, workspace_id: str = "") -> None:
        seen.append((event_type, data))

    monkeypatch.setattr("app.core.event_bus.event_bus.publish", publish)
    monkeypatch.setattr(respond, "get_agent_engine", AsyncMock(return_value=_Engine()))
    monkeypatch.setattr(respond, "_announce_class", AsyncMock())
    speak = AsyncMock(return_value=("UklGRg==", "audio/wav"))
    monkeypatch.setattr(speech, "speak", speak)
    monkeypatch.setattr(respond, "_decision_reply", AsyncMock(return_value=None))
    monkeypatch.setattr(respond, "_instant_reply", AsyncMock(return_value=None))
    monkeypatch.setattr(respond, "_slash_reply", AsyncMock(return_value=(None, None)))
    return seen


def _short_reply(text: str, **extra: Any) -> Dict[str, Any]:
    return {"transcription": text, "audio_base64": "", "audio_mime": "", **extra}


async def _ask(text: str, output: str, delivery: str = "live") -> Dict[str, Any]:
    return await respond.generate_ai_response(
        text, "", "", "session-silent", OWNER, delivery=delivery, command_id="c-silent", output=output
    )


def _final(seen: List[tuple]) -> Dict[str, Any]:
    finals = [data for kind, data in seen if kind == "answer.final"]
    assert len(finals) == 1, seen
    return finals[0]["reply"]


SHORT_PATHS = [
    pytest.param("_decision_reply", _short_reply(CONFIRMATION, decision="allow"), id="approval-yes"),
    pytest.param("_instant_reply", _short_reply(INSTANT, instant={"tool": "open_app", "ms": 4, "success": True}), id="instant"),
]


@pytest.mark.parametrize(("handler", "reply"), SHORT_PATHS)
async def test_a_short_reply_is_written_with_the_voice_off(events, monkeypatch, handler, reply) -> None:
    monkeypatch.setattr(respond, handler, AsyncMock(return_value=dict(reply)))

    answer = await _ask("sì", "text")

    assert answer["transcription"] == reply["transcription"]
    assert answer["written"] is True and "speak" not in answer
    final = _final(events)
    assert final["written"] is True and "speak" not in final
    speech.speak.assert_not_awaited()  # type: ignore[attr-defined]


@pytest.mark.parametrize(("handler", "reply"), SHORT_PATHS)
async def test_the_same_short_reply_is_still_said_with_the_voice_on(events, monkeypatch, handler, reply) -> None:
    monkeypatch.setattr(respond, handler, AsyncMock(return_value=dict(reply)))

    answer = await _ask("sì", "voice")

    assert not answer.get("written")
    assert answer["speak"] == "sentences"
    assert _final(events)["speak"] == "sentences"


async def test_the_question_of_a_parked_run_is_written_with_the_voice_off(events, monkeypatch) -> None:
    parked = {"status": "WAITING_APPROVAL", "run_id": "run-silent"}
    monkeypatch.setattr(respond, "get_agent_engine", AsyncMock(return_value=_Engine(parked)))
    monkeypatch.setattr(respond, "_parked_question", AsyncMock(return_value=QUESTION))

    answer = await _ask("elimina nota.txt", "text")

    assert answer["awaiting_approval"] is True
    assert answer["transcription"] == QUESTION
    assert answer["written"] is True and answer["audio_base64"] == ""
    assert _final(events)["written"] is True
    speech.speak.assert_not_awaited()  # type: ignore[attr-defined]


async def test_the_offer_of_the_agents_is_written_with_the_voice_off(events, monkeypatch) -> None:
    from app.agent_engine import chat

    monkeypatch.setattr(respond, "_execute_intent", AsyncMock(side_effect=AssertionError("not the engine")))
    monkeypatch.setattr(chat, "complexity", lambda text: "multi_step")
    monkeypatch.setattr(chat, "question", lambda reason, language: "Vuoi che ci lavorino gli agenti?")
    monkeypatch.setattr(chat, "said", lambda reason, language: "più passaggi")
    monkeypatch.setattr(chat, "propose", lambda *args: None)
    monkeypatch.setattr(chat, "take_proposal", lambda *args: None)

    token = _mode.set("chat")
    try:
        answer = await _ask("fai tre cose", "text")
    finally:
        _mode.reset(token)

    assert answer["agent_proposal"] == "più passaggi"
    assert answer["written"] is True and "speak" not in answer
    speech.speak.assert_not_awaited()  # type: ignore[attr-defined]


async def test_a_reply_that_comes_after_the_request_is_written_too(events, monkeypatch) -> None:
    # The request stopped waiting (Z1): the answer reaches the Nucleo later, as an event.
    release = asyncio.Event()

    async def slow(*args: Any, **kwargs: Any) -> Dict[str, Any]:
        await release.wait()
        return _short_reply(CONFIRMATION)

    monkeypatch.setattr(respond, "_decision_reply", slow)
    monkeypatch.setenv("AEHUB_ANSWER_TIMEOUT_SECONDS", "0.05")

    first = await _ask("sì", "text")
    assert first.get("working") is True
    release.set()
    for _ in range(100):
        if any(kind == "answer.final" for kind, _ in events):
            break
        await asyncio.sleep(0.01)
    final = _final(events)
    assert final["transcription"] == CONFIRMATION
    assert final["written"] is True and "speak" not in final


async def test_a_command_that_is_not_live_is_written_too(events, monkeypatch) -> None:
    monkeypatch.setattr(respond, "_decision_reply", AsyncMock(return_value=_short_reply(CONFIRMATION)))
    answer = await _ask("sì", "text", delivery="full")
    assert answer["written"] is True and answer["audio_base64"] == ""
    assert not [kind for kind, _ in events if kind == "answer.final"]


def test_mark_written_or_spoken_follows_the_switch() -> None:
    with replying(False):
        reply: Dict[str, Any] = {"transcription": "x"}
        live.mark_written_or_spoken(reply)
        assert reply == {"transcription": "x", "written": True}
    with replying(True):
        reply = {"transcription": "x"}
        live.mark_written_or_spoken(reply)
        assert reply == {"transcription": "x", "speak": "sentences"}
        # Already written with the voice on (a slot that was only written): not said.
        reply = {"transcription": "x", "written": True}
        live.mark_written_or_spoken(reply)
        assert "speak" not in reply


# FRONTEND: THE SWITCH OFF SAYS NOTHING, WHATEVER THE REPLY

ORIGIN = "http://127.0.0.1:47132"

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
    // Every sound played goes through decodeAudioData: counted here.
    window.__aehubPlayed = 0;
    const decode = AudioContext.prototype.decodeAudioData;
    AudioContext.prototype.decodeAudioData = function (...args) {
        window.__aehubPlayed += 1;
        return decode.apply(this, args);
    };
    window.__aehubEmit = (type, data) => {
        for (const stream of window.__aehubStreams || []) {
            stream.onmessage && stream.onmessage({ data: JSON.stringify({ type, data }) });
        }
    };
})();
"""


def _silence() -> str:
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as sound:
        sound.setnchannels(1)
        sound.setsampwidth(2)
        sound.setframerate(16000)
        sound.writeframes(b"\x00\x00" * 1600)
    return base64.b64encode(buffer.getvalue()).decode("ascii")


SILENCE = _silence()


class Window:
    """The Nucleo, with the backend played by the test: it records what is asked to be said."""

    def __init__(self, browser: Any, language: str, voice: str, size: tuple[int, int]) -> None:
        from desktop_browser import localized_context

        self.language = language
        self.asked: List[str] = []
        self.outputs: List[str] = []
        self.spoken: List[str] = []
        self.pending: Dict[str, Any] = {}
        self.errors: List[str] = []
        self.context = localized_context(browser, language, size, set_language=False)
        self.context.add_init_script(FAKE_STREAM)
        self.context.add_init_script(
            f"try {{ localStorage.setItem('aehub.nucleo.voice', {json.dumps(voice)}); }} catch (e) {{}}"
        )
        self.context.route(f"{ORIGIN}/**", self._serve)
        self.page = self.context.new_page()
        self.page.on("pageerror", lambda error: self.errors.append(str(error)))
        self.page.goto(f"{ORIGIN}/")
        self.page.wait_for_function("(window.__aehubStreams || []).length > 0", timeout=30_000)
        self.box().wait_for(timeout=30_000)

    def _serve(self, route: Any) -> None:
        from desktop_export import LIMITS, interface_reply, serve_export

        path = route.request.url[len(ORIGIN) :].split("?", 1)[0]
        if not path.startswith("/api/"):
            return serve_export(route, path)

        def reply(body: Any) -> None:
            route.fulfill(status=200, content_type="application/json", body=json.dumps(body))

        if path == "/api/orchestrator/ask":
            body = route.request.post_data_buffer or b""
            found = re.search(rb'name="command_id"\r\n\r\n([A-Za-z0-9-]+)', body)
            assert found, body[:400]
            output = re.search(rb'name="output"\r\n\r\n([a-z]+)', body)
            self.outputs.append(output.group(1).decode() if output else "voice")
            self.asked.append(found.group(1).decode())
            self.pending[self.asked[-1]] = route
            return None
        if path == "/api/interface":
            voice = "it_IT-paola-medium" if self.language == "it" else "en_US-amy-medium"
            return reply({**interface_reply(self.language, voice=voice), "busy_messages": "parallel"})
        if path == "/api/auth/verify":
            return reply({"authenticated": True})
        if path == "/api/runs/live":
            return reply({"halted": False, "halt_reason": None, "limits": LIMITS, "runs": []})
        if path == "/api/runs/stats":
            return reply({"budget": {"month_spent": 0, "monthly_budget": 2}})
        if path == "/api/voice/speak":
            self.spoken.append(json.loads(route.request.post_data or "{}").get("text", ""))
            return reply({"audio_base64": SILENCE, "audio_mime": "audio/wav"})
        return reply([])

    def box(self) -> Any:
        return self.page.get_by_role("textbox", name="Comando" if self.language == "it" else "Command")

    def ask(self, text: str) -> str:
        before = len(self.asked)
        self.box().fill(text)
        self.box().press("Enter")
        for _ in range(100):
            if len(self.asked) > before:
                break
            self.page.wait_for_timeout(50)
        assert len(self.asked) > before, "the command never reached the backend"
        return self.asked[-1]

    def answer(self, command: str, reply: Dict[str, Any]) -> None:
        self.pending.pop(command).fulfill(status=200, content_type="application/json", body=json.dumps(reply))

    def emit(self, event: str, data: Dict[str, Any]) -> None:
        self.page.evaluate("([type, data]) => window.__aehubEmit(type, data)", [event, data])

    def shows(self, text: str) -> None:
        self.page.get_by_text(text, exact=False).first.wait_for(timeout=10_000)

    def quiet_for_a_while(self) -> None:
        # Long enough for a sentence to be asked for, had the Nucleo wanted to say it.
        self.page.wait_for_timeout(700)
        assert self.spoken == [], f"said with the voice off: {self.spoken}"

    def switch(self) -> None:
        on = "Voce attiva" if self.language == "it" else "Voice on"
        self.page.locator(f'button[aria-pressed="true"][title^="{on}"]').click()

    def close(self) -> None:
        for route in self.pending.values():
            try:
                route.abort()
            except Exception:  # noqa: BLE001 - the window is closing anyway
                pass
        self.context.close()


@pytest.fixture
def window(browser) -> Iterator[Any]:
    opened: List[Window] = []

    def make(language: str = "it", voice: str = "off", size: tuple[int, int] = (1280, 860)) -> Window:
        opened.append(Window(browser, language, voice, size))
        return opened[-1]

    yield make
    for each in opened:
        each.close()


# What an older backend, or a reply asked for with the voice on, sends: marked to be said.
SAID = {"audio_base64": "", "audio_mime": "", "speak": "sentences"}


@pytest.mark.parametrize("language", ["it", "en"])
def test_a_confirmation_is_shown_and_never_said(window, language) -> None:
    app = window(language)
    command = app.ask("sì")
    assert app.outputs[-1] == "text"
    app.answer(command, {"transcription": CONFIRMATION, "decision": "allow", **SAID})
    app.shows(CONFIRMATION)
    app.quiet_for_a_while()
    assert app.errors == []


def test_the_question_of_an_approval_is_shown_and_never_said(window) -> None:
    app = window("it")
    command = app.ask("elimina nota.txt")
    app.answer(command, {"transcription": QUESTION, "awaiting_approval": True, **SAID})
    app.shows("Posso eliminare nota.txt?")
    app.quiet_for_a_while()


def test_a_reply_with_its_own_audio_is_not_played(window) -> None:
    # Audio in the reply itself (delivery "full"): not played either.
    app = window("it")
    command = app.ask("apri spotify")
    app.answer(command, {"transcription": INSTANT, "audio_base64": SILENCE, "audio_mime": "audio/wav"})
    app.shows(INSTANT)
    app.quiet_for_a_while()
    assert app.page.evaluate("window.__aehubPlayed") == 0


def test_a_reply_after_a_lost_request_is_never_said(window) -> None:
    app = window("it")
    command = app.ask("sì")
    # The request stops waiting; the answer comes as an event.
    app.answer(command, {"transcription": "", "audio_base64": "", "audio_mime": "", "working": True})
    app.page.wait_for_timeout(200)
    app.emit("answer.final", {"command_id": command, "reply": {"transcription": CONFIRMATION, "speak": "sentences"}})
    app.shows(CONFIRMATION)
    app.quiet_for_a_while()


def test_a_spoken_command_resumed_after_approval_is_never_said(window) -> None:
    app = window("it")
    app.emit("run.resumed", {"run_id": "run-1", "input_channel": "voice", "result": "Ho eliminato nota.txt."})
    app.shows("Ho eliminato nota.txt.")
    app.quiet_for_a_while()


def test_switched_off_before_the_reply_says_nothing(window) -> None:
    app = window("it", voice="on")
    command = app.ask("sì")
    assert app.outputs[-1] == "voice"
    app.switch()
    app.answer(command, {"transcription": CONFIRMATION, **SAID})
    app.shows(CONFIRMATION)
    app.quiet_for_a_while()


def test_the_smallest_window_shows_the_reply_and_stays_quiet(window) -> None:
    app = window("it", size=(720, 520))
    command = app.ask("sì")
    app.answer(command, {"transcription": CONFIRMATION, **SAID})
    app.shows(CONFIRMATION)
    app.quiet_for_a_while()


@pytest.mark.parametrize("language", ["it", "en"])
def test_with_the_voice_on_the_confirmation_is_still_said(window, language) -> None:
    # The control: the same reply, voice on, reaches the voice.
    app = window(language, voice="on")
    command = app.ask("sì")
    app.answer(command, {"transcription": CONFIRMATION, **SAID})
    app.shows(CONFIRMATION)
    for _ in range(50):
        if app.spoken:
            break
        app.page.wait_for_timeout(100)
    assert app.spoken == [CONFIRMATION]
    for _ in range(50):
        if app.page.evaluate("window.__aehubPlayed"):
            break
        app.page.wait_for_timeout(100)
    assert app.page.evaluate("window.__aehubPlayed") >= 1
