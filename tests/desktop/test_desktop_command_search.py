"""
@file tests/desktop/test_desktop_command_search.py
@description 1.1.0's command search and the Nucleo's file picker at their
edges, on the system the desktop app runs on (Windows and Linux).

Command search (#286): an app is found by what its menu entry says about it,
but a task that only starts like a command stays a task:

- "Run echo hello in the sandbox shell." reached the engine before #286. The
  metadata search then found "shell" in the terminals' descriptions and
  asked "UXTerm, XTerm or Vim?", so the command never ran (the desktop
  suites timed out waiting for its approval). Long phrases skip that search;
- a short description still finds the app ("telegram" finds Materialgram);
- the same on Windows Start menu shortcuts, whose only metadata is their
  folder.

File picker (#286), where Windows and Linux differ:

- a link inside an allowed folder that points outside it is neither listed
  nor read;
- names with spaces, accents and an upper-case extension are listed;
- the size is the file's bytes on disk, CRLF line ends included;
- AppData and hidden folders are not listed, in any letter case.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))
from app.agents.command.attachments import read_attachments
from app.api import documents as documents_api
from app.core.security import Principal, RoleEnum, resolve_principal
from app.instant import installed_apps
from app.instant.installed_apps import InstalledApp, scan
from app.instant.matcher import match

OWNER = Principal(id="owner", role=RoleEnum.ADMIN, workspace_id="workspace-desktop-search")

# COMMAND SEARCH


def _linux_menus(folder: Path) -> list[Path]:
    folder.mkdir(parents=True, exist_ok=True)
    entries = {
        "xterm.desktop": "Name=XTerm\nGenericName=Terminal\nComment=standard terminal emulator for the X window system, a shell",
        "uxterm.desktop": "Name=UXTerm\nGenericName=Terminal\nComment=xterm wrapper for Unicode, a shell",
        "vim.desktop": "Name=Vim\nGenericName=Text Editor\nComment=Edit text files in a terminal shell",
        "materialgram.desktop": "Name=Materialgram\nGenericName=Telegram client\nComment=Telegram Desktop fork\nKeywords=telegram;chat;messages;",
    }
    for file, body in entries.items():
        (folder / file).write_text(f"[Desktop Entry]\nType=Application\nExec=x\n{body}\n", encoding="utf-8")
    return [folder]


def _windows_menus(folder: Path) -> list[Path]:
    for name in (
        "Windows Terminal/Windows Terminal.lnk",
        "PowerShell/PowerShell 7.lnk",
        "Telegram Desktop/Telegram.lnk",
    ):
        shortcut = folder / name
        shortcut.parent.mkdir(parents=True, exist_ok=True)
        shortcut.write_bytes(b"")
    return [folder]


@pytest.fixture(params=["linux", "win32"])
def menu_apps(request, tmp_path, monkeypatch) -> list[InstalledApp]:
    menus = _linux_menus(tmp_path / "menus") if request.param == "linux" else _windows_menus(tmp_path / "Programs")
    apps = scan(menus, platform=request.param)
    assert apps, "the fake menus list some apps"
    monkeypatch.setattr(installed_apps, "installed", lambda path=None, fresh=False: apps)
    monkeypatch.setattr(installed_apps, "_last_rescan", 1e18)  # no rescan of this PC's real menus
    return apps


def _match(text: str):
    def name(words: str):
        found = installed_apps.resolve(words).app
        return found.name if found else None

    def choices(words: str):
        result = installed_apps.resolve(words)
        return [app.name for app in result.candidates] if result.ambiguous else ()

    return match(text, installed=name, installed_choices=choices)


@pytest.mark.parametrize(
    "task",
    [
        "Run echo hello in the sandbox shell.",
        "run the backend tests in a terminal shell please",
        "apri il terminale e lancia i test del backend",
        "apri la shell del sandbox con python dentro",
    ],
)
def test_a_task_that_starts_like_a_command_reaches_the_engine(menu_apps, task):
    assert _match(task) is None


def test_a_short_description_still_finds_the_app(menu_apps):
    command = _match("open telegram")

    assert command is not None and command.tool == "open_installed_app"
    assert command.arguments["app"] in {"Materialgram", "Telegram"}


# FILE PICKER


@pytest.fixture
def folder(tmp_path, monkeypatch) -> Path:
    root = tmp_path / "Zoë Rossi" / "Documenti di lavoro"
    root.mkdir(parents=True)
    monkeypatch.setenv("AEHUB_ALLOWED_DIRS", str(root))
    monkeypatch.setenv("AEHUB_AGENT_FOLDERS", "")
    return root.resolve()


def _browse(path: Path) -> dict:
    app = FastAPI()
    app.include_router(documents_api.router)
    app.dependency_overrides[resolve_principal] = lambda: OWNER
    response = TestClient(app).get("/api/documents/browse", params={"path": str(path)})
    assert response.status_code == 200, response.text
    return response.json()


def test_names_with_spaces_accents_and_upper_case_extensions_are_listed(folder):
    # Written as Windows Notepad writes it: CRLF, 2 bytes per line end.
    (folder / "Relazione Q4 — città.MD").write_bytes(b"# Q4\r\nTutto bene.\r\n")
    (folder / "Foto Ünïcode.PNG").write_bytes(b"\x89PNG\r\n\x1a\n")

    view = _browse(folder)

    assert [(entry["name"], entry["size"]) for entry in view["files"]] == [
        ("Foto Ünïcode.PNG", 8),
        ("Relazione Q4 — città.MD", 19),
    ]


async def test_a_picked_file_with_crlf_and_accents_is_read(folder):
    (folder / "Relazione città.md").write_bytes(b"# Q4\r\nTutto bene.\r\n")

    attachments = await read_attachments([], (), OWNER, [str(folder / "Relazione città.md")])

    assert "Tutto bene." in attachments[0]["text"]


@pytest.mark.parametrize("name", ["AppData", "appdata", "APPDATA", ".config", ".ssh"])
def test_settings_folders_are_not_listed_in_any_case(folder, name):
    (folder / name).mkdir()
    (folder / "Progetti").mkdir()

    assert [entry["name"] for entry in _browse(folder)["folders"]] == ["Progetti"]


def _link_or_skip(link: Path, target: Path) -> None:
    try:
        os.symlink(target, link, target_is_directory=target.is_dir())
    except (OSError, NotImplementedError) as exc:
        # Windows without Developer Mode may not create links.
        pytest.skip(f"this system does not let the test create a link: {exc}")


async def test_a_link_out_of_the_allowed_folder_is_neither_listed_nor_read(folder, tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret.md").write_text("not yours", encoding="utf-8")
    _link_or_skip(folder / "secret.md", outside / "secret.md")
    _link_or_skip(folder / "Elsewhere", outside)

    view = _browse(folder)

    assert view["files"] == [] and view["folders"] == []
    with pytest.raises(HTTPException) as error:
        await read_attachments([], (), OWNER, [str(folder / "secret.md")])
    assert error.value.status_code == 403
