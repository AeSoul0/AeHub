"""
@file tests/desktop/conftest.py
@description Module-scoped Chromium fixtures for the desktop shell and exported app.
"""

import os
from typing import Any, Iterator

import pytest
from desktop_browser import launch_chromium
from desktop_export import EXPORT

REQUIRED = os.getenv("AEHUB_BROWSER_SMOKE") == "1"


def _browser(*, require_export: bool) -> Iterator[Any]:
    if require_export and not (EXPORT / "index.html").is_file():
        if REQUIRED:
            pytest.fail("The static export (frontend/out) is missing")
        pytest.skip("The static export (frontend/out) is not built")
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        if REQUIRED:
            raise
        pytest.skip("Playwright is not installed")
    with sync_playwright() as playwright:
        try:
            chromium = launch_chromium(playwright)
        except Exception as error:
            if REQUIRED:
                raise
            pytest.skip(f"Playwright's Chromium is not installed: {error}")
        yield chromium
        chromium.close()


@pytest.fixture(scope="module")
def browser() -> Iterator[Any]:
    yield from _browser(require_export=True)


@pytest.fixture(scope="module")
def shell_browser() -> Iterator[Any]:
    yield from _browser(require_export=False)
