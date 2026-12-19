"""
@file tests/desktop/test_desktop_attachments.py
@description The Nucleo's "+" menu and attachments (point 4 of the post-1.1.0 roadmap).

In Chromium, the engine of WebView2 on Windows, on the static export:

- the "+" menu: three items, each with its icon and one line; the arrows,
  Home and End move between them and Esc gives the focus back to "+"; on a
  phone-sized window it is a sheet that fits the screen; in English and
  Italian;
- a file chosen on the device shows its preview (an image) or its chip; a
  type ÆHub cannot read, an empty file or one too large is refused, by name;
- files dragged onto the page attach, and the dock shows where they go;
- a long pasted text becomes "pasted-text.txt", a short one stays typed;
- what is attached reaches POST /api/orchestrator/ask.

The shell (main.rs, no_browser_menu.js): Tauri's own drop handler is off, so
WebView2 hands the drop to the page; a file dropped where the page takes none
is not opened in place of ÆHub.

With the real engine on real PostgreSQL: a large attachment goes up with its
progress on show and its text reaches the model.

Needs the static export (frontend/out) and Playwright's Chromium
(AEHUB_BROWSER_SMOKE=1 makes them required); the engine part needs
PostgreSQL with pgvector, like the experience suite.
"""

from __future__ import annotations

import json
import mimetypes
import re
from pathlib import Path
from typing import Any, Dict, List

import desktop_harness as harness
import pytest

ROOT = Path(__file__).resolve().parents[2]
SHELL = ROOT / "desktop" / "src-tauri" / "src"
ORIGIN = "http://127.0.0.1:47139"

# A PNG of one pixel: a real image, so the preview has something to draw.
PIXEL = bytes.fromhex(
    "89504e470d0a1a0a0000000d4948445200000001000000010806000000"
    "1f15c4890000000d49444154789c6360f8cfc0f01f0005000201e2b5f4"
    "6c0000000049454e44ae426082"
)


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

TEXT = {
    "en": {
        "plus": "Attach images or files",
        "items": [
            ("Upload from this device", "Images, PDFs, Office documents and text files"),
            ("Search indexed documents", "The files ÆHub has already read"),
            ("Browse allowed folders", "Pick a file from the folders ÆHub may open"),
        ],
        "command": "Command",
        "strip": "Attachments",
        "send": "SEND",
        "drop": "Drop files here to attach them",
        "type": "«setup.exe»: ÆHub cannot read this type of file.",
        "empty": "«empty.txt» is empty.",
        "size": "«huge.pdf» is larger than 5 MB.",
        "pasted": "The long text you pasted is attached as «pasted-text.txt».",
        "preview": "Preview of pixel.png",
    },
    "it": {
        "plus": "Allega immagini o file",
        "items": [
            ("Carica da questo dispositivo", "Immagini, PDF, documenti Office e file di testo"),
            ("Cerca nei documenti indicizzati", "I file che ÆHub ha già letto"),
            ("Sfoglia le cartelle consentite", "Scegli un file dalle cartelle che ÆHub può aprire"),
        ],
        "command": "Comando",
        "strip": "Allegati",
        "send": "INVIA",
        "drop": "Rilascia qui i file per allegarli",
        "type": "«setup.exe»: ÆHub non sa leggere questo tipo di file.",
        "empty": "«empty.txt» è vuoto.",
        "size": "«huge.pdf» supera 5 MB.",
        "pasted": "Il testo lungo che hai incollato è allegato come «pasted-text.txt».",
        "preview": "Anteprima di pixel.png",
    },
}


def _nucleo(browser: Any, language: str, width: int, asks: List[bytes]) -> Any:
    context = browser.new_context(
        locale="it-IT" if language == "it" else "en-US", viewport={"width": width, "height": 860}
    )
    context.add_init_script(FAKE_STREAM)
    context.add_init_script(f"try {{ localStorage.setItem('aehub.language', {json.dumps(language)}); }} catch (e) {{}}")

    def serve(route: Any) -> None:
        request = route.request
        path = request.url[len(ORIGIN) :].split("?", 1)[0]
        replies: Dict[str, Any] = {
            "/api/auth/verify": {"status": "ok", "role": "admin", "workspace_id": "w"},
            "/api/interface": {
                "language": language,
                "languages": ["en", "it"],
                "voice_language_warning": False,
                "voice": {"enabled": False, "engine": "piper", "name": "", "language": language, "barge_in": False},
                "wake": {"word": "off", "label": "", "threshold": 0.5},
                "attachments": {"max_files": 4, "max_file_mb": 5, "max_total_mb": 10},
            },
            "/api/runs/live": {"halted": False, "halt_reason": None, "limits": LIMITS, "runs": []},
            "/api/runs/stats": {"budget": {"month_spent": 0, "monthly_budget": 30}},
            "/api/documents": {"files": []},
            "/api/documents/browse": {"path": None, "parent": None, "folders": [], "files": [], "truncated": False},
        }
        if path == "/api/orchestrator/ask":
            asks.append(request.post_data_buffer or b"")
            reply = {"transcription": "Done.", "audio_base64": ""}
            return route.fulfill(status=200, content_type="application/json", body=json.dumps(reply))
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


def _focused(page: Any) -> str:
    return page.evaluate("() => document.activeElement && document.activeElement.textContent")


# THE "+" MENU


@pytest.mark.parametrize("language,width", [("it", 1280), ("en", 1280), ("it", 360), ("en", 800)])
def test_the_plus_menu_from_the_keyboard(browser, language, width):
    from playwright.sync_api import expect

    text = TEXT[language]
    context = _nucleo(browser, language, width, [])
    context.add_init_script(harness.AGENT_ON)
    page = context.new_page()
    try:
        page.goto(f"{ORIGIN}/")
        plus = page.get_by_role("button", name=text["plus"])
        plus.focus()
        page.keyboard.press("Enter")

        items = page.get_by_role("menuitem")
        expect(items).to_have_count(3)
        for index, (label, hint) in enumerate(text["items"]):
            item = items.nth(index)
            expect(item).to_contain_text(label)
            expect(item).to_contain_text(hint)
            assert item.locator("svg").count() == 1, "every item has its icon"
        expect(items.first).to_be_focused()

        page.keyboard.press("ArrowUp")
        expect(items.nth(2)).to_be_focused()
        page.keyboard.press("ArrowDown")
        expect(items.first).to_be_focused()
        page.keyboard.press("End")
        expect(items.nth(2)).to_be_focused()
        page.keyboard.press("Home")
        page.keyboard.press("ArrowDown")
        expect(items.nth(1)).to_be_focused()

        # The menu sits inside the window, labels not cut, at every width.
        box = page.get_by_role("dialog", name=text["plus"]).bounding_box()
        assert box is not None
        assert box["x"] >= 0 and box["x"] + box["width"] <= width + 0.5, (box, width)
        assert box["y"] >= 0, box
        for index in range(3):
            label = items.nth(index).locator("strong")
            assert label.evaluate("node => node.scrollWidth <= node.clientWidth + 1"), (
                f"{text['items'][index][0]} is cut at {width} px"
            )

        # Into the search and back.
        page.keyboard.press("Enter")
        expect(page.get_by_role("searchbox")).to_be_focused()
        back = page.locator("button[aria-label]").filter(has=page.locator("path[d='M15 6l-6 6 6 6']")).first
        back.click()
        expect(items.nth(1)).to_be_focused()

        page.keyboard.press("Escape")
        expect(page.get_by_role("menu")).to_have_count(0)
        expect(plus).to_be_focused()
    finally:
        context.close()


# FILES: CHOSEN, DROPPED, PASTED, SENT


DROP = """
async ([names, target]) => {
    const transfer = new DataTransfer();
    for (const [name, size] of names) {
        transfer.items.add(new File([new Uint8Array(size)], name));
    }
    const on = document.querySelector(target);
    const fire = (type) => {
        const event = new DragEvent(type, { bubbles: true, cancelable: true, dataTransfer: transfer });
        on.dispatchEvent(event);
        return event.defaultPrevented;
    };
    const entered = fire("dragenter");
    await new Promise((resolve) => setTimeout(resolve, 50));
    const hint = document.body.innerText;
    const over = fire("dragover");
    const dropped = fire("drop");
    return { entered, over, dropped, hint };
}
"""

PASTE = """
([selector, text]) => {
    const transfer = new DataTransfer();
    transfer.setData("text/plain", text);
    const event = new ClipboardEvent("paste", { bubbles: true, cancelable: true, clipboardData: transfer });
    document.querySelector(selector).dispatchEvent(event);
    return event.defaultPrevented;
}
"""


@pytest.mark.parametrize("language,width", [("it", 1280), ("en", 1280), ("it", 360)])
def test_files_chosen_dropped_and_pasted_reach_the_command(browser, tmp_path, language, width):
    from playwright.sync_api import expect

    text = TEXT[language]
    asks: List[bytes] = []
    context = _nucleo(browser, language, width, asks)
    context.add_init_script(harness.AGENT_ON)
    page = context.new_page()
    try:
        page.goto(f"{ORIGIN}/")
        command = page.get_by_role("textbox", name=text["command"])
        expect(command).to_be_visible()

        # Chosen on the device: an image with its preview, a type refused, an empty file.
        image = tmp_path / "pixel.png"
        image.write_bytes(PIXEL)
        tool = tmp_path / "setup.exe"
        tool.write_bytes(b"MZ")
        empty = tmp_path / "empty.txt"
        empty.write_bytes(b"")
        page.locator("input[type=file]").set_input_files([str(image), str(tool), str(empty)])
        preview = page.get_by_role("img", name=text["preview"])
        expect(preview).to_be_visible()
        assert preview.evaluate("img => img.naturalWidth") == 1
        alert = page.get_by_role("alert").filter(has_text="ÆHub")
        expect(alert).to_contain_text(text["type"])
        expect(alert).to_contain_text(text["empty"])

        # Dragged onto the conversation: the dock shows where they go.
        result = page.evaluate(DROP, [[["notes.md", 120], ["huge.pdf", 6 * 1024 * 1024]], "main, body"])
        assert result["entered"] and result["over"] and result["dropped"], result
        assert text["drop"] in result["hint"], result["hint"]
        expect(page.get_by_text(text["drop"])).to_have_count(0)
        expect(page.get_by_text("notes.md", exact=True)).to_be_visible()
        expect(page.get_by_role("alert").filter(has_text="huge.pdf")).to_contain_text(text["size"])
        # A refusal shows above the field where the text is typed.
        refusal, field = (page.get_by_role("alert").filter(has_text="huge.pdf").bounding_box(), command.bounding_box())
        assert refusal["y"] + refusal["height"] <= field["y"], (refusal, field)

        # A short paste stays typed; a long one becomes a file.
        assert page.evaluate(PASTE, ["input[autocomplete=off]:not([type])", "ciao"]) is False
        long_text = "2026-12-14 12:00:00 INFO a line of the log\n" * 120
        selector = f"input[aria-label='{text['command']}']"
        assert page.evaluate(PASTE, [selector, long_text]) is True
        expect(page.get_by_text("pasted-text.txt", exact=True)).to_be_visible()
        expect(page.get_by_text(text["pasted"])).to_be_visible()

        # The attached files, their refusals and the paste note sit above the
        # field where the text is typed, all inside the window.
        field = command.bounding_box()
        for shown in (page.get_by_role("list", name=text["strip"]), page.get_by_text(text["pasted"])):
            box = shown.bounding_box()
            assert box is not None and box["y"] >= 0, box
            assert box["y"] + box["height"] <= field["y"], (box, field)

        # Nothing overflows the phone's width.
        overflow = page.evaluate("() => document.documentElement.scrollWidth - innerWidth")
        assert overflow <= 0, f"{overflow} px wider than the window at {width} px"

        command.fill("Look at these")
        page.get_by_role("button", name=text["send"]).click()
        harness.wait_for(lambda: asks or None, 10, "the command to be sent")
        body = asks[0]
        for name in (b"pixel.png", b"notes.md", b"pasted-text.txt"):
            assert b'filename="' + name + b'"' in body, name
        for name in (b"setup.exe", b"empty.txt", b"huge.pdf"):
            assert name not in body, name
        assert long_text.encode() in body
        # The dock is empty again for the next command.
        expect(page.get_by_text("pasted-text.txt", exact=True)).to_have_count(0)
    finally:
        context.close()


# THE SHELL: DROPS GO TO THE PAGE, NOT TO THE WINDOW


def test_the_shell_hands_drops_to_the_page():
    main = (SHELL / "main.rs").read_text(encoding="utf-8")
    builder = main[main.index('WebviewWindowBuilder::new(app, "main"') :]
    builder = builder[: builder.index(".on_navigation(")]
    assert re.search(r"\.disable_drag_drop_handler\(\)", builder), (
        "with Tauri's handler on, WebView2 never gives the page a drop"
    )


GUARD_PAGE = """<!doctype html>
<html><body>
  <p id="text">ÆHub</p>
  <div id="zone">zone</div>
  <script>
    // A script-made DataTransfer keeps no dropEffect outside a real drag:
    // the writes are recorded instead, the page's and the guard's.
    window.effects = [];
    const native = Object.getOwnPropertyDescriptor(DataTransfer.prototype, "dropEffect");
    Object.defineProperty(DataTransfer.prototype, "dropEffect", {
      get() { return window.effects.length ? window.effects[window.effects.length - 1] : native.get.call(this); },
      set(value) { window.effects.push(value); native.set.call(this, value); },
    });
    document.getElementById("zone").addEventListener("dragover", (event) => {
      event.preventDefault();
      event.dataTransfer.dropEffect = "copy";
    });
  </script>
</body></html>
"""

DRAG = """
([target, kind]) => {
    window.effects = [];
    const transfer = new DataTransfer();
    if (kind === "file") transfer.items.add(new File(["x"], "a.txt"));
    else transfer.setData("text/plain", "words");
    const fire = (type) => {
        const event = new DragEvent(type, { bubbles: true, cancelable: true, dataTransfer: transfer });
        document.getElementById(target).dispatchEvent(event);
        return { prevented: event.defaultPrevented, effect: transfer.dropEffect };
    };
    return { over: fire("dragover"), drop: fire("drop") };
}
"""


def test_a_file_dropped_where_the_page_takes_none_is_not_opened(browser):
    script = (SHELL / "no_browser_menu.js").read_text(encoding="utf-8")
    context = browser.new_context()
    context.add_init_script(script)
    context.add_init_script(harness.AGENT_ON)
    page = context.new_page()
    try:
        page.route(f"{ORIGIN}/", lambda route: route.fulfill(status=200, content_type="text/html", body=GUARD_PAGE))
        page.goto(f"{ORIGIN}/")
        # Plain text takes no file: refused, so the window does not open it.
        nowhere = page.evaluate(DRAG, ["text", "file"])
        assert nowhere["over"] == {"prevented": True, "effect": "none"}, nowhere
        assert nowhere["drop"]["prevented"] is True, nowhere
        # The page's own drop zone keeps what it decided.
        zone = page.evaluate(DRAG, ["zone", "file"])
        assert zone["over"] == {"prevented": True, "effect": "copy"}, zone
        # A drag of text (moving words between fields) is left alone.
        words = page.evaluate(DRAG, ["text", "text"])
        assert words["over"]["prevented"] is False and words["drop"]["prevented"] is False, words
        assert page.url == f"{ORIGIN}/"
    finally:
        context.close()


# THE REAL ENGINE: A LARGE FILE GOES UP WITH ITS PROGRESS


@harness.requires_engine()
@harness.requires_browser()
def test_a_large_attachment_shows_its_upload_and_reaches_the_model(browser, tmp_path):
    from playwright.sync_api import expect

    marker = "AEHUB-UPLOAD-MARKER-4b1d"
    big = tmp_path / "report.txt"
    # About 1.5 MB: past the 512 KB from which the dock shows the upload.
    big.write_text(marker + "\n" + ("All systems nominal on line.\n" * 52_000), encoding="utf-8")

    with harness.FakeModelServer() as model:
        engine = harness.Engine(tmp_path, model, harness.EXPORT)
        engine.start()
        try:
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
                expect(page.get_by_role("textbox", name="Command")).to_be_editable(timeout=30_000)

                # A slow line, so the upload lasts long enough to be seen.
                cdp = context.new_cdp_session(page)
                cdp.send("Network.enable")
                cdp.send(
                    "Network.emulateNetworkConditions",
                    {"offline": False, "latency": 20, "downloadThroughput": -1, "uploadThroughput": 400_000},
                )

                page.locator("input[type=file]").set_input_files(str(big))
                expect(page.get_by_text("report.txt", exact=True)).to_be_visible()
                page.get_by_role("textbox", name="Command").fill("What is the first line of the report?")
                page.get_by_role("button", name="SEND").click()

                bar = page.get_by_role("progressbar")
                expect(bar).to_be_visible(timeout=5_000)
                expect(page.get_by_text(re.compile(r"Uploading the attachments: \d+%"))).to_be_visible()
                expect(bar).to_have_count(0, timeout=60_000)
                cdp.send(
                    "Network.emulateNetworkConditions",
                    {"offline": False, "latency": 0, "downloadThroughput": -1, "uploadThroughput": -1},
                )

                harness.wait_for(
                    lambda: any(marker in json.dumps(request) for request in model.requests) or None,
                    60,
                    "the model to read the attachment",
                )
            finally:
                context.close()
        finally:
            engine.close()

    harness.wait_for(lambda: not harness.pg_ctl_status(engine.data_dir) or None, 60, "Postgres to stop")
