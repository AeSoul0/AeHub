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

import json
import re
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Dict, Iterator, List

import desktop_harness as harness
import pytest
from desktop_browser import launch_page, screenshot


def _skill(name: str, description: str) -> str:
    return f"---\nname: {name}\ndescription: {description}\n---\n# {name}\nFollow the steps.\n"


MARKET = {
    "name": "anthropic-agent-skills",
    "metadata": {"description": "Skills for the desktop test"},
    "plugins": [
        {"name": "document-skills", "description": "Spreadsheets and PDF forms", "source": "./", "skills": ["./skills/pdf", "./skills/xlsx"]},
        {"name": "slow-skills", "description": "A download that takes its time", "source": "./", "skills": ["./skills/slow"]},
        {"name": "gitlab-thing", "description": "Lives on GitLab", "source": {"source": "url", "url": "https://gitlab.com/x/y.git"}},
    ],
}
FILES = {
    ".claude-plugin/marketplace.json": json.dumps(MARKET),
    "skills/pdf/SKILL.md": _skill("pdf-forms", "Fill PDF forms."),
    "skills/pdf/scripts/fill.py": "print('never run')",
    "skills/xlsx/SKILL.md": _skill("spreadsheets", "Build spreadsheets."),
    "skills/slow/SKILL.md": _skill("slow-one", "Arrives slowly."),
    "hooks/hooks.json": "{}",
}


class FakeGitHub:
    """raw.githubusercontent.com under /raw and api.github.com under /api, for anthropics/skills."""

    def __init__(self) -> None:
        self.slow = threading.Event()
        # The details read the slow file at once; the install waits on it.
        self.slow_reads = 0
        owner = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args: Any) -> None:
                pass

            def do_GET(self) -> None:  # noqa: N802 - http.server API
                path = self.path.split("?")[0]
                if path.startswith("/api/repos/anthropics/skills/git/trees/"):
                    body = json.dumps({"tree": [{"path": item, "type": "blob"} for item in FILES], "truncated": False})
                    return self._send(200, body)
                prefix = "/raw/anthropics/skills/HEAD/"
                if path.startswith(prefix) and path[len(prefix):] in FILES:
                    if path.endswith("slow/SKILL.md"):
                        owner.slow_reads += 1
                        if owner.slow_reads > 1:
                            owner.slow.wait(15)
                    return self._send(200, FILES[path[len(prefix):]])
                return self._send(404, "not found")

            def _send(self, status: int, text: str) -> None:
                data = text.encode()
                self.send_response(status)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    @property
    def origin(self) -> str:
        return f"http://127.0.0.1:{self.server.server_address[1]}"

    def __enter__(self) -> "FakeGitHub":
        self.thread.start()
        return self

    def __exit__(self, *exc: object) -> None:
        self.slow.set()
        self.server.shutdown()
        self.server.server_close()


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
@pytest.mark.parametrize(("language", "size"), [("it", (360, 800)), ("en", (1280, 900))], ids=["italian-narrow", "english"])
def test_browse_install_cancel_and_uninstall_a_plugin(tmp_path, github, language, size):
    from playwright.sync_api import expect, sync_playwright

    say = TEXT[language]
    with harness.FakeModelServer() as model:
        engine = harness.Engine(
            tmp_path,
            model,
            harness.EXPORT,
            env={"AEHUB_SKILL_HUB_RAW": f"{github.origin}/raw", "AEHUB_SKILL_HUB_API": f"{github.origin}/api"},
        )
        with harness.running_engine(engine), sync_playwright() as playwright:
            errors: List[str] = []
            dialogs: List[str] = []
            browser, context, page = launch_page(playwright, language, size, errors, dialogs=dialogs)

            def put(path: str, body: Dict[str, Any]) -> Any:
                return context.request.put(f"{engine.origin}{path}", data=body).json()

            try:
                page.goto(engine.launch_url)
                page.wait_for_url(f"{engine.origin}/control-plane**")
                harness.configure_models(put, lambda path: context.request.post(f"{engine.origin}{path}").json())
                assert context.request.put(
                    f"{engine.origin}/api/settings", data={"values": {"AEHUB_UI_LANGUAGE": language}}
                ).ok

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
                github.slow.set()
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
            finally:
                context.close()
                browser.close()

            assert errors == [] and dialogs == []

    harness.wait_for(lambda: not harness.pg_ctl_status(engine.data_dir) or None, 30, "Postgres to stop")
