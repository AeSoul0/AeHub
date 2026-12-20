"""
@file tests/desktop/test_desktop_update_progress.py
@description The update's progress window: from Install to the restart, on Windows and Linux.

Before this, pressing *Install* on the update dialog showed nothing until
ÆHub restarted (or failed): the download ran unseen, for minutes on a slow
line. Now a small window (`desktop/ui/update.html`) shows the download's
percentage and megabytes, then "Installing…", and the app installs the
update and restarts by itself.

Tested here, on the system the tests run on:

- `update_progress.rs` built and tested on its own with rustc: the
  percentage (unknown size, size zero, more bytes than announced, a huge
  file), how often the window is refreshed, a download that stalls (a cable
  pulled, Wi-Fi lost, a server that never answers), the message for each
  failure, and a version from the manifest that cannot break the script;
- the real page in Chromium (the engine of WebView2 on Windows), under the
  app's own CSP, fed the very scripts the Rust code builds: every stage, in
  English and Italian, with sizes in each language's format, a bar that
  moves when the size is unknown, never past 100% or below 0%, a hostile
  version shown as text, a call before the page is ready;
- main.rs: a failed download (no network, interrupted, stalled, a bad
  signature) closes the window and says nothing was installed, while ÆHub
  keeps running; the window goes nowhere, opens nothing and cannot be
  closed mid-update; ÆHub is hidden and its engine stopped only after the
  download is complete and verified; on Linux the window says the system
  will ask for the password (pkexec), on Windows the NSIS installer takes
  over as before.

Needs rustc for the first part and Playwright's Chromium for the second;
each is skipped otherwise (unless AEHUB_BROWSER_SMOKE=1 asks for Chromium).
"""

from __future__ import annotations

import json
import re

import pytest
from update_shell import CONF, MAIN, PAGE, SCRIPT, SHELL, UI, probe_lines, run_update_tests, rust_function

ORIGIN = "http://tauri.localhost"

# THE DECISIONS (update_progress.rs, built on its own)


def test_the_progress_rules_pass_their_own_tests(tmp_path):
    output = run_update_tests(tmp_path)
    # Every rule ran: none was filtered out or ignored.
    assert re.search(r"test result: ok\. (\d+) passed; 0 failed; 0 ignored", output), output
    for name in (
        "the_percentage_with_an_unknown_or_wrong_size",
        "a_download_that_stops_is_noticed",
        "a_version_from_the_manifest_cannot_break_out_of_the_script",
        "every_failure_says_nothing_was_installed",
    ):
        assert f"tests::{name} ... ok" in output, output


# What main.rs evaluates in the window, built by the real Rust code.
PROBE = r"""
#[path = "{module}"]
mod update_progress;

fn main() {{
    use update_progress::*;
    let lines = [
        script(&downloading("1.0.3", 0, None)),
        script(&downloading("1.0.3", 13_002_343, Some(52_009_369))),
        script(&downloading("1.0.3", 52_009_369, Some(52_009_369))),
        script(&downloading("1.0.3", 60_000_000, Some(52_009_369))),
        script(&downloading("1.0.3", 7_340_032, None)),
        script(&downloading("1.0.3", 7_340_032, Some(0))),
        script(&installing("1.0.3", true)),
        script(&installing("1.0.3", false)),
        script(&downloading("1\");document.title='pwned';//</script>\u{{2028}}", 0, Some(10))),
    ];
    for line in lines {{
        println!("{{line}}");
    }}
}}
"""


@pytest.fixture(scope="module")
def scripts(tmp_path_factory) -> list[str]:
    lines = probe_lines(tmp_path_factory, "probe", PROBE)
    assert len(lines) == 9, lines
    return lines


def test_every_payload_is_valid_json(scripts):
    for line in scripts:
        prefix, suffix = "window.aehubUpdate && window.aehubUpdate.show(", ");"
        assert line.startswith(prefix) and line.endswith(suffix), line
        payload = json.loads(line[len(prefix) : -len(suffix)])
        assert payload["stage"] in {"downloading", "installing"}
    hostile = json.loads(scripts[8][len("window.aehubUpdate && window.aehubUpdate.show(") : -2])
    assert hostile["version"] == "1\");document.title='pwned';//</script> "


# THE PAGE, IN CHROMIUM, UNDER THE APP'S CSP


def _csp() -> str:
    return json.loads(CONF.read_text(encoding="utf-8"))["app"]["security"]["csp"]


def _open(shell_browser, locale: str, reduced_motion: str = "no-preference"):
    context = shell_browser.new_context(locale=locale, reduced_motion=reduced_motion)
    errors: list[str] = []
    files = {"/update.html": (PAGE, "text/html"), "/update.js": (SCRIPT, "text/javascript")}

    def serve(route):
        path = route.request.url[len(ORIGIN) :]
        if path not in files:
            return route.fulfill(status=404, body="")
        file, kind = files[path]
        route.fulfill(
            status=200,
            content_type=f"{kind}; charset=utf-8",
            headers={"Content-Security-Policy": _csp()},
            body=file.read_bytes(),
        )

    context.route(f"{ORIGIN}/**", serve)
    page = context.new_page()
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.on("console", lambda message: message.type == "error" and errors.append(message.text))
    page.goto(f"{ORIGIN}/update.html")
    page.wait_for_function("window.aehubUpdate !== undefined")
    return context, page, errors


@pytest.fixture
def english(shell_browser):
    context, page, errors = _open(shell_browser, "en-US")
    yield page, errors
    context.close()


@pytest.fixture
def italian(shell_browser):
    context, page, errors = _open(shell_browser, "it-IT")
    yield page, errors
    context.close()


def _state(page) -> dict:
    return page.evaluate(
        """() => {
            const track = document.getElementById("track");
            return {
                title: document.getElementById("title").textContent,
                status: document.getElementById("status").textContent,
                note: document.getElementById("note").textContent,
                busy: track.classList.contains("busy"),
                width: document.getElementById("bar").style.width,
                now: track.getAttribute("aria-valuenow"),
                lang: document.documentElement.lang,
                docTitle: document.title,
            };
        }"""
    )


def test_the_page_runs_under_the_apps_csp_without_errors(english):
    page, errors = english
    state = _state(page)
    # Before any progress: preparing, a moving bar, never 0% stuck.
    assert state["status"] == "Preparing the download…"
    assert state["busy"] is True
    assert errors == []
    # No inline script: the CSP allows scripts from the app only.
    assert "<script>" not in PAGE.read_text(encoding="utf-8")
    assert "'unsafe-inline'" not in _csp().split("style-src")[0]


def test_the_download_in_english(english, scripts):
    page, errors = english
    page.evaluate(scripts[1])
    state = _state(page)
    assert state["title"] == "Updating ÆHub to 1.0.3"
    assert state["status"] == "Downloading the update… 25% (12.4\u00a0MB of 49.6\u00a0MB)"
    assert state["busy"] is False
    assert state["width"] == "25%"
    assert state["now"] == "25"

    page.evaluate(scripts[2])
    assert _state(page)["status"] == "Downloading the update… 100% (49.6\u00a0MB of 49.6\u00a0MB)"
    assert errors == []


def test_the_download_in_italian(italian, scripts):
    page, errors = italian
    state = _state(page)
    assert state["status"] == "Preparazione del download…"
    assert state["lang"] == "it"

    page.evaluate(scripts[1])
    state = _state(page)
    assert state["title"] == "Aggiornamento di ÆHub alla 1.0.3"
    assert state["status"] == "Download dell'aggiornamento… 25% (12,4\u00a0MB di 49,6\u00a0MB)"
    assert state["note"] == "Non spegnere il computer. ÆHub si riavvia da solo quando ha finito."
    assert errors == []


def test_more_bytes_than_announced_stop_at_100(english, scripts):
    page, _ = english
    page.evaluate(scripts[3])
    state = _state(page)
    assert state["width"] == "100%"
    assert state["status"].startswith("Downloading the update… 100% (57.2\u00a0MB")


def test_a_percentage_out_of_range_is_clamped(english):
    page, errors = english
    for given, shown in ((250, "100%"), (-5, "0%"), (33.9, "33%")):
        page.evaluate(
            "(p) => window.aehubUpdate.show({stage: 'downloading', version: '1.0.3', downloaded: 1, total: 2, percent: p})",
            given,
        )
        assert _state(page)["width"] == shown
    assert errors == []


@pytest.mark.parametrize("index", [4, 5], ids=["no-size", "size-zero"])
def test_an_unknown_size_moves_the_bar_and_counts_megabytes(english, scripts, index):
    page, _ = english
    page.evaluate(scripts[1])  # a known size first: the bar must go back to moving
    page.evaluate(scripts[index])
    state = _state(page)
    assert state["status"] == "Downloading the update… 7.0\u00a0MB"
    assert state["busy"] is True
    assert state["width"] == ""
    assert state["now"] is None


def test_installing_says_what_happens_next(english, italian, scripts):
    page, _ = english
    page.evaluate(scripts[6])  # Linux: pkexec asks for the password
    state = _state(page)
    assert state["status"] == "Installing the update… enter your password if the system asks for it."
    assert state["busy"] is True
    page.evaluate(scripts[7])  # Windows: the installer runs by itself
    assert _state(page)["status"] == "Installing the update…"

    page, _ = italian
    page.evaluate(scripts[6])
    assert _state(page)["status"] == "Installazione dell'aggiornamento… inserisci la password se il sistema la chiede."


def test_a_hostile_version_is_shown_as_text(english, scripts):
    page, errors = english
    page.evaluate(scripts[8])
    state = _state(page)
    assert state["docTitle"] == "ÆHub update"
    assert "</script>" in state["title"]
    assert page.evaluate("document.querySelectorAll('script').length") == 1
    assert errors == []


def test_nonsense_is_ignored(english):
    page, errors = english
    before = _state(page)
    for value in ("null", "42", "'text'", "{stage: 'unknown'}", "{}"):
        page.evaluate(f"window.aehubUpdate.show({value})")
    assert _state(page) == before
    assert errors == []
    # The page cannot be told to do anything else.
    assert page.evaluate("Object.isFrozen(window.aehubUpdate)") is True
    page.evaluate("try { window.aehubUpdate = null } catch (e) {}")
    assert page.evaluate("typeof window.aehubUpdate.show") == "function"


def test_a_call_before_the_page_is_ready_does_nothing(shell_browser, scripts):
    context = shell_browser.new_context()
    page = context.new_page()
    errors: list[str] = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.set_content("<p>loading</p>")
    # main.rs may run a script while update.html is still loading.
    page.evaluate(scripts[1])
    assert errors == []
    context.close()


def test_reduced_motion_keeps_a_still_bar(shell_browser, scripts):
    context, page, _ = _open(shell_browser, "en-US", reduced_motion="reduce")
    page.evaluate(scripts[0])
    animation = page.evaluate("getComputedStyle(document.getElementById('bar')).animationName")
    assert animation == "none"
    context.close()


# THE SHELL (main.rs)


def _main() -> str:
    return MAIN.read_text(encoding="utf-8")


def test_the_shell_uses_the_progress_module_and_page():
    source = _main()
    assert "mod update_progress;" in source
    assert 'WebviewUrl::App("update.html".into())' in source
    # The old silent download is gone.
    assert "update.download(|_, _| {}, || {})" not in source


def test_a_failed_download_closes_the_window_and_keeps_aehub_running():
    offer = rust_function(_main(), "offer_update")
    failed = offer[offer.index("Err(failure) =>") : offer.index("if STOPPING.swap(true")]
    # The reason in the same window, then the window goes and ÆHub stays.
    assert failed.index("failure.message()") < failed.index("window.destroy()")
    assert "return;" in failed
    # Nothing stops the engine before the download is complete and verified.
    assert offer.index("download_with_progress") < offer.index("stop_engine(&app)")


def test_each_cause_of_failure_has_its_own_message():
    failure_of = rust_function(_main(), "failure_of")
    # No network or GitHub unreachable.
    assert re.search(r"is_connect\(\) \|\| error\.is_timeout\(\) => Failure::NoConnection", failure_of)
    # The connection dropped mid-download.
    assert "Error::Reqwest(_) => Failure::Interrupted" in failure_of
    # A server error (404, 503...).
    assert "Error::Network(details) => Failure::Refused" in failure_of
    # A file not signed by ÆHub, or signed for another version.
    for variant in ("Minisign", "Base64", "SignatureUtf8", "SignedVersionMismatch"):
        assert f"Error::{variant}" in failure_of
    assert "Failure::BadSignature" in failure_of


def test_a_stalled_or_cancelled_download_is_given_up():
    download = rust_function(_main(), "download_with_progress")
    assert "tracker.stalled(now())" in download
    assert download.count("task.abort()") == 2
    assert "Failure::Stalled" in download
    assert "Failure::Cancelled" in download
    assert "STOPPING.load" in download
    # The window is not refreshed on every chunk.
    assert "if tracker.chunk(" in download


def test_the_update_window_goes_nowhere_and_cannot_be_closed_mid_update():
    window = rust_function(_main(), "open_update_window")
    assert ".closable(false)" in window
    assert ".resizable(false)" in window
    assert ".initialization_script_for_all_frames(NO_BROWSER_MENU)" in window
    assert ".browser_accelerator_keys(false)" in window
    assert "NewWindowResponse::Deny" in window
    assert 'url.scheme() == "tauri" || url.host_str() == Some("tauri.localhost")' in window
    # The close button (Alt+F4 on Linux included) is refused too: while the
    # window asks, closing it is the answer "close" (Later, OK).
    closing = _main()[_main().index("if label == UPDATE_WINDOW => {") :]
    assert closing.index("api.prevent_close();") < closing.index("UPDATE_ASKING.load")
    # Still no IPC for any page.
    assert json.loads(CONF.read_text(encoding="utf-8"))["app"]["security"]["capabilities"] == []


def test_installing_is_shown_before_aehub_goes_away():
    offer = rust_function(_main(), "offer_update")
    shown = offer.index("update_progress::installing(")
    assert shown < offer.index("main.hide()") < offer.index("stop_engine(&app)")
    assert offer.index("stop_engine(&app)") < offer.index("install_downloaded_update(")
    # A failed installation says so in the same window, then closes it.
    failed = offer[offer.index("install_downloaded_update(") :]
    assert failed.index("The update could not be installed.") < failed.index("window.destroy()")


def test_linux_packages_say_the_password_is_asked():
    asks = rust_function(_main(), "asks_password")
    assert 'cfg!(target_os = "linux")' in asks
    assert "BundleType::Rpm | tauri::utils::config::BundleType::Deb" in asks
    # On Windows the NSIS installer (passive) still does the installation.
    install = rust_function(_main(), "install_downloaded_update")
    assert "update.install(bytes)" in install
    conf = json.loads(CONF.read_text(encoding="utf-8"))
    assert conf["plugins"]["updater"]["windows"]["installMode"] == "passive"


def test_the_page_ships_with_the_app():
    conf = json.loads(CONF.read_text(encoding="utf-8"))
    assert (SHELL / conf["build"]["frontendDist"]).resolve() == UI.resolve()
    assert PAGE.is_file() and SCRIPT.is_file()
    html = PAGE.read_text(encoding="utf-8")
    assert '<script src="update.js"></script>' in html
    for element in ("title", "track", "bar", "status", "note"):
        assert f'id="{element}"' in html
    # Nothing from outside the app.
    assert not re.search(r"(src|href)=\"(https?:)?//", html)
