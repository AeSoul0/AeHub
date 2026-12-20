"""
@file tests/agent_engine/test_pc_tools_processes.py
@description Z8 (ADR-075): the PC tools (screen, volume, apps, folders) with
real processes. The program each one starts is replaced by a fake one
(tests/fixtures/fake_program.py) that records the arguments it received, so
the command line is built and passed by the operating system for real: on
windows-latest in the CI, the Windows quoting of PowerShell scripts, paths
with spaces and apostrophes, a failing program, one that never answers, one
that is not installed, and an app started detached.
"""

from __future__ import annotations

import asyncio
import json
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any, Dict, List

import pytest

from app.instant import apps
from app.skills import system_skill

FAKE = Path(__file__).resolve().parents[1] / "fixtures" / "fake_program.py"
REAL_RUN = subprocess.run


@pytest.fixture
def fake(tmp_path, monkeypatch):
    log = tmp_path / "calls.jsonl"
    monkeypatch.setenv("FAKE_PROGRAM_LOG", str(log))

    def run(command: List[str], **kwargs: Any):
        # The tool's command, as arguments of the fake program: a real process.
        kwargs["timeout"] = min(kwargs.get("timeout", 15), 3)
        return REAL_RUN([sys.executable, str(FAKE), *command], **kwargs)

    monkeypatch.setattr(system_skill.subprocess, "run", run)

    def calls() -> List[Dict[str, Any]]:
        if not log.exists():
            return []
        return [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]

    return calls


@pytest.fixture
def working_folder(tmp_path, monkeypatch):
    # An apostrophe and spaces: PowerShell quoting and the Windows command line.
    folder = tmp_path / "Documenti di Sam's PC"
    folder.mkdir()
    monkeypatch.setenv("AEHUB_ALLOWED_DIRS", str(folder))
    return folder


def test_the_windows_commands_reach_the_program_exactly(fake, working_folder, monkeypatch):
    monkeypatch.setattr(system_skill.sys, "platform", "win32")

    assert asyncio.run(system_skill.media_control("volume_up")) == "Volume up."
    assert asyncio.run(system_skill.lock_screen()) == "Screen locked."
    saved = asyncio.run(system_skill.take_screenshot())

    volume, lock, screenshot = fake()
    assert volume["argv"][:4] == ["powershell", "-NoProfile", "-NonInteractive", "-Command"]
    assert "$shell = New-Object -ComObject WScript.Shell;" in volume["argv"][4] and "[char]175" in volume["argv"][4]
    assert lock["argv"] == ["rundll32.exe", "user32.dll,LockWorkStation"]
    # The path with its apostrophe doubled inside the script, intact.
    assert "Sam''s PC" in screenshot["argv"][4]
    path = Path(saved.removeprefix("Screenshot saved: "))
    assert path.parent == working_folder and path.read_bytes().startswith(b"\x89PNG")


def test_a_failing_program_says_why(fake, monkeypatch):
    monkeypatch.setattr(system_skill.sys, "platform", "win32")
    monkeypatch.setenv("FAKE_PROGRAM_MODE", "fail")

    with pytest.raises(system_skill.SystemCommandError, match="failed: Access is denied."):
        asyncio.run(system_skill.lock_screen())


def test_a_program_that_never_answers_is_stopped(fake, monkeypatch):
    monkeypatch.setattr(system_skill.sys, "platform", "win32")
    monkeypatch.setenv("FAKE_PROGRAM_MODE", "hang")

    started = time.monotonic()
    with pytest.raises(system_skill.SystemCommandError, match="did not answer"):
        asyncio.run(system_skill.lock_screen())
    assert time.monotonic() - started < 30


def test_a_program_that_is_not_installed_says_so():
    with pytest.raises(system_skill.SystemCommandError, match="is not installed"):
        system_skill._run(["aehub-no-such-program-z8"])


def test_a_screenshot_the_program_did_not_save_is_an_error(tmp_path, working_folder, monkeypatch):
    monkeypatch.setattr(system_skill.sys, "platform", "win32")
    monkeypatch.setenv("FAKE_PROGRAM_LOG", str(tmp_path / "calls.jsonl"))
    # The program runs and succeeds, but writes nothing.
    monkeypatch.setattr(
        system_skill.subprocess, "run", lambda command, **kwargs: REAL_RUN([sys.executable, "-c", "pass"], **kwargs)
    )

    with pytest.raises(system_skill.SystemCommandError, match="was not saved"):
        asyncio.run(system_skill.take_screenshot())


def test_an_app_starts_detached_with_its_arguments(tmp_path, monkeypatch):
    log = tmp_path / "app.jsonl"
    monkeypatch.setenv("FAKE_PROGRAM_LOG", str(log))
    monkeypatch.setattr(apps, "in_container", lambda: False)
    document = str(tmp_path / "a folder" / "notes.txt")

    started = time.monotonic()
    apps.launch([sys.executable, str(FAKE), "--open", document])
    # launch returns at once: the app runs on its own.
    assert time.monotonic() - started < 5

    deadline = time.monotonic() + 20
    while not log.exists() and time.monotonic() < deadline:
        time.sleep(0.05)
    [call] = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]
    assert call["argv"] == ["--open", document]

    # Z10: once the app closes it is reaped, not left as a zombie process.
    def reapers():
        return [thread for thread in threading.enumerate() if thread.name == "aehub-app-reaper"]

    while reapers() and time.monotonic() < deadline:
        time.sleep(0.05)
    assert reapers() == []


def test_an_app_that_is_not_there_is_named(monkeypatch):
    monkeypatch.setattr(apps, "in_container", lambda: False)

    with pytest.raises(apps.LaunchError, match="'aehub-no-such-app-z8' was not found"):
        apps.launch(["aehub-no-such-app-z8"])


def test_a_known_folder_opens_with_the_system_opener(tmp_path, monkeypatch):
    monkeypatch.setattr(apps, "in_container", lambda: False)
    monkeypatch.setattr(apps.Path, "home", lambda: tmp_path)
    # The folders Windows or xdg-user-dirs report: tests/desktop/test_desktop_open_commands.py.
    monkeypatch.setattr(apps, "_windows_known_folder", lambda key: None)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "no-config"))
    (tmp_path / "Downloads").mkdir()
    opened: List[str] = []

    if sys.platform == "win32":
        monkeypatch.setattr(apps.os, "startfile", opened.append, raising=False)
    else:
        monkeypatch.setattr(apps, "_opener", lambda: ["opener"])
        monkeypatch.setattr(apps, "_detached", lambda command: opened.append(command[-1]))

    assert apps.open_folder("scaricati") == tmp_path / "Downloads"
    assert opened == [str(tmp_path / "Downloads")]
    with pytest.raises(apps.LaunchError, match="does not exist"):
        apps.open_folder("musica")
