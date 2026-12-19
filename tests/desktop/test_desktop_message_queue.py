"""
@file tests/desktop/test_desktop_message_queue.py
@description Messages written while Aurora works (point 5 of the post-1.1.0 roadmap).

On the system the app is installed on (Windows and Linux), with the real
engine, real PostgreSQL and the static export in Chromium:

- steer, through the API: a note sent to a running command reaches the
  model at its next step, and the answer follows it; once the command has
  ended the same note is refused as not_running (the Nucleo queues it);
  empty, too long and malformed notes are refused;
- queue, in the page: a message written while Aurora thinks waits in the
  queue; a reload while the answer is still being written (as a crash or a
  restart of the window) keeps the queue, paused, in the browser's
  IndexedDB, and nothing is sent until Resume; then it goes;
- steer, in the page: with AEHUB_BUSY_MESSAGES=steer the message goes to
  the answer being written, the conversation says so, and the answer
  follows it; SETTINGS shows the choice.

In Italian at 360 px and in English at 1280 px. The browser parts need the
static export (frontend/out) and Playwright's Chromium (AEHUB_BROWSER_SMOKE=1);
the engine needs PostgreSQL with pgvector, like the experience suite.
"""

from __future__ import annotations

import json
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Dict, List

import desktop_harness as harness
import pytest
from desktop_browser import launch_page, screenshot

WINDOWS = sys.platform == "win32"
NOTE = "Shorter, please"
SHORT = "Short answer."


class WordsModel(harness.FakeModelServer):
    """A model that answers in words; once it reads the note, it answers short."""

    def answer(self, body: Dict[str, Any]) -> Dict[str, Any]:
        reply = super().answer(body)
        if body["model"] != harness.CRITIC:
            text = SHORT if NOTE in json.dumps(body["messages"]) else f"Long answer number {len(self.requests)}."
            reply["choices"][0]["message"] = {"role": "assistant", "content": text}
        return reply

    def asked(self, words: str) -> List[Dict[str, Any]]:
        """The worker's requests that carry these words."""
        return [body for body in list(self.requests) if body["model"] != harness.CRITIC and words in json.dumps(body["messages"])]


def _settle(model: WordsModel, quiet: float = 3.0, timeout: float = 120) -> None:
    """Until the model has had no request for `quiet` seconds: the commands ended."""
    deadline = time.monotonic() + timeout
    seen, since = len(model.requests), time.monotonic()
    while time.monotonic() < deadline:
        time.sleep(0.25)
        if len(model.requests) != seen:
            seen, since = len(model.requests), time.monotonic()
        elif time.monotonic() - since >= quiet + model.delay:
            return
    raise AssertionError("The model kept being asked.")


# 1. STEER THROUGH THE API


@harness.requires_engine()
def test_a_note_reaches_the_running_command_and_its_answer_follows_it(tmp_path):
    with WordsModel() as model:
        engine = harness.Engine(tmp_path, model, harness.EXPORT)
        with harness.running_engine(engine), engine.client() as client:
            harness.configure_models(lambda path, body: client.put(path, json=body).json(), lambda path: client.post(path).json())

            # Malformed notes are refused before anything else.
            def steer(command_id: str, text: str, note_id: str = "note-1") -> Any:
                return client.post(
                    "/api/orchestrator/steer", json={"command_id": command_id, "note_id": note_id, "text": text}
                )

            assert steer("bad id!", NOTE).status_code == 422
            assert steer("cmd-1", NOTE, note_id="").status_code == 422
            assert steer("cmd-1", "   ").status_code == 422
            assert steer("cmd-1", "x" * 5000).status_code == 413
            # No command with that id runs: the Nucleo queues the message instead.
            assert steer("cmd-1", NOTE).json() == {"status": "not_running"}

            model.delay = 2.5
            with ThreadPoolExecutor(max_workers=1) as pool:
                asked = pool.submit(
                    client.post,
                    "/api/orchestrator/ask",
                    data={"text": "Explain why the sky is blue.", "delivery": "live", "command_id": "cmd-1"},
                )
                harness.wait_for(lambda: model.asked("sky is blue") or None, 60, "the model to be asked")
                assert steer("cmd-1", NOTE).json() == {"status": "accepted"}
                reply = asked.result(timeout=180)
            model.delay = 0

            assert reply.status_code == 200, reply.text
            # The model read the note after the task, and the answer followed it.
            assert model.asked(NOTE), "The note never reached the model."
            assert SHORT in json.dumps(reply.json()), reply.json()
            # The command ended: the same note now goes in the queue.
            assert steer("cmd-1", NOTE, note_id="note-2").json() == {"status": "not_running"}

    harness.wait_for(lambda: not harness.pg_ctl_status(engine.data_dir) or None, 30, "Postgres to stop")


# 2. QUEUE AND STEER IN THE PAGE


TEXT = {
    "en": {
        "command": "Command",
        "queued": "Queued · 1",
        "paused": "Paused: nothing goes until you resume.",
        "resume": "Resume",
        "steered": "Sent to the answer being written.",
        "card": "Messages written while Aurora works",
        "field": "While Aurora works, a new message",
    },
    "it": {
        "command": "Comando",
        "queued": "In coda · 1",
        "paused": "In pausa: non parte niente finché non riprendi.",
        "resume": "Riprendi",
        "steered": "Inviato alla risposta in corso.",
        "card": "Messaggi scritti mentre Aurora lavora",
        "field": "Mentre Aurora lavora, un nuovo messaggio",
    },
}


@harness.requires_engine()
@harness.requires_browser()
@pytest.mark.parametrize(
    ("language", "size"), [("it", (360, 740)), ("en", (1280, 860))], ids=["italian-narrow", "english"]
)
def test_the_queue_survives_a_reload_paused_and_steer_reaches_the_answer(tmp_path, language, size):
    from playwright.sync_api import expect, sync_playwright

    say = TEXT[language]
    with WordsModel() as model:
        engine = harness.Engine(tmp_path, model, harness.EXPORT)

        with harness.running_engine(engine), sync_playwright() as playwright:
            errors: List[str] = []
            browser, context, page = launch_page(playwright, language, size, errors, init_script=harness.AGENT_ON)

            def put(path: str, body: Dict[str, Any]) -> Any:
                return context.request.put(f"{engine.origin}{path}", data=body).json()

            try:
                page.goto(engine.launch_url)
                page.wait_for_url(f"{engine.origin}/control-plane**")
                harness.configure_models(put, lambda path: context.request.post(f"{engine.origin}{path}").json())
                language_set = context.request.put(
                    f"{engine.origin}/api/settings", data={"values": {"AEHUB_UI_LANGUAGE": language}}
                )
                assert language_set.ok, language_set.text()

                # --- Queue (the default) -----------------------------------
                page.goto(f"{engine.origin}/")
                expect(page.get_by_test_id("engine-state").locator("[data-state='live']")).to_have_count(1, timeout=30_000)
                model.delay = 6
                command = page.get_by_role("textbox", name=say["command"])
                command.fill("Tell me about apples")
                command.press("Enter")
                harness.wait_for(lambda: model.asked("apples") or None, 60, "the model to be asked")

                command.fill("Tell me about pears")
                command.press("Enter")
                tray = page.get_by_role("region", name="Messaggi in coda" if language == "it" else "Queued messages")
                expect(tray.get_by_text(say["queued"])).to_be_visible(timeout=10_000)
                screenshot(page, f"queue-{language}-{size[0]}.png")

                # The window reloads while the answer is still being written.
                page.reload()
                expect(tray.get_by_text(say["queued"])).to_be_visible(timeout=30_000)
                expect(tray.get_by_text(say["paused"])).to_be_visible()
                expect(tray.get_by_text("Tell me about pears")).to_be_visible()
                screenshot(page, f"queue-paused-{language}-{size[0]}.png")

                # Paused: the first command ends and nothing else goes.
                model.delay = 0
                _settle(model)
                assert model.asked("pears") == [], "A paused queue sent its message."

                tray.get_by_role("button", name=say["resume"]).click()
                harness.wait_for(lambda: model.asked("pears") or None, 60, "the queued message to be sent")
                expect(tray).to_have_count(0, timeout=30_000)
                _settle(model)

                # --- Steer --------------------------------------------------
                chosen = context.request.put(f"{engine.origin}/api/settings", data={"values": {"AEHUB_BUSY_MESSAGES": "steer"}})
                assert chosen.ok, chosen.text()
                page.reload()
                expect(page.get_by_test_id("engine-state").locator("[data-state='live']")).to_have_count(1, timeout=30_000)
                model.delay = 4
                command.fill("Tell me about plums")
                command.press("Enter")
                harness.wait_for(lambda: model.asked("plums") or None, 60, "the model to be asked")
                command.fill(NOTE)
                command.press("Enter")
                expect(page.get_by_text(say["steered"]).first).to_be_visible(timeout=10_000)
                expect(tray).to_have_count(0)
                screenshot(page, f"steer-{language}-{size[0]}.png")
                harness.wait_for(lambda: model.asked(NOTE) or None, 60, "the note to reach the model")
                expect(page.get_by_text(SHORT).first).to_be_visible(timeout=60_000)
                model.delay = 0

                # SETTINGS shows the choice.
                page.goto(f"{engine.origin}/control-plane/settings/")
                expect(page.get_by_text(say["card"]).first).to_be_visible(timeout=30_000)
                field = page.get_by_label(say["field"], exact=True)
                expect(field).to_have_value("steer")
                field.scroll_into_view_if_needed()
                screenshot(page, f"settings-{language}-{size[0]}.png")
            finally:
                model.delay = 0
                context.close()
                browser.close()

            assert errors == []

    harness.wait_for(lambda: not harness.pg_ctl_status(engine.data_dir) or None, 30, "Postgres to stop")
