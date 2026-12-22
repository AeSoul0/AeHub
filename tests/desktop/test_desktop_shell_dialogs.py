"""
@file tests/desktop/test_desktop_shell_dialogs.py
@description No system message box in the desktop shell (point 2 of the post-1.1.0 roadmap, part b).

The shell asked its questions in the system's grey message boxes: the
update's offer (Install / Later), "no update yet", a failed check, download
or installation, and "ÆHub could not start". They are now in ÆHub's own
window (ui/update.html, the one of the update's progress), in its style,
in English or Italian, from the keyboard:

- the shell (main.rs, Cargo.toml): no dialog plugin, no message box; each
  of those moments goes through the window and waits for the answer;
- the payloads (update_progress.rs, built and run by rustc): JSON only, the
  answers read from the page's navigation and nothing else;
- the page in Chromium, under the app's CSP: the offer with the release's
  notes, Install focused, Enter installs, Esc and Later postpone; a message
  with OK; then the progress with no button left; a hostile text stays text;
  the whole window fits its 520 x 320 size.

The page part needs Playwright's Chromium (AEHUB_BROWSER_SMOKE=1 makes it
required); the payloads need rustc.
"""

from __future__ import annotations

import json
import os
import re

import pytest
from update_shell import CONF, MAIN, PAGE, SCRIPT, SHELL, UI, probe_lines, rust_function

ORIGIN = "http://127.0.0.1:47141"


# THE SHELL: NO SYSTEM MESSAGE BOX LEFT


def test_the_shell_has_no_message_box_left():
    source = MAIN.read_text(encoding="utf-8")
    for native in ("tauri_plugin_dialog", ".dialog()", "blocking_show", "MessageDialog"):
        assert native not in source, native
    assert "tauri-plugin-dialog" not in (SHELL / "Cargo.toml").read_text(encoding="utf-8")
    # Nor in the pages the shell bundles.
    for page in UI.iterdir():
        if page.suffix in {".js", ".html"}:
            text = page.read_text(encoding="utf-8")
            assert not re.search(r"\b(?:window\.)?(?:alert|confirm|prompt)\s*\(", text), page.name


def test_every_question_goes_through_the_window_and_waits():
    source = MAIN.read_text(encoding="utf-8")
    offer = rust_function(source, "offer_update")
    assert "update_progress::offer(" in offer
    assert 'if answer != "install"' in offer
    # Nothing is downloaded before the answer.
    assert offer.index("ask(") < offer.index("download_with_progress")
    # A failed download or installation: in the window, then it goes.
    assert offer.count('update_progress::message("error"') == 2
    tell = rust_function(source, "tell")
    assert "open_update_window(app" in tell and "ask(" in tell and "window.destroy()" in tell
    fail = rust_function(source, "fail")
    assert 'update_progress::message("error", "ÆHub"' in fail
    # The engine stops and the app ends after the owner read why.
    assert fail.index("ask(") < fail.index("stop_engine(app)") < fail.index("app.exit(1)")


def test_the_answer_is_read_from_the_page_navigation_and_cancelled():
    window = rust_function(MAIN.read_text(encoding="utf-8"), "open_update_window")
    navigation = window[window.index(".on_navigation(") : window.index(".on_new_window(")]
    assert 'url.path().ends_with("/update.html")' in navigation
    assert "update_progress::choice_of(url.query())" in navigation
    assert "return false;" in navigation
    # Anything else stays inside the app, as before.
    assert 'url.scheme() == "tauri" || url.host_str() == Some("tauri.localhost")' in navigation
    # Still no IPC for any page.
    assert json.loads(CONF.read_text(encoding="utf-8"))["app"]["security"]["capabilities"] == []


def test_closing_the_window_answers_only_while_it_asks():
    source = MAIN.read_text(encoding="utf-8")
    closing = source[source.index("if label == UPDATE_WINDOW => {") :]
    closing = closing[: closing.index("RunEvent::Exit")]
    assert closing.index("api.prevent_close();") < closing.index("UPDATE_ASKING.load")
    assert 'send("close")' in closing
    ask = rust_function(source, "ask")
    assert ask.index("UPDATE_ASKING.store(true") < ask.index("recv_timeout")
    assert "UPDATE_ASKING.store(false" in ask


PROBE = r"""
#[path = "{module}"]
mod update_progress;

fn main() {{
    use update_progress::*;
    let lines = [
        offer("1.0.4", "1.0.3", Some("• Progress window\n• Check now")),
        offer("1.0.4", "1.0.3", Some("ÆHub v1.0.4")),
        message("error", "ÆHub update", "No connection.\n\nNothing was installed."),
        message("info", "ÆHub", "</script><img src=x onerror=alert(1)>\u{{2028}}"),
    ];
    for line in lines {{
        println!("{{line}}");
    }}
    for query in ["choice=install", "choice=later", "choice=ok", "choice=delete", "", "x=1&choice=ok"] {{
        println!("{{:?}}", choice_of(Some(query)));
    }}
}}
"""


@pytest.fixture(scope="module")
def payloads(tmp_path_factory) -> list[str]:
    return probe_lines(tmp_path_factory, "dialogs", PROBE, required=os.getenv("AEHUB_BROWSER_SMOKE") == "1")


def test_the_payloads_are_json_and_only_three_answers_count(payloads):
    offer, bare, error, hostile = (json.loads(line) for line in payloads[:4])
    assert offer == {
        "stage": "offer",
        "version": "1.0.4",
        "current": "1.0.3",
        "notes": "• Progress window\n• Check now",
    }
    assert bare["notes"] is None
    assert error["kind"] == "error" and error["text"].startswith("No connection.\n\n")
    assert hostile["text"].startswith("</script><img")
    assert "</script>" not in payloads[3], "the payload cannot close a script"
    assert payloads[4:] == ['Some("install")', 'Some("later")', 'Some("ok")', "None", "None", "None"]


# THE PAGE, IN CHROMIUM, UNDER THE APP'S CSP


def _open(browser, locale: str):
    """update.html at the window's size; the answers it sends, recorded."""
    context = browser.new_context(locale=locale, viewport={"width": 520, "height": 320})
    errors: list[str] = []
    answers: list[str] = []
    csp = json.loads(CONF.read_text(encoding="utf-8"))["app"]["security"]["csp"]
    files = {"/update.html": (PAGE, "text/html"), "/update.js": (SCRIPT, "text/javascript")}

    def serve(route):
        path, _, query = route.request.url[len(ORIGIN) :].partition("?")
        if path == "/update.html" and query:
            # main.rs reads the answer and cancels the navigation: a 204 does
            # the same here, the page stays.
            answers.append(query)
            return route.fulfill(status=204, body="")
        if path not in files:
            return route.fulfill(status=404, body="")
        file, kind = files[path]
        route.fulfill(
            status=200,
            content_type=f"{kind}; charset=utf-8",
            headers={"Content-Security-Policy": csp},
            body=file.read_bytes(),
        )

    context.route(f"{ORIGIN}/**", serve)
    page = context.new_page()
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.on("console", lambda message: message.type == "error" and errors.append(message.text))
    page.on("dialog", lambda dialog: errors.append(f"native dialog: {dialog.type}"))
    page.goto(f"{ORIGIN}/update.html")
    page.wait_for_function("window.aehubUpdate !== undefined")
    return context, page, errors, answers


def _show(page, state: dict) -> None:
    page.evaluate("state => window.aehubUpdate.show(state)", state)


OFFER = {"stage": "offer", "version": "1.0.4", "current": "1.0.3", "notes": "• Progress window\n• Check now"}


@pytest.mark.parametrize(
    "locale,title,install,later,text",
    [
        ("en-US", "ÆHub 1.0.4 is available", "Install", "Later", "You have 1.0.3. Install it now?"),
        ("it-IT", "È disponibile ÆHub 1.0.4", "Installa", "Più tardi", "Hai la 1.0.3. Installarla ora?"),
    ],
)
def test_the_offer_from_the_keyboard(shell_browser, locale, title, install, later, text):
    from playwright.sync_api import expect

    context, page, errors, answers = _open(shell_browser, locale)
    try:
        _show(page, OFFER)
        expect(page.locator("#title")).to_have_text(title)
        expect(page.locator("#text")).to_contain_text(text)
        expect(page.locator("#notes")).to_contain_text("• Progress window\n• Check now")
        expect(page.locator("#track")).to_be_hidden()
        expect(page.locator("#status")).to_be_hidden()
        install_button = page.get_by_role("button", name=install)
        expect(install_button).to_be_focused()

        page.keyboard.press("Escape")
        page.wait_for_timeout(200)
        page.keyboard.press("Tab")
        expect(page.get_by_role("button", name=later)).to_be_focused()
        page.keyboard.press("Enter")
        page.wait_for_timeout(200)
        install_button.focus()
        page.keyboard.press("Enter")
        page.wait_for_timeout(200)
        assert answers == ["choice=later", "choice=later", "choice=install"]

        # Installing: the question goes, the progress comes, no button left.
        _show(page, {"stage": "downloading", "version": "1.0.4", "downloaded": 0, "total": None, "percent": None})
        expect(page.locator("#actions")).to_be_hidden()
        expect(page.locator("#notes")).to_be_hidden()
        expect(page.locator("#track")).to_be_visible()
        page.keyboard.press("Escape")
        page.wait_for_timeout(200)
        assert answers == ["choice=later", "choice=later", "choice=install"], "Esc no longer answers"
        assert errors == []
    finally:
        context.close()


def test_an_offer_without_notes_and_long_notes_fit_the_window(shell_browser):
    from playwright.sync_api import expect

    context, page, errors, _answers = _open(shell_browser, "en-US")
    try:
        _show(page, {**OFFER, "notes": None})
        expect(page.locator("#notes")).to_be_hidden()
        long_notes = "\n".join(f"• Point {i} with a longer description of what changed" for i in range(1, 15))
        _show(page, {**OFFER, "notes": long_notes})
        # The notes scroll inside their box; the buttons stay in the window.
        box = page.get_by_role("button", name="Later").bounding_box()
        assert box is not None and box["y"] + box["height"] <= 320, box
        assert page.evaluate("() => document.documentElement.scrollWidth <= 520")
        assert errors == []
    finally:
        context.close()


def test_a_message_with_ok_and_a_hostile_text(shell_browser):
    from playwright.sync_api import expect

    context, page, errors, answers = _open(shell_browser, "it-IT")
    try:
        _show(
            page,
            {
                "stage": "message",
                "kind": "error",
                "title": "ÆHub",
                "text": "ÆHub could not start: port in use.\n\nDetails: C:\\Users\\a\\AEHub\\aehub.log",
            },
        )
        expect(page.locator("#title")).to_have_text("ÆHub")
        expect(page.locator("#text")).to_have_text(
            "ÆHub could not start: port in use.\n\nDetails: C:\\Users\\a\\AEHub\\aehub.log"
        )
        ok = page.get_by_role("button", name="OK")
        expect(ok).to_be_focused()
        page.keyboard.press("Enter")
        page.wait_for_timeout(200)
        assert answers == ["choice=ok"]

        _show(page, {"stage": "message", "kind": "info", "title": "x", "text": "<img src=x onerror=alert(1)>"})
        expect(page.locator("#text")).to_have_text("<img src=x onerror=alert(1)>")
        assert page.locator("#text img").count() == 0
        page.keyboard.press("Escape")
        page.wait_for_timeout(200)
        assert answers == ["choice=ok", "choice=ok"]
        assert errors == []
    finally:
        context.close()
