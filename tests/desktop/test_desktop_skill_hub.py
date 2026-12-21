"""
@file tests/desktop/test_desktop_skill_hub.py
@description The skill and plugin browser in the desktop app (roadmap
point 10, ADR-110), on the system it runs on: the real engine with its own
Postgres, a GitHub served on this computer (raw files and the API's tree,
through AEHUB_SKILL_HUB_RAW and AEHUB_SKILL_HUB_API), and a real Chromium
on the static export, Italian on a narrow window and English on a wide one.

- the default source's plugins, one not on GitHub that cannot be opened;
- a plugin's skills and what is left out, before installing;
- the install window: progress, the result; the skills arrive off in the
  list and the plugin says it is installed;
- a slow download cancelled: nothing installed;
- uninstall from the app's own dialog: the skills leave the list;
- no grey browser dialog, no page error.
"""

from __future__ import annotations

import re
import time
from typing import Any, Dict, Iterator

import desktop_harness as harness
import pytest
from catalog_servers import FakeGitHub
from desktop_browser import browser_page, screenshot


@pytest.fixture
def github() -> Iterator[FakeGitHub]:
    with FakeGitHub() as served:
        yield served


TEXT: Dict[str, Dict[str, Any]] = {
    "it": {
        "nav": "SKILL",
        "plugins": "3 plugin",
        "details": "Dettagli di {}",
        "left": "Restano fuori: ÆHub non esegue mai il codice di un plugin",
        "install": "Installa",
        "dialog": "Installa {}",
        "done": "Installato.",
        "cancel": "Annulla",
        "cancelled": "Annullato: non è stato installato niente.",
        "close": "Chiudi",
        "uninstall": "Disinstalla",
        "ask": "Disinstallare document-skills?",
        "removed": "Rimosse: pdf-forms, spreadsheets.",
        "off": "spenta",
        "installed": "2 installate",
    },
    "en": {
        "nav": "SKILLS",
        "plugins": "3 plugins",
        "details": "Details of {}",
        "left": "Left out: ÆHub never runs a plugin's code",
        "install": "Install",
        "dialog": "Install {}",
        "done": "Installed.",
        "cancel": "Cancel",
        "cancelled": "Cancelled: nothing was installed.",
        "close": "Close",
        "uninstall": "Uninstall",
        "ask": "Uninstall document-skills?",
        "removed": "Removed: pdf-forms, spreadsheets.",
        "off": "off",
        "installed": "2 installed",
    },
}


@harness.requires_engine()
@harness.requires_browser()
@harness.window_sizes(tall=True)
def test_browse_install_cancel_and_uninstall_a_plugin(tmp_path, github, language, size):
    from playwright.sync_api import expect

    say = TEXT[language]
    with harness.FakeModelServer() as model:
        engine = harness.Engine(tmp_path, model, harness.EXPORT, env=github.env)
        with harness.running_engine(engine):
            with browser_page(language, size, check_dialogs=True) as (context, page):
                harness.onboard_page(page, engine)
                harness.set_language(context, engine, language)

                page.goto(f"{engine.origin}/control-plane/skills/")
                expect(page.get_by_text(say["plugins"], exact=True)).to_be_visible(timeout=30_000)
                expect(page.get_by_role("button", name=say["details"].format("gitlab-thing"))).to_be_disabled()

                page.get_by_role("button", name=say["details"].format("document-skills")).click()
                card = page.get_by_role("region", name=say["details"].format("document-skills"))
                expect(card.get_by_text("Fill PDF forms.")).to_be_visible(timeout=30_000)
                expect(card.get_by_role("list", name=say["left"])).to_be_visible()
                screenshot(page, f"skill-hub-{language}-{size[0]}.png")

                card.get_by_role("button", name=say["install"], exact=True).click()
                dialog = page.get_by_role("dialog", name=say["dialog"].format("document-skills"))
                expect(dialog.get_by_text(say["done"], exact=True)).to_be_visible(timeout=30_000)
                expect(dialog.get_by_text(re.compile(r"2 (di|of) 2"))).to_be_visible()
                screenshot(page, f"skill-hub-installed-{language}-{size[0]}.png")
                dialog.get_by_role("button", name=say["close"]).click()

                listed = context.request.get(f"{engine.origin}/api/skills").json()["skills"]
                assert sorted(skill["name"] for skill in listed) == ["pdf-forms", "spreadsheets"]
                assert not any(skill["enabled"] for skill in listed)
                expect(page.get_by_text(say["installed"]).first).to_be_visible(timeout=30_000)

                # A slow download, cancelled: nothing arrives.
                page.get_by_role("button", name=say["details"].format("slow-skills")).click()
                slow = page.get_by_role("region", name=say["details"].format("slow-skills"))
                slow.get_by_role("button", name=say["install"], exact=True).click()
                waiting = page.get_by_role("dialog", name=say["dialog"].format("slow-skills"))
                waiting.get_by_role("button", name=say["cancel"]).click()
                expect(waiting.get_by_text(say["cancelled"])).to_be_visible(timeout=30_000)
                github.release.set()
                waiting.get_by_role("button", name=say["close"]).click()
                time.sleep(0.5)
                names = [skill["name"] for skill in context.request.get(f"{engine.origin}/api/skills").json()["skills"]]
                assert "slow-one" not in names

                # Uninstall, asked in the app's own dialog.
                page.get_by_role("button", name=say["details"].format("document-skills")).click()
                card.get_by_role("button", name=say["uninstall"]).click()
                ask = page.get_by_role("dialog", name=say["ask"])
                ask.get_by_role("button", name=say["uninstall"]).click()
                expect(page.get_by_text(say["removed"])).to_be_visible(timeout=30_000)
                assert context.request.get(f"{engine.origin}/api/skills").json()["skills"] == []

    harness.wait_for(lambda: not harness.pg_ctl_status(engine.data_dir) or None, 30, "Postgres to stop")
