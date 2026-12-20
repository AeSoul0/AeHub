"""
@file tests/support/desktop_browser.py
@description Start the same Chromium for desktop tests with or without a running engine.
"""

import json
import os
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


def launch_page(
    playwright: Any,
    language: str,
    size: tuple[int, int],
    errors: list[str],
    *,
    dialogs: list[str] | None = None,
    init_script: str = "",
    set_language: bool = True,
) -> tuple[Any, Any, Any]:
    """Start an isolated browser, apply preferences before navigation and collect page failures."""
    browser = launch_chromium(playwright)
    context = localized_context(browser, language, size, set_language=set_language)
    if init_script:
        context.add_init_script(init_script)
    page = context.new_page()
    page.on("pageerror", lambda error: errors.append(str(error)))
    if dialogs is not None:
        page.on("dialog", lambda dialog: (dialogs.append(dialog.message), dialog.dismiss()))
    return browser, context, page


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
