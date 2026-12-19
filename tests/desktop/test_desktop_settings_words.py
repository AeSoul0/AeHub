"""
@file tests/desktop/test_desktop_settings_words.py
@description SETTINGS in everyday words (roadmap point 14), in the desktop
app on the system it runs on: the real engine with its own Postgres and a
real Chromium on the static export, Italian on a narrow window and English
on a wide one.

- the sections have everyday names, in order, each with a line on what it
  is for; the technical settings are under Advanced, closed;
- an on/off choice shows words, the value stored stays "on" / "off";
- a share typed with a decimal comma ("0,9", as on an Italian keyboard) is
  saved as 0.9, not refused;
- a setting under Advanced saves and is stored;
- nothing wider than the window, no grey browser dialog, no page error.
"""

from __future__ import annotations

from typing import Any, Dict, List

import desktop_harness as harness
import pytest
from desktop_browser import launch_page, screenshot

TEXT: Dict[str, Dict[str, Any]] = {
    "it": {
        "sections": [
            "Lingua",
            "Cosa sistemare",
            "Chiavi dei servizi AI",
            "Quale modello fa cosa",
            "Come risponde Aurora",
            "Spesa",
            "Prezzi dei modelli",
            "Allegati dei messaggi",
            "App",
            "Cartella di lavoro",
        ],
        "advanced": "AVANZATE",
        "terse": "Risposte brevi e dirette",
        "on": "attivo",
        "ratio": "Avvisami quando ho speso questa parte del budget",
        "spending": "Spesa",
        "failing": "Modelli che sbagliano",
        "breaker": "Errori di fila prima di provare il modello successivo",
        "timeout": "Tempo massimo di lavoro di una run (secondi)",
        "save": "Salva",
        "saved": "Salvato: la prossima run usa queste impostazioni.",
    },
    "en": {
        "sections": [
            "Language",
            "What needs fixing",
            "AI service keys",
            "Which model does what",
            "How Aurora answers",
            "Spending",
            "Model prices",
            "Message attachments",
            "Apps",
            "Working folder",
        ],
        "advanced": "ADVANCED",
        "terse": "Short, direct answers",
        "on": "on",
        "ratio": "Warn me when this share of the budget is spent",
        "spending": "Spending",
        "failing": "Models that fail",
        "breaker": "Errors in a row before trying the next model",
        "timeout": "Longest working time of a run (seconds)",
        "save": "Save",
        "saved": "Saved: the next run uses these settings.",
    },
}


@harness.requires_engine()
@harness.requires_browser()
@pytest.mark.parametrize(("language", "size"), [("it", (360, 800)), ("en", (1280, 900))], ids=["italian-narrow", "english"])
def test_settings_in_everyday_words(tmp_path, language, size):
    from playwright.sync_api import expect, sync_playwright

    say = TEXT[language]
    with harness.FakeModelServer() as model:
        engine = harness.Engine(tmp_path, model, harness.EXPORT)
        with harness.running_engine(engine), sync_playwright() as playwright:
            errors: List[str] = []
            dialogs: List[str] = []
            browser, context, page = launch_page(playwright, language, size, errors, dialogs=dialogs)

            def stored(name: str) -> Dict[str, Any]:
                settings = context.request.get(f"{engine.origin}/api/settings").json()["settings"]
                return next(field for field in settings if field["name"] == name)

            try:
                page.goto(engine.launch_url)
                page.wait_for_url(f"{engine.origin}/control-plane**")
                assert context.request.put(
                    f"{engine.origin}/api/settings", data={"values": {"AEHUB_UI_LANGUAGE": language}}
                ).ok

                page.goto(f"{engine.origin}/control-plane/settings")
                headings = page.locator("main h2")
                expect(headings.first).to_be_visible(timeout=30_000)
                shown = [text.strip() for text in headings.all_text_contents()]
                order = [shown.index(title) for title in say["sections"]]
                assert order == sorted(order), shown

                # The technical settings wait, closed, under Advanced.
                advanced = page.locator("details#advanced")
                expect(advanced).not_to_have_attribute("open", "")
                expect(page.get_by_label(say["timeout"])).to_be_hidden()

                # A choice in words; the value stored stays "on".
                terse = page.get_by_label(say["terse"])
                assert terse.evaluate("select => select.selectedOptions[0].textContent") == say["on"]
                assert terse.input_value() == "on"

                # "0,9" with a decimal comma is saved as 0.9.
                spending = page.get_by_role("region", name=say["spending"])
                spending.get_by_label(say["ratio"]).fill("0,9")
                spending.get_by_role("button", name=say["save"]).click()
                expect(page.get_by_text(say["saved"])).to_be_visible(timeout=30_000)
                ratio = stored("AEHUB_BUDGET_WARNING_RATIO")
                assert (ratio["value"], ratio["source"]) == ("0.9", "database")

                overflow = page.evaluate("() => document.documentElement.scrollWidth - innerWidth")
                assert overflow <= 0, f"{overflow} px wider than the window"
                page.evaluate("() => window.scrollTo(0, 0)")
                screenshot(page, f"settings-{language}-{size[0]}.png", animations="disabled")

                # Open Advanced: a technical setting saves in its own group.
                advanced.locator("summary").click()
                expect(page.get_by_label(say["timeout"])).to_be_visible()
                failing = advanced.get_by_role("region", name=say["failing"])
                failing.get_by_label(say["breaker"]).fill("2")
                failing.get_by_role("button", name=say["save"]).click()
                harness.wait_for(lambda: stored("AEHUB_BREAKER_THRESHOLD")["value"] == "2" or None, 30, "the setting to be stored")
                advanced.scroll_into_view_if_needed()
                overflow = page.evaluate("() => document.documentElement.scrollWidth - innerWidth")
                assert overflow <= 0, f"{overflow} px wider than the window"
                screenshot(advanced, f"settings-advanced-{language}-{size[0]}.png", static_header=page, animations="disabled")
            finally:
                context.close()
                browser.close()

            assert errors == [] and dialogs == []

    harness.wait_for(lambda: not harness.pg_ctl_status(engine.data_dir) or None, 30, "Postgres to stop")
