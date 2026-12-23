"""
@file tests/desktop/test_desktop_dropdowns.py
@description Every drop-down menu of the desktop app in the app's own style.

The window of the desktop app is a WebView (WebView2 on Windows, WebKitGTK on
Linux): a plain <select> opens the system's list there, a grey or white box
in the system font, outside the app's style. Every menu of the app is drawn
by ui/Select instead: a real <select> whose list is the app's own popover.

- the code: no plain <select> left in the frontend or in the desktop shell's
  own pages (the frontend test says the same);
- the static export in Chromium (the engine of WebView2), the backend played
  by the test, on the MCP risk menu of the Tools page:
  - a click opens the app's list (deep glass, the body font, never the
    system's), in the top layer, inside the window, and the system's list
    is refused; a click on a choice changes the value as before, so the
    app's own confirmation dialog still asks;
  - the keyboard alone: Down opens, the arrows and End move, Enter chooses,
    Esc closes without choosing, and the focus stays on the field;
  - a click outside and a second click close it; when the page scrolls
    the list follows its field, and closes once the field is out of sight;
  - a field near the bottom of the window opens its list above it;
  - a finger (touch screen) opens the same list;
  in Italian, in English, and in a 360 px window.

Needs the static export (frontend/out) and Playwright's Chromium for the
browser part (AEHUB_BROWSER_SMOKE=1 makes them required).
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, List

import pytest
from test_desktop_native_popups import ORIGIN, ToolsPage

ROOT = Path(__file__).resolve().parents[2]
PLAIN_SELECT = re.compile(r"<select[\s>]")
OWN = ROOT / "frontend" / "src" / "components" / "ui" / "Select.tsx"


def test_no_plain_select_in_the_code():
    folders = [(ROOT / "frontend" / "src", (".tsx",)), (ROOT / "desktop" / "ui", (".js", ".html"))]
    offenders: List[str] = []
    seen = 0
    for folder, suffixes in folders:
        for file in folder.rglob("*"):
            if not file.is_file() or file.suffix not in suffixes or file == OWN:
                continue
            seen += 1
            for number, line in enumerate(file.read_text(encoding="utf-8").splitlines(), start=1):
                if PLAIN_SELECT.search(line):
                    offenders.append(f"{file.relative_to(ROOT)}:{number}: {line.strip()}")
    assert seen > 50
    assert offenders == []
    # The one <select> left is the app's own menu.
    assert PLAIN_SELECT.search(OWN.read_text(encoding="utf-8"))


TEXT = {
    "it": {
        "risk": "Rischio di mcp_notion_search",
        "title": "Abbassare il rischio di mcp_notion_search?",
        "cancel": "Annulla",
        "choices": ["alto: chiede sempre", "medio", "basso"],
        "low": "basso",
    },
    "en": {
        "risk": "Risk of mcp_notion_search",
        "title": "Lower the risk of mcp_notion_search?",
        "cancel": "Cancel",
        "choices": ["high: always asks", "medium", "low"],
        "low": "low",
    },
}

SIZES = pytest.mark.parametrize(
    ("language", "size"),
    [("it", (1280, 860)), ("en", (1280, 860)), ("it", (360, 740))],
    ids=["italian", "english", "narrow-window"],
)

# Was the last mousedown on a <select> refused (so the system's list never opened)?
WATCH_MOUSEDOWN = """
window.__selectDowns = [];
document.addEventListener('mousedown', (event) => {
    if (event.target instanceof HTMLSelectElement) {
        setTimeout(() => window.__selectDowns.push(event.defaultPrevented), 0);
    }
});
"""


def _open_tools(app: ToolsPage, t: dict) -> Any:
    from playwright.sync_api import expect

    app.context.add_init_script(WATCH_MOUSEDOWN)
    app.page.goto(f"{ORIGIN}/control-plane/tools/")
    risk = app.page.get_by_role("combobox", name=t["risk"])
    expect(risk).to_be_visible(timeout=30_000)
    # The page reads the tools again once more while it opens; the menu is
    # disabled meanwhile, so the test waits for it to settle.
    app.page.wait_for_load_state("networkidle")
    expect(risk).to_be_enabled()
    return risk


def _looks_like_the_app(page: Any, listbox: Any, size: tuple[int, int]) -> None:
    style = listbox.evaluate(
        """(node) => {
            const css = getComputedStyle(node);
            return {
                background: css.backgroundColor,
                transform: css.textTransform,
                font: css.fontFamily,
                top: node.matches(':popover-open'),
            };
        }"""
    )
    assert style["background"] == "rgb(7, 16, 42)", style  # --popover, the app's deep glass
    assert style["transform"] == "none", style
    assert "IBM Plex Sans" in style["font"], style
    assert style["top"] is True, style
    box = listbox.bounding_box()
    assert box is not None and box["x"] >= 0 and box["x"] + box["width"] <= size[0], box
    assert box["y"] >= 0 and box["y"] + box["height"] <= size[1], box


@SIZES
def test_a_click_opens_the_apps_own_list(browser, language, size):
    from playwright.sync_api import expect

    t = TEXT[language]
    app = ToolsPage(browser, language, size)
    page = app.page
    try:
        risk = _open_tools(app, t)
        risk.scroll_into_view_if_needed()
        risk.click()
        listbox = page.get_by_role("listbox", name=t["risk"])
        expect(listbox).to_be_visible()
        expect(risk).to_have_attribute("aria-expanded", "true")
        expect(risk).to_be_focused()
        assert page.evaluate("window.__selectDowns") == [True]
        _looks_like_the_app(page, listbox, size)
        options = listbox.get_by_role("option")
        expect(options).to_have_text(t["choices"])
        expect(options.first).to_have_attribute("data-current", "true")

        # A second click on the field closes it; a click outside does too.
        risk.click()
        expect(listbox).to_have_count(0)
        risk.click()
        expect(listbox).to_be_visible()
        page.mouse.click(2, 2)
        expect(listbox).to_have_count(0)

        # A choice changes the value as before: the app's own dialog asks.
        risk.click()
        listbox.get_by_role("option", name=t["low"], exact=True).click()
        expect(listbox).to_have_count(0)
        dialog = page.get_by_role("dialog", name=t["title"])
        expect(dialog).to_be_visible()
        dialog.get_by_role("button", name=t["cancel"]).click()
        expect(dialog).to_have_count(0)
        expect(risk).to_have_value("high")
        assert app.saved == []
        assert app.native == [] and app.errors == []
    finally:
        app.close()


@SIZES
def test_the_keyboard_alone_opens_moves_and_chooses(browser, language, size):
    from playwright.sync_api import expect

    t = TEXT[language]
    app = ToolsPage(browser, language, size)
    page = app.page
    try:
        risk = _open_tools(app, t)
        risk.focus()
        listbox = page.get_by_role("listbox", name=t["risk"])

        # Esc closes the list without choosing; the focus stays.
        page.keyboard.press("ArrowDown")
        expect(listbox).to_be_visible()
        page.keyboard.press("ArrowDown")
        expect(listbox.get_by_role("option", selected=True)).to_have_text(t["choices"][1])
        page.keyboard.press("Escape")
        expect(listbox).to_have_count(0)
        expect(risk).to_be_focused()
        expect(risk).to_have_value("high")
        expect(page.get_by_role("dialog")).to_have_count(0)

        # Space opens, End and Enter choose the last: the app's dialog asks.
        page.keyboard.press(" ")
        expect(listbox).to_be_visible()
        page.keyboard.press("End")
        expect(listbox.get_by_role("option", selected=True)).to_have_text(t["low"])
        page.keyboard.press("Enter")
        dialog = page.get_by_role("dialog", name=t["title"])
        expect(dialog).to_be_visible()
        page.keyboard.press("Escape")
        expect(dialog).to_have_count(0)
        expect(risk).to_be_focused()
        assert app.saved == []
        assert app.native == [] and app.errors == []
    finally:
        app.close()


def test_the_list_follows_its_field_and_closes_once_it_is_out_of_sight(browser):
    from playwright.sync_api import expect

    t = TEXT["en"]
    app = ToolsPage(browser, "en", (1280, 500))
    page = app.page
    try:
        risk = _open_tools(app, t)
        # Room to scroll both ways, wherever the page scrolls.
        page.evaluate("document.body.style.paddingBlock = '1200px'")
        risk.scroll_into_view_if_needed()
        risk.click()
        listbox = page.get_by_role("listbox", name=t["risk"])
        expect(listbox).to_be_visible()

        def beside() -> bool:
            """The list touches its field: just below it, or just above it."""
            listbox.evaluate("(node) => Promise.all(node.getAnimations().map((motion) => motion.finished))")
            field, box = risk.bounding_box(), listbox.bounding_box()
            assert field is not None and box is not None
            below = abs(box["y"] - (field["y"] + field["height"] + 4)) < 2
            above = abs(box["y"] + box["height"] + 4 - field["y"]) < 2
            return below or above

        assert beside()
        risk.evaluate(
            "(node) => { let box = node.parentElement; while (box && box.scrollHeight <= box.clientHeight) box = box.parentElement; (box || document.scrollingElement).scrollBy(0, 30); }"
        )
        page.wait_for_timeout(100)
        expect(listbox).to_be_visible()
        assert beside()
        risk.evaluate(
            "(node) => { let box = node.parentElement; while (box && box.scrollHeight <= box.clientHeight) box = box.parentElement; (box || document.scrollingElement).scrollBy(0, 2000); }"
        )
        expect(listbox).to_have_count(0)
        assert app.errors == []
    finally:
        app.close()


def test_a_field_near_the_bottom_opens_its_list_above(browser):
    from playwright.sync_api import expect

    t = TEXT["en"]
    app = ToolsPage(browser, "en", (1280, 600))
    page = app.page
    try:
        risk = _open_tools(app, t)
        # The field moved to the last rows of the window.
        risk.evaluate(
            """(node) => {
                node.style.position = 'fixed';
                node.style.bottom = '12px';
                node.style.left = '40px';
            }"""
        )
        risk.click()
        listbox = page.get_by_role("listbox", name=t["risk"])
        expect(listbox).to_be_visible()
        field, box = risk.bounding_box(), listbox.bounding_box()
        assert field is not None and box is not None
        assert box["y"] + box["height"] <= field["y"], (field, box)
        assert box["y"] >= 0, box
        _looks_like_the_app(page, listbox, (1280, 600))
    finally:
        app.close()


def test_a_finger_opens_the_same_list(browser):
    from playwright.sync_api import expect

    t = TEXT["it"]
    app = ToolsPage(browser, "it", (360, 740))
    app.context.close()
    app.context = browser.new_context(
        locale="it-IT", viewport={"width": 360, "height": 740}, has_touch=True, is_mobile=True
    )
    app.context.add_init_script("try { localStorage.setItem('aehub.language', 'it'); } catch (e) {}")
    app.context.route(f"{ORIGIN}/**", app._serve)
    app.page = app.context.new_page()
    page = app.page
    try:
        risk = _open_tools(app, t)
        risk.scroll_into_view_if_needed()
        risk.tap()
        listbox = page.get_by_role("listbox", name=t["risk"])
        expect(listbox).to_be_visible()
        _looks_like_the_app(page, listbox, (360, 740))
        listbox.get_by_role("option", name=t["low"], exact=True).tap()
        expect(page.get_by_role("dialog", name=t["title"])).to_be_visible()
    finally:
        app.close()
