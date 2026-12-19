"""
@file tests/desktop/test_desktop_slash.py
@description Slash commands run with no model (roadmap point 13, ADR-113),
in the desktop app on the system it runs on: the real engine with its own
Postgres and **no model connected** (no role configured, no key), a home
folder with a space and non-ASCII letters (as C:\\Users\\Renée), and a real
Chromium on the static export, Italian on a narrow window and English on a
wide one.

- "/" opens the menu; it filters by name in both languages, the keys choose,
  Esc closes; the model commands are tagged and the menu says why the model
  may not answer;
- "/timer 10" and a reminder with non-ASCII words answer at once, marked
  instant, and the model is never called;
- an unknown command and wrong words are answered with the way to use them;
- "/nuova" ("/new") empties the conversation without sending anything;
- no grey browser dialog, no page error, nothing wider than the window.
"""

from __future__ import annotations

from typing import Dict, List

import desktop_harness as harness
import pytest
from desktop_browser import launch_page, screenshot

TEXT: Dict[str, Dict[str, str]] = {
    "it": {
        "command": "Comando",
        "send": "INVIA",
        "timer": "Timer di 10 minuti avviato.",
        "remind": "/ricordami alle 18 di chiamare Renée",
        "reminded": "Te lo ricordo alle 18:00.",
        "unknown": "Non conosco il comando /xyz. Scrivi /aiuto per vedere quelli che ci sono.",
        "usage": "Si usa così: /volume su, /volume giù, /volume muto o /volume 40.",
        "instant": "istantaneo",
        "uses": "usa il modello",
        "model": "Il modello potrebbe non rispondere ora:",
        "none": "Nessun comando inizia così",
        "new": "/nuova",
        "other": "/sea",
        "other_name": "/search",
    },
    "en": {
        "command": "Command",
        "send": "SEND",
        "timer": "Timer of 10 minutes started.",
        "remind": "/remind at 18 to call Renée",
        "reminded": "I'll remind you at 18:00.",
        "unknown": "I don't know the command /xyz. Type /help to see the ones there are.",
        "usage": "Use it like this: /volume up, /volume down, /volume mute or /volume 40.",
        "instant": "instant",
        "uses": "uses the model",
        "model": "The model may not answer now:",
        "none": "No command starts like this",
        "new": "/new",
        "other": "/cer",
        "other_name": "/cerca",
    },
}


@harness.requires_engine()
@harness.requires_browser()
@pytest.mark.parametrize(("language", "size"), [("it", (360, 800)), ("en", (1280, 900))], ids=["italian-narrow", "english"])
def test_slash_commands_run_with_no_model(tmp_path, language, size):
    from playwright.sync_api import expect, sync_playwright

    say = TEXT[language]
    home = tmp_path / "home di Renée Æ"
    home.mkdir(parents=True)

    with harness.FakeModelServer() as model:
        engine = harness.Engine(tmp_path, model, harness.EXPORT, env={"HOME": str(home), "USERPROFILE": str(home)})
        with harness.running_engine(engine), sync_playwright() as playwright:
            errors: List[str] = []
            dialogs: List[str] = []
            browser, context, page = launch_page(playwright, language, size, errors, dialogs=dialogs, init_script=harness.AGENT_ON)

            try:
                page.goto(engine.launch_url)
                page.wait_for_url(f"{engine.origin}/control-plane**")
                # No model: no role, no key. Only the language is set.
                assert context.request.put(
                    f"{engine.origin}/api/settings", data={"values": {"AEHUB_UI_LANGUAGE": language}}
                ).ok
                state = context.request.get(f"{engine.origin}/api/instant/commands").json()
                assert state["model_problem"], "with no model configured the menu must say why"

                page.goto(f"{engine.origin}/")
                command = page.get_by_role("textbox", name=say["command"])
                expect(command).to_be_editable(timeout=30_000)

                # The menu: every command, the model ones tagged, the model's state.
                command.fill("/")
                menu = page.get_by_test_id("slash-menu")
                expect(menu).to_be_visible(timeout=30_000)
                expect(menu.get_by_role("option")).to_have_count(len(state["commands"]))
                expect(menu.get_by_text(say["uses"])).to_have_count(2)
                expect(menu.get_by_role("note")).to_contain_text(say["model"])
                overflow = page.evaluate("() => document.documentElement.scrollWidth - innerWidth")
                assert overflow <= 0, f"{overflow} px wider than the window"
                screenshot(page, f"slash-{language}-{size[0]}.png", animations="disabled")

                # The other language's name finds its command; Esc closes.
                command.fill(say["other"])
                expect(menu.get_by_role("option", name=say["other_name"])).to_be_visible()
                command.press("Escape")
                expect(menu).to_be_hidden()
                command.fill("/xy")
                expect(page.get_by_text(say["none"])).to_be_visible()

                # "/tim" + Tab fills the name; the number follows; the answer is instant.
                command.fill("/tim")
                command.press("Tab")
                expect(command).to_have_value("/timer ")
                command.press_sequentially("10")
                command.press("Enter")
                expect(page.get_by_text(say["timer"], exact=True)).to_be_visible(timeout=30_000)
                expect(page.get_by_text(say["instant"]).first).to_be_visible()

                command.fill(say["remind"])
                command.press("Enter")
                expect(page.get_by_text(say["reminded"], exact=True)).to_be_visible(timeout=30_000)

                command.fill("/xyz")
                command.press("Escape")
                command.press("Enter")
                expect(page.get_by_text(say["unknown"], exact=True)).to_be_visible(timeout=30_000)
                command.fill("/volume forte")
                command.press("Enter")
                expect(page.get_by_text(say["usage"], exact=True)).to_be_visible(timeout=30_000)

                # "/nuova" empties the conversation, sending nothing.
                command.fill(say["new"])
                command.press("Enter")
                expect(page.get_by_text(say["timer"], exact=True)).to_be_hidden(timeout=30_000)
                expect(command).to_have_value("")

                assert model.requests == [], "a slash command must not call a model"
            finally:
                context.close()
                browser.close()

            assert errors == [] and dialogs == []

    harness.wait_for(lambda: not harness.pg_ctl_status(engine.data_dir) or None, 30, "Postgres to stop")
