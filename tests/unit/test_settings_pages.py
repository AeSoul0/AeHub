"""
@file tests/unit/test_settings_pages.py
@description Z3: every setting of the backend is changed from the page it
belongs to, and the backend's validation error appears beside its field.

The test reads the frontend's pages and components (not lib/, where the
labels live). A setting is covered when:
- SettingsForm draws it on the Settings page: settingsSections.ts names
  its section, or it belongs to one of the page's groups (PAGE_GROUPS),
  whose unnamed settings show under Advanced → Other (roadmap point 14);
  and SettingsForm shows `errors[field.name]` beside each field; or
- a page or component names it, and shows its error beside the field:
  `<FieldError ... name="X" />`, `errors.X` or `errors["X"]`.
"""

from __future__ import annotations

import re
from pathlib import Path

from app.core.runtime_config import SPECS

REPO = Path(__file__).resolve().parents[2]
SOURCES = REPO / "frontend" / "src"
PAGES = [SOURCES / "app", SOURCES / "components"]
SETTINGS_PAGE = SOURCES / "app" / "control-plane" / "settings" / "page.tsx"
SETTINGS_FORM = SOURCES / "components" / "control-plane" / "SettingsForm.tsx"
SECTIONS = SOURCES / "components" / "control-plane" / "settingsSections.ts"


def _text() -> str:
    return "\n".join(
        path.read_text(encoding="utf-8")
        for folder in PAGES
        for path in folder.rglob("*")
        if path.suffix in (".ts", ".tsx")
    )


def _whole_groups() -> set:
    """The groups whose every setting the Settings page shows (PAGE_GROUPS)."""
    found = re.search(r"PAGE_GROUPS[^=]*=\s*\[([^\]]*)\]", SECTIONS.read_text(encoding="utf-8"))
    assert found, "PAGE_GROUPS is not in settingsSections.ts"
    return set(re.findall(r'"(\w+)"', found.group(1)))


def _picked() -> set:
    """The settings settingsSections.ts places in a section of the page."""
    assert "settingsSections" in SETTINGS_PAGE.read_text(encoding="utf-8")
    return set(re.findall(r'"((?:AEHUB|OPENAI)_[A-Z_]+)"', SECTIONS.read_text(encoding="utf-8")))


def _error_beside(name: str, text: str) -> bool:
    return bool(re.search(r"""<FieldError[^>]*name="%s"|errors\.%s\b|errors\["%s"\]""" % (name, name, name), text))


def test_settings_form_shows_the_error_beside_each_field():
    assert "errors[field.name]" in SETTINGS_FORM.read_text(encoding="utf-8")


def test_every_setting_has_a_field_with_its_error_beside_it():
    text = _text()
    whole = _whole_groups()
    picked = _picked()
    assert {"limits", "engine", "prices"} <= whole
    assert {"OPENAI_MODEL", "AEHUB_MODEL_ROLES"} <= picked
    missing = []
    without_error = []

    for spec in SPECS:
        if spec.group in whole or spec.name in picked:
            continue
        if not re.search(r"\b%s\b" % spec.name, text):
            missing.append(spec.name)
        elif not _error_beside(spec.name, text):
            without_error.append(spec.name)

    assert not missing, f"Settings no page can change: {missing}"
    assert not without_error, f"Settings whose backend error is not shown beside the field: {without_error}"
