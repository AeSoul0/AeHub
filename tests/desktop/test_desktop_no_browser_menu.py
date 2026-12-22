"""
@file tests/desktop/test_desktop_no_browser_menu.py
@description The desktop window is not a browser: no right-click menu, no browser keys.

Before this, a right-click anywhere (the First Start page included) opened
WebView2's menu: Indietro, Aggiorna, Salva con nome, Stampa, Altri
strumenti. The shell now runs `no_browser_menu.js` in every page and frame
and, on Windows, turns WebView2's browser keys off (main.rs).

The script runs here in a real Chromium, the engine of WebView2 on Windows:

- a right-click, the context menu key and Shift+F10 open nothing, on plain
  text, a link, an image, a text field, a text area, an editable block and
  inside a frame;
- reload, back/forward (keys and the mouse's side buttons), print, save,
  find, view source and developer tools are refused;
- editing is untouched: typing, Ctrl+A, Ctrl+C, Ctrl+X, Ctrl+V, Ctrl+Z,
  arrows, Tab; copy and paste still move the text;
- ÆHub's own handlers still get every event; running the script twice is
  harmless.

Needs Playwright's Chromium (CI's desktop job installs it); skipped
otherwise, unless AEHUB_BROWSER_SMOKE=1 asks for it.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SHELL = ROOT / "desktop" / "src-tauri" / "src"
SCRIPT = SHELL / "no_browser_menu.js"
MAIN = SHELL / "main.rs"
ORIGIN = "http://127.0.0.1:47123"

PAGE = """<!doctype html>
<html><body>
  <p id="text">ÆHub — testo semplice</p>
  <a id="link" href="#elsewhere">link</a>
  <img id="image" alt="icon" width="20" height="20"
       src="data:image/gif;base64,R0lGODlhAQABAAAAACw=">
  <input id="field" value="">
  <input id="other" value="">
  <textarea id="area"></textarea>
  <div id="editable" contenteditable="true">modificabile</div>
  <iframe id="frame" srcdoc="<p id='inner'>dentro il frame</p><input id='innerfield'>"></iframe>
  <script>
    // What happened to each event once every listener ran (bubble phase).
    window.seen = [];
    window.appHandled = 0;
    for (const type of ["contextmenu", "keydown", "mousedown", "mouseup", "auxclick"]) {
      window.addEventListener(type, (event) => {
        window.seen.push({type, key: event.key || null, button: event.button ?? null,
                          prevented: event.defaultPrevented});
      });
    }
    // ÆHub's own handler on an element: it must still run.
    document.getElementById("text").addEventListener("contextmenu", () => window.appHandled++);
  </script>
</body></html>
"""

# Browser keys: none of them may reach the browser, wherever the focus is.
BROWSER_KEYS = [
    "F5",
    "Control+F5",
    "Control+r",
    "Control+Shift+R",
    "Alt+ArrowLeft",
    "Alt+ArrowRight",
    "Alt+Home",
    "Control+p",
    "Control+s",
    "Control+u",
    "Control+o",
    "Control+f",
    "F3",
    "Control+g",
    "F7",
    "F12",
    "Control+Shift+I",
    "Control+Shift+J",
    "Control+Shift+C",
]

# Editing keys: they must keep working in text fields.
EDITING_KEYS = [
    "Control+a",
    "Control+c",
    "Control+x",
    "Control+v",
    "Control+z",
    "Control+y",
    "Control+Shift+Z",
    "ArrowLeft",
    "ArrowRight",
    "Shift+ArrowLeft",
    "Control+ArrowLeft",
    "Home",
    "End",
    "Backspace",
    "Delete",
    "Enter",
    "a",
    "Shift+A",
]

TARGETS = ["#text", "#link", "#image", "#field", "#area", "#editable"]


@pytest.fixture
def page(shell_browser):
    context = shell_browser.new_context()
    context.grant_permissions(["clipboard-read", "clipboard-write"])
    context.add_init_script(script=SCRIPT.read_text(encoding="utf-8"))
    # A real navigation, as in the window (set_content's document.open
    # would drop the listeners the script added to the first blank page).
    context.route(f"{ORIGIN}/**", lambda route: route.fulfill(status=200, content_type="text/html", body=PAGE))
    page = context.new_page()
    page.goto(f"{ORIGIN}/first-start")
    page.frame_locator("#frame").locator("#inner").wait_for()
    yield page
    context.close()


def _last(page, frame=None, type_=None):
    target = frame or page
    events = target.evaluate("window.seen")
    if type_:
        events = [event for event in events if event["type"] == type_]
    assert events, f"no {type_ or ''} event reached the page"
    return events[-1]


def _clear(page, frame=None):
    (frame or page).evaluate("window.seen = []")


# THE SHELL USES THE SCRIPT


def test_the_window_runs_the_script_in_every_frame_and_turns_webview2_keys_off():
    source = MAIN.read_text(encoding="utf-8")
    assert 'include_str!("no_browser_menu.js")' in source
    builder = source[source.index('WebviewWindowBuilder::new(app, "main"') : source.index("window.build()")]
    # Every frame, every page: the start page and the engine's, after each navigation.
    assert re.search(r"\.initialization_script_for_all_frames\(NO_BROWSER_MENU\)", builder)
    assert re.search(r"\.browser_accelerator_keys\(false\)", builder)


def test_the_script_is_plain_and_self_contained():
    script = SCRIPT.read_text(encoding="utf-8")
    # It runs before the page's own code, in a page with a strict CSP:
    # nothing loaded, nothing evaluated, nothing stopped for ÆHub's handlers.
    for forbidden in (
        "import ",
        "fetch(",
        "eval(",
        "new Function",
        "stopPropagation",
        "stopImmediatePropagation",
        "__TAURI",
    ):
        assert forbidden not in script, forbidden


# RIGHT-CLICK


@pytest.mark.parametrize("target", TARGETS)
def test_right_click_opens_no_menu(page, target):
    page.click(target, button="right")
    event = _last(page, type_="contextmenu")
    assert event["prevented"] is True, f"the browser menu would open on {target}"


def test_right_click_opens_no_menu_inside_a_frame(page):
    frame = page.frame(url=re.compile("about:srcdoc"))
    assert frame is not None
    frame.evaluate(
        "window.seen = []; window.addEventListener('contextmenu',"
        " e => window.seen.push({type: 'contextmenu', prevented: e.defaultPrevented}))"
    )
    page.frame_locator("#frame").locator("#inner").click(button="right")
    page.frame_locator("#frame").locator("#innerfield").click(button="right")
    events = frame.evaluate("window.seen")
    assert len(events) == 2 and all(event["prevented"] for event in events), events


@pytest.mark.parametrize("keys", ["ContextMenu", "Shift+F10"])
@pytest.mark.parametrize("target", ["#field", "#editable", "#text"])
def test_the_menu_key_opens_no_menu(page, keys, target):
    if target == "#text":
        page.click(target)
    else:
        page.focus(target)
    _clear(page)
    # The key raises the contextmenu event in a real WebView; here it is
    # raised as the browser does, on the focused element.
    page.keyboard.press(keys)
    page.evaluate(
        "document.activeElement.dispatchEvent(new MouseEvent('contextmenu', {bubbles: true, cancelable: true}))"
    )
    assert _last(page, type_="contextmenu")["prevented"] is True


def test_a_right_click_still_reaches_aehubs_own_handlers(page):
    page.click("#text", button="right")
    page.click("#text", button="right")
    assert page.evaluate("window.appHandled") == 2


def test_a_double_right_click_and_a_held_right_button_open_nothing(page):
    page.dblclick("#text", button="right")
    page.mouse.move(5, 5)
    page.mouse.down(button="right")
    page.mouse.up(button="right")
    menus = [event for event in page.evaluate("window.seen") if event["type"] == "contextmenu"]
    assert menus and all(event["prevented"] for event in menus), menus


# BROWSER KEYS


@pytest.mark.parametrize("keys", BROWSER_KEYS)
@pytest.mark.parametrize("target", ["body", "#field", "#editable"])
def test_browser_keys_do_nothing(page, keys, target):
    if target == "body":
        page.click("#text")
    else:
        page.focus(target)
    _clear(page)
    page.keyboard.press(keys)
    assert _last(page, type_="keydown")["prevented"] is True, f"{keys} reached the browser"


@pytest.mark.parametrize("key", ["BrowserBack", "BrowserForward", "BrowserRefresh", "BrowserHome"])
def test_the_keyboards_browser_keys_do_nothing(page, key):
    # Keys on some keyboards that Playwright cannot press: raised as the
    # browser raises them, on the focused text field.
    page.focus("#field")
    _clear(page)
    page.evaluate(
        "key => document.activeElement.dispatchEvent("
        "new KeyboardEvent('keydown', {key, bubbles: true, cancelable: true}))",
        key,
    )
    assert _last(page, type_="keydown")["prevented"] is True, f"{key} reached the browser"


def test_reload_and_back_leave_the_page_where_it_is(page):
    page.evaluate("window.marker = 'still here'")
    for keys in ("F5", "Control+r", "Control+Shift+R", "Alt+ArrowLeft"):
        page.keyboard.press(keys)
    assert page.evaluate("window.marker") == "still here"


@pytest.mark.parametrize("button", [3, 4], ids=["back", "forward"])
def test_the_mouse_side_buttons_do_not_navigate(page, button):
    _clear(page)
    page.evaluate(
        """button => {
            const target = document.getElementById('text');
            for (const type of ['mousedown', 'mouseup', 'auxclick']) {
                target.dispatchEvent(new MouseEvent(type, {bubbles: true, cancelable: true, button}));
            }
        }""",
        button,
    )
    events = page.evaluate("window.seen")
    assert len(events) == 3 and all(event["prevented"] for event in events), events


def test_the_middle_and_left_buttons_are_left_alone(page):
    _clear(page)
    page.click("#text", button="middle")
    page.click("#text")
    events = [event for event in page.evaluate("window.seen") if event["type"] in ("mousedown", "mouseup")]
    assert events and not any(event["prevented"] for event in events), events


# EDITING STILL WORKS


@pytest.mark.parametrize("keys", EDITING_KEYS)
@pytest.mark.parametrize("target", ["#field", "#area", "#editable"])
def test_editing_keys_are_left_alone(page, keys, target):
    page.focus(target)
    _clear(page)
    page.keyboard.press(keys)
    assert _last(page, type_="keydown")["prevented"] is False, f"{keys} was blocked in {target}"


def test_typing_in_any_script_and_tab_work(page):
    page.focus("#field")
    page.keyboard.type("Ciao Æ ü 東京 😀")
    assert page.input_value("#field") == "Ciao Æ ü 東京 😀"
    page.keyboard.press("Tab")
    assert page.evaluate("document.activeElement.id") == "other"


def test_copy_cut_and_paste_still_move_the_text(page):
    page.fill("#field", "da copiare")
    page.focus("#field")
    page.keyboard.press("Control+a")
    page.keyboard.press("Control+c")
    page.focus("#area")
    page.keyboard.press("Control+v")
    assert page.input_value("#area") == "da copiare"

    page.keyboard.press("Control+a")
    page.keyboard.press("Control+x")
    assert page.input_value("#area") == ""
    page.focus("#other")
    page.keyboard.press("Control+v")
    assert page.input_value("#other") == "da copiare"

    page.keyboard.press("Control+z")
    assert page.input_value("#other") == ""


def test_running_the_script_twice_is_harmless(page):
    page.evaluate(SCRIPT.read_text(encoding="utf-8"))
    page.click("#text", button="right")
    assert _last(page, type_="contextmenu")["prevented"] is True
    page.focus("#field")
    page.keyboard.press("Control+a")
    assert _last(page, type_="keydown")["prevented"] is False
    assert page.evaluate("window.appHandled") == 1
