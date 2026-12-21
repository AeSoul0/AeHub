"""
@file tests/desktop/test_desktop_close_commands.py
@description "chiudi <app>" (ADR-116): closing an app like a terminal, on the
system the app runs on (Windows and Linux), always after a confirmation.

Where that goes wrong:

- an app closed at once by a sentence that only looked like the command:
  "chiudi Spotify" asks first and waits for "sì"; "no" or any other
  sentence leaves it open; the "sì" of another conversation does nothing;
- unsaved work lost: the close is the window's X (taskkill without /F on
  Windows, SIGTERM elsewhere); only "/chiudi -f" kills, and it goes to the
  engine, whose HIGH-risk tool needs the approval card;
- the wrong process closed: another user's, ÆHub's own engine or the
  process that launched it, or the system's shell (explorer, gnome-shell),
  even when that is the name asked;
- a name that is not running ("chiudi la porta", "chiudi la finestra") is
  not answered by the command: it goes to the engine;
- the program's name differs from the app's: "Spotify.exe", the program in
  AEHUB_APPS, the program a .desktop entry's Exec line starts (not the
  flatpak or env launcher in front of it);
- in a container nothing is closed.

Needs no PostgreSQL and no model: the processes and the Gateway are fakes.
"""

from __future__ import annotations

import asyncio
import subprocess
from types import SimpleNamespace
from typing import Any, Dict, List

import psutil
import pytest

from app.commands.parser import parse
from app.instant import apps as apps_module
from app.instant import installed_apps, processes, runner, slash
from app.instant.installed_apps import InstalledApp
from app.instant.matcher import match
from app.skills import apps_skill

ME = "renée"
OWNER = SimpleNamespace(id="owner-close", workspace_id="workspace-close")


class _Process:
    def __init__(self, pid: int, name: str, user: str = ME, refuse: bool = False) -> None:
        self.pid = pid
        self.info = {"pid": pid, "name": name, "username": user}
        self.refuse = refuse
        self.done: List[str] = []

    def terminate(self) -> None:
        if self.refuse:
            raise psutil.AccessDenied(self.pid)
        self.done.append("terminate")

    def kill(self) -> None:
        if self.refuse:
            raise psutil.AccessDenied(self.pid)
        self.done.append("kill")


@pytest.fixture
def running(monkeypatch) -> Dict[str, _Process]:
    table = {
        "spotify": _Process(101, "Spotify.exe"),
        "spotify_helper": _Process(102, "Spotify.exe"),
        "gimp": _Process(103, "gimp-2.10"),
        "other_user": _Process(104, "Spotify.exe", user="marco"),
        "engine": _Process(105, "aehub"),
        "launcher": _Process(106, "Spotify.exe"),  # the process that started ÆHub
        "shell": _Process(107, "explorer.exe"),
        "gnome": _Process(108, "gnome-shell"),
        "stuck": _Process(109, "stuck", refuse=True),
    }
    monkeypatch.setattr(processes.psutil, "process_iter", lambda attrs=None: list(table.values()))
    monkeypatch.setattr(processes, "_current_user", lambda: ME)
    monkeypatch.setattr(processes, "_protected_pids", lambda: {105, 106})
    return table


@pytest.fixture
def no_menus(monkeypatch):
    monkeypatch.setattr(installed_apps, "find", lambda name, path=None: None)
    monkeypatch.setattr(apps_module, "configured_apps", lambda: {})


# FINDING THE PROCESSES


@pytest.mark.parametrize(
    "name, expected",
    [
        ("Spotify.exe", "spotify"),
        ("gnome-shell", "gnomeshell"),
        ("Café.EXE", "cafe"),
        ("Visual Studio Code", "visualstudiocode"),
        ("x.AppImage", "x"),
    ],
)
def test_names_are_compared_without_case_accents_or_extension(name, expected):
    assert processes.key(name) == expected


def test_only_the_owners_own_processes_of_that_app(running):
    found = processes.find(["Spotify"])
    assert [process.pid for process in found] == [101, 102]


@pytest.mark.parametrize("asked", ["explorer", "Explorer.exe", "gnome-shell", "aehub", "python", "systemd", ""])
def test_the_system_and_aehub_are_never_found(running, asked):
    assert processes.find([asked]) == []


def test_the_program_names_of_an_app(monkeypatch, tmp_path):
    entry = tmp_path / "gimp.desktop"
    entry.write_text("[Desktop Entry]\nName=GIMP\nExec=/usr/bin/gimp-2.10 %U\n", encoding="utf-8")
    flatpak = tmp_path / "spotify.desktop"
    flatpak.write_text(
        "[Desktop Entry]\nName=Spotify\nExec=/usr/bin/flatpak run com.spotify.Client\n", encoding="utf-8"
    )
    menu = {"gimp": InstalledApp("GIMP", str(entry)), "spotify": InstalledApp("Spotify", str(flatpak))}
    monkeypatch.setattr(installed_apps, "find", lambda name, path=None: menu.get(name.lower()))
    monkeypatch.setattr(apps_module, "configured_apps", lambda: {"musica": ["C:/Program Files/Spotify/Spotify.exe"]})

    assert processes.names_for("gimp") == ("GIMP", ["gimp", "GIMP", "gimp-2.10"])
    assert processes.names_for("spotify") == ("Spotify", ["spotify", "Spotify"])  # not "flatpak"
    assert processes.names_for("musica") == ("musica", ["musica", "Spotify.exe"])
    assert processes.names_for("nothing") == ("nothing", ["nothing"])


# CLOSING


def test_linux_closes_with_sigterm_and_kills_only_when_forced(running, monkeypatch):
    monkeypatch.setattr(processes.sys, "platform", "linux")
    spotify = [running["spotify"], running["spotify_helper"]]
    assert processes.close(spotify) == 2
    assert running["spotify"].done == ["terminate"]
    assert processes.close([running["gimp"]], force=True) == 1
    assert running["gimp"].done == ["kill"]


def test_windows_closes_like_the_window_x(running, monkeypatch):
    calls: List[List[str]] = []

    def taskkill(command, **kwargs):
        assert "shell" not in kwargs and kwargs.get("timeout")
        calls.append(command)
        return subprocess.CompletedProcess(command, 0 if command[-1] == "101" else 128)

    monkeypatch.setattr(processes.sys, "platform", "win32")
    monkeypatch.setattr(processes.subprocess, "run", taskkill)
    assert processes.close([running["spotify"], running["spotify_helper"]]) == 1
    assert calls == [["taskkill", "/PID", "101"], ["taskkill", "/PID", "102"]]
    assert all("/F" not in call for call in calls)
    with pytest.raises(processes.CloseError):
        processes.close([running["spotify_helper"]])


def test_a_process_that_refuses_is_an_error(running, monkeypatch):
    monkeypatch.setattr(processes.sys, "platform", "linux")
    with pytest.raises(processes.CloseError):
        processes.close([running["stuck"]])
    assert processes.close([]) == 0


def test_the_tools_ask_first_and_the_forced_one_is_high(monkeypatch):
    from app.runtime.direct_tool import needs_approval

    monkeypatch.setattr(apps_skill, "in_container", lambda: False)
    monkeypatch.setattr(apps_skill, "configured_apps", lambda: {})
    tools = apps_skill.AppsSkill().get_tool_metadata()
    assert (tools["close_app"].risk_level.value, tools["close_app"].requires_approval) == ("medium", True)
    assert tools["force_close_app"].risk_level.value == "high"
    for name in ("close_app", "force_close_app"):
        assert needs_approval(
            SimpleNamespace(
                requires_approval=tools[name].requires_approval, risk_level=tools[name].risk_level.value.upper()
            )
        )
    assert {tool.__name__ for tool in apps_skill.AppsSkill().tools} >= {"close_app", "force_close_app"}
    monkeypatch.setattr(apps_skill, "in_container", lambda: True)
    assert apps_skill.AppsSkill().get_tool_metadata() == {}


def test_a_tool_answers_when_the_app_is_not_open(running, no_menus, monkeypatch):
    monkeypatch.setattr(processes.sys, "platform", "linux")
    assert asyncio.run(apps_skill.close_app("Telegram")) == "Telegram is not open."
    assert asyncio.run(apps_skill.force_close_app("gimp-2.10")) == "Force-closed gimp-2.10 (1 processes)."


# THE COMMAND: "chiudi Spotify", then "sì"


@pytest.mark.parametrize(
    "sentence, app, language",
    [
        ("chiudi Spotify", "Spotify", "it"),
        ("Aurora, chiudi l'app Spotify per favore", "spotify", "it"),
        ("esci da gimp", "gimp", "it"),
        ("close Spotify", "Spotify", "en"),
        ("quit the app GIMP", "GIMP", "en"),
    ],
)
def test_close_sentences_ask_to_confirm(sentence, app, language):
    command = match(sentence)
    assert command is not None
    assert (command.tool, command.arguments, command.language) == ("confirm_close_app", {"app": app}, language)


@pytest.mark.parametrize("sentence", ["chiudi -f spotify", "chiudi spotify e chrome", "chiudi", "close"])
def test_not_a_close_to_confirm(sentence):
    command = match(sentence)
    assert command is None or command.tool != "confirm_close_app"


def test_locking_a_door_is_still_a_lock():
    command = match("chiudi a chiave la porta", locks=[("front", "porta")])
    assert command is not None and command.tool == "home_lock"


@pytest.fixture
def gateway(monkeypatch, running, no_menus) -> List[Any]:
    """The instant path on a PC, with a Gateway that records what it runs and runs it."""
    import app.runtime.direct_tool as direct_tool

    monkeypatch.setattr(runner, "enabled", lambda: True)
    monkeypatch.setattr(runner, "in_container", lambda: False)
    monkeypatch.setattr(runner, "_home_devices", lambda: ([], []))
    monkeypatch.setattr(runner, "configured_apps", lambda: {})
    monkeypatch.setattr(runner, "interface_language", lambda: "it")
    monkeypatch.setattr(processes.sys, "platform", "linux")
    runner._CLARIFICATIONS.clear()
    ran: List[Any] = []

    def spec(name: str) -> Any:
        return SimpleNamespace(
            name=name, risk_level="MEDIUM", requires_approval=name == "close_app",
            model_copy=lambda update: SimpleNamespace(**{"name": name, "risk_level": "MEDIUM", **update}),
        )  # fmt: skip

    async def run_action(principal, spec_used, executor, arguments, **ids):
        ran.append((spec_used.name, spec_used.requires_approval, arguments))
        text = await executor(**arguments)
        return SimpleNamespace(success=True, error=None, audit_id="audit-1", output=text)

    monkeypatch.setattr(direct_tool, "tool_spec", spec)
    monkeypatch.setattr(direct_tool, "run_action", run_action)
    return ran


def _say(text: str, session: str = "session-a", explicit: bool = False) -> Any:
    return asyncio.run(runner.try_instant(text, OWNER, session, explicit=explicit))


def test_close_asks_then_yes_closes_like_the_window(gateway, running):
    asked = _say("chiudi Spotify")
    assert asked["tool"] == "confirm_close_app" and asked["text"].startswith("Chiudo Spotify? Rispondi sì")
    assert running["spotify"].done == [] and gateway == []

    done = _say("Sì")
    assert done["text"] == "Chiudo Spotify." and done["success"] is True
    assert gateway == [("close_app_confirmed", False, {"app": "Spotify"})]
    assert running["spotify"].done == ["terminate"] and running["spotify_helper"].done == ["terminate"]
    assert running["other_user"].done == [] and running["launcher"].done == []
    # The "sì" was used: another one closes nothing.
    assert _say("sì") is None


@pytest.mark.parametrize("answer", ["no", "No.", "annulla", "lascia stare", "cancel"])
def test_no_leaves_it_open(gateway, running, answer):
    _say("chiudi Spotify")
    assert _say(answer)["text"] == "Va bene, non chiudo Spotify."
    assert running["spotify"].done == [] and gateway == []


def test_another_sentence_or_another_conversation_closes_nothing(gateway, running):
    _say("chiudi Spotify")
    assert _say("sì", session="session-b") is None
    assert _say("che tempo fa?") is None
    assert _say("sì") is None
    assert running["spotify"].done == []


def test_what_is_not_running_goes_to_the_engine(gateway, running, monkeypatch):
    assert _say("chiudi la porta") is None
    assert _say("chiudi la finestra") is None
    assert _say("chiudi explorer") is None  # the system's shell is never found
    monkeypatch.setattr(runner, "in_container", lambda: True)
    assert _say("chiudi Spotify") is None
    assert gateway == []


# /chiudi


def _slash(line: str) -> Any:
    parsed = parse(line)
    assert parsed is not None
    return asyncio.run(slash.run(parsed, OWNER, "session-a"))


def test_force_close_goes_to_the_engine_with_its_approval(gateway, monkeypatch):
    monkeypatch.setattr(apps_module, "in_container", lambda: False)
    answer, prompt = _slash("/chiudi -f Spotify")
    assert answer is None and "force_close_app" in prompt and "Spotify" in prompt
    answer, prompt = _slash("/close -f")
    assert prompt is None and answer["tool"] == "slash_usage"
    assert gateway == []


def test_slash_close_asks_or_says_it_is_not_open(gateway, running, monkeypatch):
    monkeypatch.setattr(apps_module, "in_container", lambda: False)
    answer, _ = _slash("/close Spotify")
    assert answer["tool"] == "confirm_close_app" and answer["text"].startswith("Close Spotify?")
    answer, _ = _slash("/close Telegram")
    assert answer["text"] == "I don't see “Telegram” open."
    monkeypatch.setattr(apps_module, "in_container", lambda: True)
    answer, _ = _slash("/chiudi Spotify")
    assert answer["tool"] == "slash_computer"
