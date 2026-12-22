"""
@file tests/desktop/test_desktop_release_notes_current.py
@description The version the desktop app is built as has its own release notes,
and the update dialog on Windows and Linux shows them whole and as plain text.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from script_loader import ROOT, release_manifest

CONF = ROOT / "desktop" / "src-tauri" / "tauri.conf.json"
RELEASES = ROOT / "docs" / "releases"


def _version() -> str:
    return json.loads(CONF.read_text(encoding="utf-8"))["version"]


def _key(version: str) -> tuple[int, ...]:
    return tuple(int(part) for part in version.split("."))


def _notes() -> Path:
    return RELEASES / f"{_version()}.md"


def test_the_app_version_is_a_release_version():
    assert re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", _version())


def test_the_app_version_has_its_notes():
    assert _notes().is_file(), f"docs/releases/{_version()}.md is missing: the update dialog would show no notes"


def test_the_app_version_is_the_newest_with_notes():
    versions = [p.stem for p in RELEASES.glob("*.md") if re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", p.stem)]
    assert max(versions, key=_key) == _version()


def test_the_notes_read_the_same_on_windows_and_linux():
    raw = _notes().read_bytes()
    # A Windows editor could add a byte order mark: the title would not be a heading.
    assert not raw.startswith(b"\xef\xbb\xbf")
    text = raw.decode("utf-8")
    # A Windows checkout may turn LF into CRLF (core.autocrlf): the notes stay the same.
    assert text.splitlines()[0] == f"# ÆHub {_version()}"
    module = release_manifest()
    lf = text.replace("\r\n", "\n")
    assert module.plain_notes(text) == module.plain_notes(lf)
    assert module.plain_notes(lf.replace("\n", "\r\n")) == module.plain_notes(lf)
    assert "\r" not in module.plain_notes(text)


def test_the_dialog_shows_every_point_as_plain_text():
    module = release_manifest()
    notes = module.plain_notes(_notes().read_text(encoding="utf-8"))
    points = notes.splitlines()
    assert points, "no bullet points: the dialog would show the bare title"
    # The dialog may cut the list, but never inside "What's new".
    new = _notes().read_text(encoding="utf-8").split("## What's new", 1)[1].split("\n## ", 1)[0]
    shown = [p for p in points if p != "…"]
    assert len(shown) >= len(re.findall(r"^[*+-] ", new, flags=re.M))
    assert len(notes) <= module.NOTES_CHARS + 2
    for point in points:
        assert point.startswith("• ") or point == "…"
        assert "**" not in point and "`" not in point and "](" not in point
        assert not re.search(r"\(#\d+", point)


def test_the_manifest_of_this_version_carries_its_notes(tmp_path):
    version = _version()
    windows = tmp_path / "windows"
    linux = tmp_path / "linux"
    windows.mkdir()
    linux.mkdir()
    (windows / f"AEHub_{version}_x64-setup.exe").write_bytes(b"MZ")
    (windows / f"AEHub_{version}_x64-setup.exe.sig").write_text("d2luZG93cw==\n", encoding="utf-8")
    (linux / f"AEHub-{version}-1.x86_64.rpm").touch()
    (linux / f"AEHub-{version}-1.x86_64.rpm.sig").write_text("ZmVkb3Jh", encoding="utf-8")
    (linux / f"AEHub_{version}_amd64.deb").touch()
    (linux / f"AEHub_{version}_amd64.deb.sig").write_text("dWJ1bnR1", encoding="utf-8")

    manifest = release_manifest().manifest(f"v{version}", windows, linux, notes=_notes())

    assert manifest["version"] == version
    assert set(manifest["platforms"]) == {"windows-x86_64", "linux-x86_64-rpm", "linux-x86_64-deb"}
    assert manifest["notes"].startswith("• ") and manifest["notes"] != f"ÆHub v{version}"
