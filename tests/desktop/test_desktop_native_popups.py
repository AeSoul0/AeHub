"""
@file tests/desktop/test_desktop_native_popups.py
@description No grey pop-up of the browser in the desktop app (point 2 of the post-1.1.0 roadmap).

The window of the desktop app is a WebView (WebView2 on Windows, WebKitGTK on
Linux): an alert, confirm or prompt there is a bare system box, in English,
outside the app's style, that blocks the whole window. The app asks with its
own dialog instead (Esc closes it, the focus stays inside and goes back).

- the code: no alert, confirm, prompt or leave-page warning in the frontend
  or in the desktop shell's own pages (the frontend test says the same);
- the static export in Chromium (the engine of WebView2), the backend played
  by the test: lowering an MCP tool's risk asks in the app's dialog, never
  in a native one; Esc and Cancel change nothing, the action saves; Tab
  stays inside; in Italian, in English, and in a 360 px window.

Needs the static export (frontend/out) and Playwright's Chromium for the
browser part (AEHUB_BROWSER_SMOKE=1 makes them required).
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Dict, List

import pytest
from desktop_browser import localized_context
from desktop_export import interface_reply, serve_export

ROOT = Path(__file__).resolve().parents[2]
ORIGIN = "http://127.0.0.1:47135"

NATIVE = re.compile(r"\b(?:window\.)?(?:alert|confirm|prompt)\s*\(|\bbeforeunload\b|\bshowModalDialog\b")
COMMENT = re.compile(r"^\s*(//|\*|/\*|#)")


def test_no_native_popup_in_the_code():
    folders = [(ROOT / "frontend" / "src", (".ts", ".tsx", ".js")), (ROOT / "desktop" / "ui", (".js", ".html"))]
    offenders: List[str] = []
    seen = 0
    for folder, suffixes in folders:
        for file in folder.rglob("*"):
            if not file.is_file() or file.suffix not in suffixes or "node_modules" in file.parts:
                continue
            seen += 1
            for number, line in enumerate(file.read_text(encoding="utf-8").splitlines(), start=1):
                if NATIVE.search(line) and not COMMENT.match(line):
                    offenders.append(f"{file.relative_to(ROOT)}:{number}: {line.strip()}")
    assert seen > 50
    assert offenders == []


# THE APP IN CHROMIUM


def _tool(name: str, risk: str) -> Dict[str, Any]:
    return {
        "name": name,
        "description": name,
        "risk": risk,
        "requires_approval": risk == "high",
        "network": True,
        "filesystem": False,
        "modifies_files": False,
        "untrusted_output": True,
        "enabled": True,
    }


def _tools_view(risk: Dict[str, str]) -> Dict[str, Any]:
    level = risk.get("mcp_notion_search", "high")
    return {
        "skills": [
            {
                "name": "mcp",
                "description": "MCP.",
                "version": "1.0.0",
                "source": "mcp",
                "tools": [_tool("mcp_notion_search", level)],
            }
        ],
        "disabled": [],
        "selection": {"enabled": True, "top_k": 6, "tools": 1, "active": False},
        "boundaries": {"directories": [], "api_hosts": ["localhost"], "mcp_servers": ["https://mcp.notion.com/mcp"]},
        "mcp": {
            "servers": [
                {
                    "url": "https://mcp.notion.com/mcp",
                    "name": "notion",
                    "state": "connected",
                    "tools": ["mcp_notion_search"],
                    "error": None,
                    "checked_at": "2026-12-14T12:00:00+00:00",
                    "token": True,
                    "signed_in": False,
                }
            ],
            "risk": risk,
        },
        "sandbox": {
            "docker": False,
            "state": "not_installed",
            "image": "python:3.11-slim",
            "memory_limit": "512m",
            "network": False,
            "python_without_docker": {"available": False, "downloaded": False, "python": "3.14.9", "memory_mb": 512},
        },
        "sources": {},
    }


class ToolsPage:
    """The Tools page in a window; the backend, played by the test, keeps the risk setting."""

    def __init__(self, browser: Any, language: str, size: tuple[int, int]) -> None:
        self.language = language
        self.risk: Dict[str, str] = {}
        self.saved: List[Dict[str, Any]] = []
        self.native: List[str] = []
        self.errors: List[str] = []
        self.context = localized_context(browser, language, size)
        self.context.route(f"{ORIGIN}/**", self._serve)
        self.page = self.context.new_page()
        self.page.on("pageerror", lambda error: self.errors.append(str(error)))

        def native(dialog: Any) -> None:
            self.native.append(f"{dialog.type}: {dialog.message}")
            dialog.dismiss()

        self.page.on("dialog", native)

    def _json(self, route: Any, body: Any) -> None:
        route.fulfill(status=200, content_type="application/json", body=json.dumps(body))

    def _serve(self, route: Any) -> None:
        request = route.request
        path = request.url[len(ORIGIN) :].split("?", 1)[0]
        if path == "/api/auth/verify":
            return self._json(route, {"status": "ok", "role": "admin", "workspace_id": "w"})
        if path == "/api/tools":
            return self._json(route, _tools_view(self.risk))
        if path == "/api/settings" and request.method == "PUT":
            body = json.loads(request.post_data or "{}")
            self.saved.append(body)
            value = body.get("values", {}).get("AEHUB_MCP_TOOL_RISK") or ""
            self.risk = dict(item.split("=", 1) for item in value.split(",") if "=" in item)
            return self._json(route, {})
        if path == "/api/interface":
            return self._json(route, interface_reply(self.language))
        if path == "/api/settings":
            return self._json(route, {"onboarding": {"completed": True}})
        if path == "/api/tools/mcp/services":
            return self._json(
                route,
                {
                    "storage": "keyring",
                    "google_client": "none",
                    "redirect_uri": f"{ORIGIN}/api/tools/mcp/oauth/callback",
                    "google_setup": "",
                    "services": [],
                },
            )
        if path == "/api/google":
            return self._json(
                route,
                {
                    "client_configured": False,
                    "connected": False,
                    "account": None,
                    "token_source": None,
                    "problem": None,
                    "redirect_uri": f"{ORIGIN}/api/google/callback",
                    "scopes": [],
                    "token_to_save": None,
                },
            )
        if path == "/api/tools/trash":
            return self._json(route, {"days": 30, "items": []})
        if path.startswith("/api/"):
            return self._json(route, [])
        return serve_export(route, path)

    def close(self) -> None:
        self.context.close()


TEXT = {
    "it": {
        "risk": "Rischio di mcp_notion_search",
        "title": "Abbassare il rischio di mcp_notion_search?",
        "cancel": "Annulla",
        "lower": "Abbassa il rischio",
        "done": "mcp_notion_search ora è a rischio basso",
    },
    "en": {
        "risk": "Risk of mcp_notion_search",
        "title": "Lower the risk of mcp_notion_search?",
        "cancel": "Cancel",
        "lower": "Lower the risk",
        "done": "mcp_notion_search is now low risk",
    },
}


@pytest.mark.parametrize(
    ("language", "size"),
    [("it", (1280, 860)), ("en", (1280, 860)), ("it", (360, 740))],
    ids=["italian", "english", "narrow-window"],
)
def test_lowering_a_risk_asks_in_the_apps_own_dialog(browser, language, size):
    from playwright.sync_api import expect

    t = TEXT[language]
    app = ToolsPage(browser, language, size)
    page = app.page
    try:
        page.goto(f"{ORIGIN}/control-plane/tools/")
        risk = page.get_by_label(t["risk"])
        expect(risk).to_be_visible(timeout=30_000)

        # Esc: nothing changes, the focus goes back to the select.
        risk.focus()
        risk.select_option("low")
        dialog = page.get_by_role("dialog", name=t["title"])
        expect(dialog).to_be_visible()
        cancel = dialog.get_by_role("button", name=t["cancel"])
        expect(cancel).to_be_focused()
        box = dialog.bounding_box()
        assert box is not None and box["x"] >= 0 and box["x"] + box["width"] <= size[0], box
        # Tab goes round the dialog's two buttons.
        page.keyboard.press("Tab")
        expect(dialog.get_by_role("button", name=t["lower"])).to_be_focused()
        page.keyboard.press("Tab")
        expect(cancel).to_be_focused()
        page.keyboard.press("Escape")
        expect(dialog).to_have_count(0)
        expect(risk).to_be_focused()
        assert app.saved == []

        # Cancel: nothing changes either.
        risk.select_option("low")
        page.get_by_role("dialog", name=t["title"]).get_by_role("button", name=t["cancel"]).click()
        expect(page.get_by_role("dialog")).to_have_count(0)
        assert app.saved == []

        # The action saves, with the downgrade confirmed.
        risk.select_option("low")
        page.get_by_role("dialog", name=t["title"]).get_by_role("button", name=t["lower"]).click()
        expect(page.get_by_text(t["done"])).to_be_visible(timeout=10_000)
        assert app.saved[-1]["values"] == {"AEHUB_MCP_TOOL_RISK": "mcp_notion_search=low"}
        assert app.saved[-1].get("confirm_mcp_downgrade") is True

        assert app.native == [], "A native browser dialog opened"
        assert app.errors == []
    finally:
        app.close()
