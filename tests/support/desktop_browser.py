"""
@file tests/support/desktop_browser.py
@description Start the same Chromium for desktop tests with or without a running engine.
"""

import json
import os
from collections.abc import Iterator
from contextlib import closing, contextmanager
from pathlib import Path
from typing import Any


def launch_chromium(playwright: Any) -> Any:
    try:
        return playwright.chromium.launch()
    except Exception:
        fixed = "/opt/pw-browsers/chromium"
        if os.path.exists(fixed):
            return playwright.chromium.launch(executable_path=fixed)
        raise


@contextmanager
def running_chromium() -> Iterator[Any]:
    from playwright.sync_api import sync_playwright

    with sync_playwright() as playwright, closing(launch_chromium(playwright)) as browser:
        yield browser


@contextmanager
def browser_session(init_script: str, **options: Any) -> Iterator[tuple[Any, Any, Any]]:
    """Open one page with the sidecar's initialization script and the requested browser settings."""
    with running_chromium() as browser, closing(browser.new_context(**options)) as context:
        context.add_init_script(init_script)
        yield browser, context, context.new_page()


def localized_context(browser: Any, language: str, size: tuple[int, int], *, set_language: bool = True) -> Any:
    """A fresh window can use the browser locale alone or also remember the app language."""
    context = browser.new_context(
        locale="it-IT" if language == "it" else "en-US", viewport={"width": size[0], "height": size[1]}
    )
    if set_language:
        context.add_init_script(
            f"try {{ localStorage.setItem('aehub.language', {json.dumps(language)}); }} catch (e) {{}}"
        )
    return context


@contextmanager
def browser_page(
    language: str,
    size: tuple[int, int],
    *,
    check_dialogs: bool = False,
    init_script: str = "",
    set_language: bool = True,
) -> Iterator[tuple[Any, Any]]:
    """Run one desktop scenario in a fresh browser and check page failures after teardown."""
    errors: list[str] = []
    dialogs: list[str] = []
    with running_chromium() as browser:
        with closing(localized_context(browser, language, size, set_language=set_language)) as context:
            if init_script:
                context.add_init_script(init_script)
            page = context.new_page()
            page.on("pageerror", lambda error: errors.append(str(error)))
            if check_dialogs:
                page.on("dialog", lambda dialog: (dialogs.append(dialog.message), dialog.dismiss()))
            # Settings suggests public models even without a key. These scenarios use local models.
            page.route(
                "**/api/settings/provider-models/openrouter",
                lambda route: route.fulfill(json={"provider": "openrouter", "models": []}),
            )
            yield context, page

    assert errors == []
    assert dialogs == []


def screenshot(target: Any, name: str, *, static_header: Any = None, **options: Any) -> None:
    folder = os.environ.get("AEHUB_SCREENSHOTS")
    if not folder:
        return
    path = Path(folder)
    path.mkdir(parents=True, exist_ok=True)
    if static_header is not None:
        # Keep the sticky header from covering an element in the picture.
        static_header.add_style_tag(content="header { position: static !important; }")
    target.screenshot(path=str(path / name), **options)
