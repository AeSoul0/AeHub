"""
@file tests/desktop/test_desktop_session_during_run.py
@description The Control Plane opened while Aurora is thinking (point 1 of the post-1.1.0 roadmap).

The bug: going from the Nucleo to the Control Plane while Aurora was
thinking left the window on "Checking the session…". Two causes, each
covered here, on the system the app is installed on (Windows and Linux):

1. The engine: the first request of a provider imported its SDK and built
   its client on the event loop, seconds on a cold start (far more on
   Windows with the antivirus reading every file); every other request,
   the session check included, waited with it.
2. The page: each page asked for the session again from scratch, with no
   limit, and showed nothing else meanwhile.

- in-process: a model that takes seconds to build no longer stops the
  engine's other requests;
- real engine, real PostgreSQL, static export in Chromium: in and out of the
  Control Plane during a run, the answer goes on and is in the conversation
  on the way back, once; also when the request's reply reaches the page
  before the command's end event, as on Windows, where it was lost;
- static export in Chromium, backend played by the test: a session check
  the engine never answers ends in a message and Retry (in Italian and
  English), and Retry works; a narrow window too.

The browser parts need the static export (frontend/out) and Playwright's
Chromium (AEHUB_BROWSER_SMOKE=1); the engine part needs PostgreSQL with
pgvector, like the experience suite.
"""

from __future__ import annotations

import asyncio
import json
import mimetypes
import sys
import time
from pathlib import Path
from typing import Any, Dict, List

import desktop_harness as harness
import pytest
from desktop_browser import launch_chromium

WINDOWS = sys.platform == "win32"
ORIGIN = "http://127.0.0.1:47133"

# The page gives up on the session check after this many seconds (lib/session.ts).
SESSION_CHECK_SECONDS = 10
# Seconds a page of the Control Plane may take to show during a run.
OPEN_DURING_RUN = 8 if WINDOWS else 4
THINKING_ANSWER = "The sky is blue because of Rayleigh scattering."


# 1. THE ENGINE: A SLOW MODEL BUILD DOES NOT FREEZE IT


def test_a_model_that_takes_seconds_to_build_does_not_stop_other_requests(monkeypatch):
    """
    The engine's other requests (the session check among them) are served
    while the first request of a provider loads its SDK.
    """
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))
    from app.agent_engine.adapters.pydantic_ai_adapter import PydanticAIAdapter

    # A closed port: the request fails at once, without leaving the machine.
    adapter = PydanticAIAdapter(
        "slow-model", "openai", api_key="test-only", base_url="http://127.0.0.1:9/v1", timeout=5
    )
    built = adapter._build_model

    def slow_build() -> Any:
        time.sleep(1.5)  # a cold import, as on Windows with the antivirus
        return built()

    monkeypatch.setattr(adapter, "_build_model", slow_build)

    async def scenario() -> float:
        longest = 0.0
        done = False

        async def other_requests() -> None:
            nonlocal longest
            last = time.monotonic()
            while not done:
                await asyncio.sleep(0.05)
                now = time.monotonic()
                longest = max(longest, now - last)
                last = now

        ticker = asyncio.create_task(other_requests())
        try:
            # The request itself fails (no network): only the wait before it matters.
            await asyncio.wait_for(adapter.generate({"task": {"description": "hi"}}), timeout=30)
        except Exception:  # noqa: BLE001 - nothing listens on port 9, by design
            pass
        finally:
            done = True
            await ticker
        return longest

    longest = asyncio.run(scenario())
    assert longest < 0.75, f"The event loop stopped for {longest:.2f} s while the model was built."


# 2. THE REAL ENGINE: IN AND OUT OF THE CONTROL PLANE DURING A RUN


class ThinkingModel(harness.FakeModelServer):
    """A model that takes its time and answers in words, with no tool to approve."""

    def answer(self, body: Dict[str, Any]) -> Dict[str, Any]:
        reply = super().answer(body)
        if body["model"] != harness.CRITIC:
            reply["choices"][0]["message"] = {"role": "assistant", "content": THINKING_ANSWER}
        return reply


# On Windows (WebView2 and Chromium alike) the reply of the request often
# reaches the page before the command's end event: then it went to the
# Nucleo that was left, and was lost once the Nucleo was back on screen
# (CI, PR #289). Holding the end events back makes that order certain here.
REPLY_FIRST = """
(() => {
    const Native = window.EventSource;
    window.EventSource = class extends Native {
        set onmessage(handler) {
            super.onmessage = (message) => {
                const late = /"type":\\s*"answer\\.(final|failed)"/.test(message.data);
                if (late) setTimeout(() => handler(message), 4000);
                else handler(message);
            };
        }
    };
})();
"""


@harness.requires_engine()
@harness.requires_browser()
@pytest.mark.parametrize("order", ["as it comes", "reply first"])
def test_the_control_plane_during_a_run_and_back_to_the_answer(tmp_path, order):
    from playwright.sync_api import expect, sync_playwright

    with ThinkingModel() as model:
        engine = harness.Engine(tmp_path, model, harness.EXPORT)

        with harness.running_engine(engine), sync_playwright() as playwright:
            browser = launch_chromium(playwright)
            context = browser.new_context(viewport={"width": 1280, "height": 860})
            if order == "reply first":
                context.add_init_script(REPLY_FIRST)
            context.add_init_script(harness.AGENT_ON)
            page = context.new_page()
            errors: List[str] = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            sent: List[str] = []
            page.on(
                "request", lambda request: request.url.endswith("/api/orchestrator/ask") and sent.append(request.url)
            )

            try:
                page.goto(engine.launch_url)
                page.wait_for_url(f"{engine.origin}/control-plane**")
                harness.configure_models(
                    lambda path, body: context.request.put(f"{engine.origin}{path}", data=body).json(),
                    lambda path: context.request.post(f"{engine.origin}{path}").json(),
                )

                page.goto(f"{engine.origin}/")
                expect(page.get_by_test_id("engine-state").locator("[data-state='live']")).to_be_visible(timeout=30_000)
                # Each answer of the model takes seconds: Aurora is thinking.
                model.delay = 6
                command = page.get_by_role("textbox", name="Command")
                command.fill("Why is the sky blue?")
                command.press("Enter")
                harness.wait_for(lambda: model.requests or None, 30, "the model to be asked")

                # To the Control Plane and its settings while the model thinks.
                started = time.perf_counter()
                page.get_by_role("link", name="Control Plane").click()
                sections = page.get_by_role("navigation", name="Sections")
                expect(sections).to_be_visible(timeout=OPEN_DURING_RUN * 1000)
                sections.get_by_role("link", name="SETTINGS").click()
                expect(page.get_by_role("heading").first).to_be_visible(timeout=OPEN_DURING_RUN * 1000)
                assert time.perf_counter() - started < OPEN_DURING_RUN * 2
                expect(page.get_by_text("Checking the session…")).to_have_count(0)

                # Back in the conversation: the run went on, the answer is there.
                page.get_by_role("link", name="← Nucleo").click()
                conversation = page.get_by_role("complementary", name="Conversation")
                expect(conversation.get_by_text(THINKING_ANSWER).first).to_be_visible(timeout=90_000)
                # Once: the end event that follows the reply repeats nothing.
                page.wait_for_timeout(5_000 if order == "reply first" else 500)
                shown = conversation.get_by_text(THINKING_ANSWER, exact=True)
                assert shown.count() == 1, shown.count()
                # The command was not sent again by the visit, and the sphere is no longer thinking.
                assert len(sent) == 1, sent
                expect(page.get_by_text("THINKING")).to_have_count(0, timeout=10_000)
            finally:
                model.delay = 0
                context.close()
                browser.close()

            assert errors == []

    harness.wait_for(lambda: not harness.pg_ctl_status(engine.data_dir) or None, 30, "Postgres to stop")


# 3. THE PAGE: A SESSION CHECK THE ENGINE NEVER ANSWERS


class BusyEngine:
    """The app in a window; the backend, played by the test, leaves the session check unanswered."""

    def __init__(self, browser: Any, language: str, size: tuple[int, int] = (1280, 860)) -> None:
        self.language = language
        self.answering = False
        self.checks = 0
        self.errors: List[str] = []
        self.context = browser.new_context(
            locale="it-IT" if language == "it" else "en-US", viewport={"width": size[0], "height": size[1]}
        )
        self.context.add_init_script(
            f"try {{ localStorage.setItem('aehub.language', {json.dumps(language)}); }} catch (e) {{}}"
        )
        self.context.route(f"{ORIGIN}/**", self._serve)
        self.context.add_init_script(harness.AGENT_ON)
        self.page = self.context.new_page()
        self.page.on("pageerror", lambda error: self.errors.append(str(error)))

    def _serve(self, route: Any) -> None:
        path = route.request.url[len(ORIGIN) :].split("?", 1)[0]
        if path == "/api/auth/verify":
            self.checks += 1
            if not self.answering:
                return None  # the engine is busy: no answer, ever
            return route.fulfill(status=200, content_type="application/json", body='{"status": "ok"}')
        if path == "/api/interface":
            body = {
                "language": self.language,
                "languages": ["en", "it"],
                "voice_language_warning": False,
                "voice": {
                    "enabled": False,
                    "engine": "piper",
                    "name": "",
                    "language": self.language,
                    "barge_in": False,
                },
                "wake": {"word": "off", "label": "", "threshold": 0.5},
            }
            return route.fulfill(status=200, content_type="application/json", body=json.dumps(body))
        if path.startswith("/api/"):
            return route.fulfill(status=200, content_type="application/json", body="[]")
        file = harness.EXPORT / path.lstrip("/")
        if path.endswith("/") or file.is_dir():
            file = file / "index.html"
        if not file.is_file():
            html = file.with_suffix(".html")
            file = html if html.is_file() else harness.EXPORT / "index.html"
        kind = mimetypes.guess_type(file.name)[0] or "application/octet-stream"
        return route.fulfill(status=200, content_type=kind, body=file.read_bytes())

    def close(self) -> None:
        self.context.close()


TIMEOUT_TEXT = {
    "it": f"ÆHub non ha risposto entro {SESSION_CHECK_SECONDS} secondi",
    "en": f"ÆHub did not answer within {SESSION_CHECK_SECONDS} seconds",
}
RETRY = {"it": "Riprova", "en": "Retry"}


@pytest.mark.parametrize(
    ("language", "size"),
    [("it", (1280, 860)), ("en", (1280, 860)), ("it", (360, 740))],
    ids=["italian", "english", "narrow-window"],
)
def test_a_session_check_never_answered_ends_in_a_message_and_retry(browser, language, size):
    from playwright.sync_api import expect

    app = BusyEngine(browser, language, size)
    try:
        app.page.goto(f"{ORIGIN}/control-plane/approvals/")
        expect(app.page.get_by_role("status")).to_be_visible(timeout=30_000)

        # It gives up by itself after its timeout (with a little margin).
        alert = app.page.get_by_role("alert").filter(has_text="ÆHub")
        expect(alert).to_contain_text(TIMEOUT_TEXT[language], timeout=(SESSION_CHECK_SECONDS + 10) * 1000)
        retry = app.page.get_by_role("button", name=RETRY[language])
        expect(retry).to_be_visible()
        retry.focus()
        expect(retry).to_be_focused()

        # The engine answers again: Retry opens the page.
        app.answering = True
        retry.click()
        expect(app.page.get_by_role("navigation", name="Sezioni" if language == "it" else "Sections")).to_be_visible(
            timeout=10_000
        )
        assert app.checks >= 2
        assert app.errors == []
    finally:
        app.close()
