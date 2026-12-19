"""
@file tests/desktop/test_desktop_engine_header.py
@description The Nucleo's header and hint (point 3 of the post-1.1.0 roadmap).

- the chip "Engine" whose dot is green (data-state="live") while the real
  engine answers and red (data-state="offline") once it is gone: the real
  engine on real PostgreSQL, closed as the window does and killed as the
  shell does after 30 seconds, the static export in Chromium;
- the hint "SPACE to speak · drag…" centred under the command bar at every
  width the desktop window can take (its minimum is 800 px; below 861 px the
  phone layout hides it), also when it wraps, in English and Italian.

Needs the static export (frontend/out) and Playwright's Chromium
(AEHUB_BROWSER_SMOKE=1 makes them required); the engine part needs
PostgreSQL with pgvector, like the experience suite.
"""

from __future__ import annotations

import json
import mimetypes
from typing import Any, List

import desktop_harness as harness
import pytest
from desktop_browser import launch_chromium

ORIGIN = "http://127.0.0.1:47137"


# THE REAL ENGINE: ONLINE, THEN OFFLINE


@harness.requires_engine()
@harness.requires_browser()
@pytest.mark.parametrize("how", ["closed", "killed"])
def test_the_header_follows_the_real_engine(tmp_path, how):
    from playwright.sync_api import expect, sync_playwright

    with harness.FakeModelServer() as model:
        engine = harness.Engine(tmp_path, model, harness.EXPORT)
        engine.start()
        try:
            with sync_playwright() as playwright:
                browser = launch_chromium(playwright)
                context = browser.new_context(viewport={"width": 1280, "height": 860})
                context.add_init_script(harness.AGENT_ON)
                page = context.new_page()
                try:
                    page.goto(engine.launch_url)
                    page.wait_for_url(f"{engine.origin}/control-plane**")
                    harness.configure_models(
                        lambda path, body: context.request.put(f"{engine.origin}{path}", data=body).json(),
                        lambda path: context.request.post(f"{engine.origin}{path}").json(),
                    )
                    page.goto(f"{engine.origin}/")
                    state = page.get_by_test_id("engine-state")
                    expect(state).to_have_text("Engine", timeout=30_000)
                    # The word is just "Engine"; the dot carries the state.
                    shown = state.evaluate("node => node.innerText")
                    assert shown.strip() == "Engine", shown
                    expect(state.locator("[data-state='live']")).to_have_count(1)

                    if how == "closed":
                        engine.close()
                    else:
                        engine.kill()
                    expect(state).to_have_text("Engine", timeout=30_000)
                    expect(state.locator("[data-state='offline']")).to_have_count(1)
                finally:
                    context.close()
                    browser.close()
        finally:
            if engine.process is not None:
                engine.close()
            if how == "killed":
                # As after a real kill: the next start cleans up, then closes.
                engine.start()
                engine.close()

    harness.wait_for(lambda: not harness.pg_ctl_status(engine.data_dir) or None, 60, "Postgres to stop")


# THE HINT, CENTRED AT EVERY WIDTH


FAKE_STREAM = """
(() => {
    class FakeEventSource {
        constructor() { setTimeout(() => this.onopen && this.onopen(), 0); }
        close() {}
        addEventListener() {}
        removeEventListener() {}
    }
    window.EventSource = FakeEventSource;
})();
"""

LIMITS = {
    "max_run_cost": 2,
    "max_run_seconds": 900,
    "max_failed_tool_calls": 10,
    "max_files_modified": 20,
    "max_subagents": 3,
    "monthly_budget": 30,
}


def _nucleo(browser: Any, language: str, width: int) -> Any:
    context = browser.new_context(
        locale="it-IT" if language == "it" else "en-US", viewport={"width": width, "height": 860}
    )
    context.add_init_script(FAKE_STREAM)
    context.add_init_script(f"try {{ localStorage.setItem('aehub.language', {json.dumps(language)}); }} catch (e) {{}}")

    def serve(route: Any) -> None:
        path = route.request.url[len(ORIGIN) :].split("?", 1)[0]
        replies = {
            "/api/auth/verify": {"status": "ok", "role": "admin", "workspace_id": "w"},
            "/api/interface": {
                "language": language,
                "languages": ["en", "it"],
                "voice_language_warning": False,
                "voice": {"enabled": False, "engine": "piper", "name": "", "language": language, "barge_in": False},
                "wake": {"word": "off", "label": "", "threshold": 0.5},
            },
            "/api/runs/live": {"halted": False, "halt_reason": None, "limits": LIMITS, "runs": []},
            "/api/runs/stats": {"budget": {"month_spent": 0, "monthly_budget": 30}},
        }
        if path.startswith("/api/"):
            body = replies.get(path, [])
            return route.fulfill(status=200, content_type="application/json", body=json.dumps(body))
        file = harness.EXPORT / path.lstrip("/")
        if path.endswith("/") or file.is_dir():
            file = file / "index.html"
        if not file.is_file():
            html = file.with_suffix(".html")
            file = html if html.is_file() else harness.EXPORT / "index.html"
        kind = mimetypes.guess_type(file.name)[0] or "application/octet-stream"
        return route.fulfill(status=200, content_type=kind, body=file.read_bytes())

    context.route(f"{ORIGIN}/**", serve)
    return context


HINT = {"en": "SPACE to speak", "it": "SPAZIO per parlare"}


@pytest.mark.parametrize("language", ["en", "it"])
def test_the_hint_stays_centred_under_the_bar_at_every_width(browser, language):
    from playwright.sync_api import expect

    off: List[str] = []
    for width in (861, 900, 1024, 1280, 1440, 1920, 2560):
        context = _nucleo(browser, language, width)
        context.add_init_script(harness.AGENT_ON)
        page = context.new_page()
        errors: List[str] = []
        page.on("pageerror", lambda error, seen=errors: seen.append(str(error)))
        try:
            page.goto(f"{ORIGIN}/")
            hint = page.get_by_text(HINT[language])
            expect(hint).to_be_visible(timeout=30_000)
            expect(page.get_by_test_id("engine-state")).to_have_text("Engine")
            box = hint.bounding_box()
            bar = page.get_by_role("textbox", name="Comando" if language == "it" else "Command")
            bar_box = page.locator("footer").first.bounding_box()
            assert box is not None and bar_box is not None
            # Centred under the command bar (the sphere's column), within a pixel...
            centre = box["x"] + box["width"] / 2
            column = bar_box["x"] + bar_box["width"] / 2
            # ...each of its lines too, when it wraps.
            lines = hint.evaluate(
                """node => {
                    const range = document.createRange();
                    range.selectNodeContents(node);
                    return [...range.getClientRects()].map(r => r.left + r.width / 2);
                }"""
            )
            if abs(centre - column) > 1 or any(abs(line - column) > 4 for line in lines):
                off.append(f"{width}px: hint {centre:.1f}, lines {lines}, column {column:.1f}")
            # The command box is usable at this width.
            bar_size = bar.bounding_box()
            assert bar_size is not None and bar_size["width"] >= 120, (width, bar_size)
            assert errors == []
        finally:
            context.close()
    assert off == []


def test_below_861_px_the_phone_layout_hides_the_hint(browser):
    context = _nucleo(browser, "en", 800)
    context.add_init_script(harness.AGENT_ON)
    page = context.new_page()
    try:
        page.goto(f"{ORIGIN}/")
        page.get_by_test_id("engine-state").wait_for(timeout=30_000)
        assert not page.get_by_text(HINT["en"]).is_visible()
    finally:
        context.close()
