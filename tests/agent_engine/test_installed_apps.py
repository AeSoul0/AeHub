"""
@file tests/agent_engine/test_installed_apps.py
@description The apps installed on the computer, for the owner's "apri <app>" (ADR-093).

- found the way the system's menus find them: Start menu shortcuts on
  Windows, .desktop entries on Linux, without uninstallers and hidden ones;
- a name as it is said finds one app, or none when two would fit;
- the index is a small file, rebuilt when old or when a name is missing,
  at most once a minute;
- the matcher tries them last, after the owner's list and the folders;
- an instant command opens one through the Tool Gateway, audited, and the
  model's open_app still opens only the owner's list.
"""

from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path
from typing import List

import pytest

from app.agent_engine.command import EngineResult
from app.instant import apps as apps_module
from app.instant import installed_apps
from app.instant.installed_apps import InstalledApp, find, installed, open_installed, scan, spoken
from app.instant.matcher import match

# This machine's own menus, taken before the test fixture empties them.
_REAL_MENUS = installed_apps._windows_menus() if sys.platform == "win32" else installed_apps._linux_menus()


def _desktop(folder: Path, file: str, body: str) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / file
    path.write_text("[Desktop Entry]\n" + body, encoding="utf-8")
    return path


def _menus(tmp_path: Path) -> List[Path]:
    user, system = tmp_path / "user", tmp_path / "system"
    _desktop(user, "spotify.desktop", "Type=Application\nName=Spotify\nExec=spotify %U\n")
    _desktop(system, "spotify.desktop", "Type=Application\nName=Spotify\nExec=/usr/bin/spotify\n")
    _desktop(system, "code.desktop", "Type=Application\nName=Visual Studio Code\nExec=code\n")
    _desktop(system, "calc.desktop", "Type=Application\nName=Calcolatrice\nExec=gnome-calculator\n")
    _desktop(system, "hidden.desktop", "Type=Application\nName=Helper\nNoDisplay=true\n")
    _desktop(system, "gone.desktop", "Type=Application\nName=Gone\nHidden=true\n")
    _desktop(system, "link.desktop", "Type=Link\nName=A website\nURL=https://example.com\n")
    _desktop(system, "uninstall.desktop", "Type=Application\nName=Uninstall Foo\nExec=foo --remove\n")
    (system / "broken.desktop").write_text("not an ini file", encoding="utf-8")
    return [user, system]


def test_linux_apps_are_the_menu_entries(tmp_path):
    apps = scan(_menus(tmp_path), platform="linux")

    assert [app.name for app in apps] == ["Calcolatrice", "Spotify", "Visual Studio Code"]
    # The user's own entry wins over the system's.
    assert next(app for app in apps if app.name == "Spotify").target == str(tmp_path / "user" / "spotify.desktop")


def test_windows_apps_are_the_start_menu_shortcuts(tmp_path):
    programs = tmp_path / "Programs"
    (programs / "Spotify").mkdir(parents=True)
    for name in ("Spotify/Spotify.lnk", "Spotify/Uninstall Spotify.lnk", "Word.lnk", "Excel.lnk", "Readme.lnk"):
        (programs / name).write_bytes(b"")
    (programs / "notes.txt").write_text("", encoding="utf-8")

    assert [app.name for app in scan([programs], platform="win32")] == ["Excel", "Spotify", "Word"]


@pytest.mark.parametrize(
    ("said", "app"),
    [
        ("spotify", "Spotify"),
        ("Spotify!", "Spotify"),
        ("visual studio", "Visual Studio Code"),  # the start of one name
        ("code", "Visual Studio Code"),  # a whole word of one name
        ("calcolatrice", "Calcolatrice"),
        ("vis", None),  # not a whole word
        ("studio", None),  # two apps have it
        ("photoshop", None),
    ],
)
def test_a_name_as_said_finds_one_app_or_none(tmp_path, said, app):
    apps = scan(_menus(tmp_path), platform="linux") + [InstalledApp("Android Studio", "/x/android.desktop")]
    found = installed_apps._best(apps, spoken(said))
    assert (found.name if found else None) == app


def test_the_index_is_a_file_rebuilt_when_old_or_when_a_name_is_missing(tmp_path, monkeypatch):
    menus = _menus(tmp_path)
    monkeypatch.setattr(installed_apps, "_linux_menus", lambda: menus)
    monkeypatch.setattr(installed_apps.sys, "platform", "linux")
    index = tmp_path / "data" / "installed_apps.json"

    assert [app.name for app in installed(index)] == ["Calcolatrice", "Spotify", "Visual Studio Code"]
    saved = json.loads(index.read_text(encoding="utf-8"))
    assert [item["name"] for item in saved["apps"]] == ["Calcolatrice", "Spotify", "Visual Studio Code"]

    # A new app: the fresh index does not know it, a lookup scans again and finds it.
    _desktop(menus[1], "gimp.desktop", "Type=Application\nName=GIMP\nExec=gimp\n")
    assert [app.name for app in installed(index)] == ["Calcolatrice", "Spotify", "Visual Studio Code"]
    assert find("gimp", index).name == "GIMP"

    # Not more than once a minute: another unknown name does not scan again.
    _desktop(menus[1], "inkscape.desktop", "Type=Application\nName=Inkscape\nExec=inkscape\n")
    assert find("inkscape", index) is None

    # A day later the index is rebuilt anyway.
    old = time.time() - installed_apps.MAX_AGE_SECONDS - 60
    os.utime(index, (old, old))
    assert "Inkscape" in [app.name for app in installed(index)]


def test_a_broken_index_is_rebuilt_and_a_container_has_no_apps(tmp_path, monkeypatch):
    menus = _menus(tmp_path)
    monkeypatch.setattr(installed_apps, "_linux_menus", lambda: menus)
    monkeypatch.setattr(installed_apps.sys, "platform", "linux")
    index = tmp_path / "installed_apps.json"
    index.write_text("{not json", encoding="utf-8")

    assert len(installed(index)) == 3

    monkeypatch.setattr(installed_apps, "in_container", lambda: True)
    assert installed(index) == []
    with pytest.raises(installed_apps.LaunchError, match="container"):
        open_installed(InstalledApp("Spotify", str(index)))


def test_a_linux_app_is_launched_not_opened_as_a_file(tmp_path, monkeypatch):
    entry = _desktop(tmp_path, "spotify.desktop", "Type=Application\nName=Spotify\n")
    started: List[List[str]] = []
    monkeypatch.setattr(installed_apps, "in_container", lambda: False)
    monkeypatch.setattr(installed_apps.sys, "platform", "linux")
    monkeypatch.setattr(apps_module, "_detached", started.append)

    monkeypatch.setattr(apps_module.shutil, "which", lambda name: f"/usr/bin/{name}")
    open_installed(InstalledApp("Spotify", str(entry)))
    assert started[-1] == ["/usr/bin/gio", "launch", str(entry)]

    monkeypatch.setattr(
        apps_module.shutil, "which", lambda name: "/usr/bin/gtk-launch" if name == "gtk-launch" else None
    )
    open_installed(InstalledApp("Spotify", str(entry)))
    assert started[-1] == ["/usr/bin/gtk-launch", "spotify"]

    monkeypatch.setattr(apps_module.shutil, "which", lambda name: None)
    with pytest.raises(installed_apps.LaunchError, match="gio"):
        open_installed(InstalledApp("Spotify", str(entry)))

    with pytest.raises(installed_apps.LaunchError, match="no longer installed"):
        open_installed(InstalledApp("Gone", str(tmp_path / "gone.desktop")))

    # Added to the owner's list from SETTINGS, the same entry is launched too.
    monkeypatch.setattr(apps_module, "in_container", lambda: False)
    monkeypatch.setattr(apps_module.sys, "platform", "linux")
    monkeypatch.setattr(apps_module.shutil, "which", lambda name: f"/usr/bin/{name}")
    apps_module.launch([str(entry)])
    assert started[-1] == ["/usr/bin/gio", "launch", str(entry)]


# THE MATCHER


def test_installed_apps_are_tried_last_with_the_words_that_name_them():
    asked: List[str] = []

    def installed_name(words: str):
        asked.append(words)
        return {"spotify": "Spotify", "visual studio code": "Visual Studio Code"}.get(words)

    command = match("Apri l'app Spotify per favore", installed=installed_name)
    assert command is not None and command.tool == "open_installed_app"
    assert command.arguments == {"app": "Spotify"} and command.reply == "open_app" and command.language == "it"
    assert asked == ["spotify"]

    assert match("launch Visual Studio Code", installed=installed_name).arguments == {"app": "Visual Studio Code"}

    # The owner's own list and the folders come first; the lookup is not even made.
    asked.clear()
    assert match("apri spotify", apps=["spotify"], installed=installed_name).tool == "open_app"
    assert match("apri la cartella download", installed=installed_name).tool == "open_folder"
    assert asked == []

    # Unknown, two things at once, or not an opening verb: the engine.
    assert match("apri photoshop", installed=installed_name) is None
    assert match("apri spotify e poi word", installed=installed_name) is None
    assert match("accendi spotify", installed=installed_name) is None


# END TO END: THE OWNER'S COMMAND AND THE MODEL'S TOOL


def _desktop_engine(agent_infrastructure, tmp_path, monkeypatch, menus):
    """Use a local application menu and record launches without opening a program."""
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    from app.agents.command import respond, speech
    from app.skills.apps_skill import AppsSkill

    monkeypatch.setattr(apps_module, "in_container", lambda: False)
    monkeypatch.setattr(installed_apps, "in_container", lambda: False)
    monkeypatch.setattr("app.skills.apps_skill.in_container", lambda: False)
    monkeypatch.setattr("app.instant.runner.in_container", lambda: False)
    monkeypatch.setattr(installed_apps, "_linux_menus", lambda: menus)
    monkeypatch.setattr(installed_apps.sys, "platform", "linux")
    monkeypatch.setattr(installed_apps, "index_path", lambda: tmp_path / "index" / installed_apps.INDEX_FILE)
    opened: List[str] = []
    monkeypatch.setattr(installed_apps, "open_installed", lambda app: opened.append(app.name))

    registry = agent_infrastructure.use_skills(AppsSkill())
    monkeypatch.setattr("app.skills.registry.skill_registry", registry)
    engine = AsyncMock(return_value=EngineResult("From the engine."))
    monkeypatch.setattr(respond, "get_agent_engine", AsyncMock(return_value=SimpleNamespace(execute=engine)))
    monkeypatch.setattr(speech, "speak", AsyncMock(return_value=("", "")))
    return registry, engine, opened


def test_the_owners_command_opens_an_installed_app_and_the_model_cannot(
    agent_infrastructure, tmp_path, monkeypatch, db_session_factory
):
    import asyncio

    from app.agents import orchestrator
    from app.core.security import Principal, RoleEnum
    from app.domain.models.audit import AuditLog
    from app.skills.apps_skill import open_app

    owner = Principal(id="owner", role=RoleEnum.ADMIN, workspace_id="ws-installed")
    menus = _menus(tmp_path)
    monkeypatch.setattr(installed_apps, "_windows_menus", lambda: menus)
    registry, engine, opened = _desktop_engine(agent_infrastructure, tmp_path, monkeypatch, menus)

    reply = asyncio.run(orchestrator.generate_ai_response("apri la calcolatrice", "", "", owner.id, owner))

    assert reply["transcription"] == "Apro Calcolatrice."
    assert reply["instant"]["tool"] == "open_installed_app" and reply["instant"]["success"] is True
    assert opened == ["Calcolatrice"]
    engine.assert_not_awaited()
    with db_session_factory() as db:
        decisions = [entry.decision for entry in db.query(AuditLog).filter(AuditLog.tool_name == "open_installed_app")]
    assert "ALLOW" in decisions and "EXECUTING" in decisions

    # The model is never offered it, and its own tool opens only the owner's list.
    assert "open_installed_app" not in registry.get_registered_tool_names()
    assert "not in the user's app list" in asyncio.run(open_app("calcolatrice"))

    # Not installed: the engine takes the sentence, as before.
    assert (
        asyncio.run(orchestrator.generate_ai_response("apri photoshop", "", "", owner.id, owner))["transcription"]
        == "From the engine."
    )


def test_the_menus_of_this_very_system_are_read_quickly_and_whole(tmp_path):
    """
    On the system the tests run on (Windows or Linux in CI): its real Start
    menu or applications folders are scanned without an error, in a few
    seconds, and every app found has a name and an existing target. Nothing
    is opened.
    """
    started = time.monotonic()
    apps = scan(_REAL_MENUS)
    assert time.monotonic() - started < 10

    for app in apps:
        assert app.name.strip() and Path(app.target).is_file(), app
        assert not installed_apps._NOT_APPS.search(app.name)
    assert len({spoken(app.name) for app in apps}) == len(apps)


def test_desktop_metadata_finds_alternative_clients_like_materialgram(tmp_path, monkeypatch):
    user = tmp_path / "user"
    _desktop(
        user,
        "io.github.kukuruzka165.materialgram.desktop",
        "Type=Application\n"
        "Name=materialgram\n"
        "Comment=Unofficial Telegram Desktop with Material Design\n"
        "Keywords=tg;chat;im;messaging;telegram;materialgram;\n"
        "Categories=Chat;Network;InstantMessaging;\n",
    )
    _desktop(
        user, "com.spotify.Client.desktop", "Type=Application\nName=Spotify\nGenericName=Music Player\nExec=spotify\n"
    )
    monkeypatch.setattr(installed_apps, "_linux_menus", lambda: [user])
    monkeypatch.setattr(installed_apps.sys, "platform", "linux")
    index = tmp_path / "index" / installed_apps.INDEX_FILE

    assert installed_apps.find("telegram", index).name == "materialgram"
    command = match(
        "open telegram",
        installed=lambda words: (installed_apps.find(words, index) or InstalledApp("", "")).name or None,
    )
    assert command is not None and command.tool == "open_installed_app" and command.arguments == {"app": "materialgram"}


def test_ambiguous_app_match_asks_and_opens_the_reply(agent_infrastructure, tmp_path, monkeypatch):
    import asyncio

    from app.agents import orchestrator
    from app.core.security import Principal, RoleEnum

    owner = Principal(id="owner-clarify", role=RoleEnum.ADMIN, workspace_id="ws-clarify")
    user = tmp_path / "user"
    _desktop(
        user,
        "io.github.kukuruzka165.materialgram.desktop",
        "Type=Application\nName=materialgram\nComment=Unofficial Telegram Desktop\nKeywords=telegram;\n",
    )
    _desktop(
        user,
        "io.github.kotatogram.desktop",
        "Type=Application\nName=Kotatogram\nComment=Experimental Telegram Desktop\nKeywords=telegram;\n",
    )
    _, engine, opened = _desktop_engine(agent_infrastructure, tmp_path, monkeypatch, [user])

    ask = asyncio.run(orchestrator.generate_ai_response("apri telegram", "", "", owner.id, owner))
    assert ask["instant"]["tool"] == "clarify_installed_app"
    assert "Kotatogram" in ask["transcription"] and "materialgram" in ask["transcription"]
    assert opened == []

    follow = asyncio.run(orchestrator.generate_ai_response("la seconda", "", "", owner.id, owner))
    assert follow["instant"]["tool"] == "open_installed_app" and follow["instant"]["success"] is True
    assert opened == ["materialgram"]
    engine.assert_not_awaited()


def test_semantic_only_app_match_launches_when_clear_and_confirms_when_unsure(tmp_path, monkeypatch):
    from app.memory import embeddings

    user = tmp_path / "user"
    _desktop(user, "firefox.desktop", "Type=Application\nName=Firefox\nExec=firefox\n")
    _desktop(user, "spotify.desktop", "Type=Application\nName=Spotify\nExec=spotify\n")
    monkeypatch.setattr(installed_apps, "_linux_menus", lambda: [user])
    monkeypatch.setattr(installed_apps.sys, "platform", "linux")
    index = tmp_path / "index" / installed_apps.INDEX_FILE

    class FakeDenseEmbedder:
        name = "fake-dense-apps"

        def embed(self, text: str) -> List[float]:
            low = text.lower()
            if "browser" in low or "firefox" in low:
                return [1.0, 0.0, 0.0]
            if "music" in low or "spotify" in low:
                return [0.0, 1.0, 0.0]
            if "something uncertain" in low:
                return [0.42, 0.0, 0.907]  # ~0.42 similarity: unsure, asks confirmation
            return [0.0, 0.0, 1.0]

    monkeypatch.setattr(embeddings, "get_embedder", lambda: FakeDenseEmbedder())

    confident = installed_apps.resolve("web browser", index)
    assert confident.app is not None and confident.app.name == "Firefox"

    uncertain = installed_apps.resolve("something uncertain", index)
    assert uncertain.app is None and uncertain.ambiguous is True and uncertain.candidates
