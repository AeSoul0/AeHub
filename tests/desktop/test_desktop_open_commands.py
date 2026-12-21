"""
@file tests/desktop/test_desktop_open_commands.py
@description PR 4 of the architecture plan: "open" done well on the system
the app runs on, and the terminal commands "apps", "volume 40" and
"timer 1h30m" (ADR-116).

Where that goes wrong on Windows:

- the Documents or Desktop folder moved to OneDrive ("C:\\Users\\Renée\\
  OneDrive\\Documenti"), or to another drive: opening ~/Documents finds
  nothing. The known folder Windows reports wins, the home is the fallback
  when Windows does not answer;
- Microsoft Store apps (Calculator, WhatsApp) have no Start menu shortcut:
  they were never found. Get-StartApps lists them; only a packaged app id
  ("Name_publisher!App") is kept, so a path or a command in its output never
  becomes something to start; a shortcut with the same name wins; no
  PowerShell, a timeout or broken JSON means no Store apps, not an error;
- no volume command ships with Windows: "volume 40" is 50 presses down then
  20 up, and the answer says the level really reached (even levels only).

On Fedora:

- an Italian desktop keeps Downloads in ~/Scaricati (xdg-user-dirs); a
  folder on another disk, with spaces, is used as written; a line that
  points at the home itself means "disabled", and a missing or unreadable
  user-dirs.dirs falls back to the English name in the home;
- "volume 40" is pactl at exactly 40%.

Everywhere: "timer 1h30m", "timer 45s", "volume al 40%" and "/apps" with
or without words, the levels and durations out of range, and the container
where none of this is offered.

Needs no PostgreSQL and no model.
"""

from __future__ import annotations

import asyncio
import json
import subprocess
from pathlib import Path
from types import SimpleNamespace
from typing import Any, List

import pytest

from app.commands.parser import parse, terminal_sentence
from app.instant import apps as apps_module
from app.instant import installed_apps, runner, slash
from app.instant.installed_apps import STORE_PREFIX, InstalledApp, open_installed, scan, store_apps
from app.instant.matcher import match
from app.skills import system_skill

CALCULATOR = "Microsoft.WindowsCalculator_8wekyb3d8bbwe!App"
WHATSAPP = "5319275A.WhatsAppDesktop_cv1g1gvanyjgm!App"

# KNOWN FOLDERS


def test_windows_uses_the_folder_windows_reports_onedrive_included(monkeypatch, tmp_path):
    onedrive = tmp_path / "Renée" / "OneDrive" / "Documenti"
    monkeypatch.setattr(apps_module.Path, "home", lambda: tmp_path / "Renée")
    monkeypatch.setattr(apps_module, "_windows_known_folder", lambda key: onedrive if key == "Documents" else None)
    assert apps_module.folder_path("documenti", platform="win32") == onedrive
    assert apps_module.folder_path("Documents", platform="win32") == onedrive
    # Windows does not know the folder, or the call fails: the home's own.
    assert apps_module.folder_path("download", platform="win32") == tmp_path / "Renée" / "Downloads"

    def broken(key: str) -> Path:
        raise OSError("shell32 not loaded")

    monkeypatch.setattr(apps_module, "_windows_known_folder", broken)
    assert apps_module.folder_path("musica", platform="win32") == tmp_path / "Renée" / "Music"


def test_every_known_folder_has_its_windows_id_and_xdg_name():
    keys = set(apps_module.FOLDERS.values())
    assert keys == set(apps_module._KNOWN_FOLDERS) == set(apps_module._XDG_NAMES)


def _user_dirs(home: Path, body: str, encoding: str = "utf-8") -> None:
    config = home / ".config"
    config.mkdir(parents=True, exist_ok=True)
    (config / "user-dirs.dirs").write_bytes(body.encode(encoding))


def test_fedora_reads_xdg_user_dirs(monkeypatch, tmp_path):
    home = tmp_path / "renée"
    elsewhere = tmp_path / "dati" / "Musica con spazi"  # another disk: absolute on every system
    monkeypatch.setattr(apps_module.Path, "home", lambda: home)
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    _user_dirs(
        home,
        "# written by xdg-user-dirs-update\n"
        'XDG_DOWNLOAD_DIR="$HOME/Scaricati"\n'
        f'XDG_MUSIC_DIR="{elsewhere}"\n'
        'XDG_VIDEOS_DIR="$HOME/"\n'
        'XDG_PICTURES_DIR="relativa/Immagini"\n',
    )
    assert apps_module.folder_path("scaricati", platform="linux") == home / "Scaricati"
    assert apps_module.folder_path("musica", platform="linux") == elsewhere
    # Pointing at the home disables the folder; a relative path is not one: the English name.
    assert apps_module.folder_path("video", platform="linux") == home / "Videos"
    assert apps_module.folder_path("immagini", platform="linux") == home / "Pictures"
    # Not listed at all.
    assert apps_module.folder_path("scrivania", platform="linux") == home / "Desktop"


def test_fedora_without_user_dirs_or_with_a_broken_file(monkeypatch, tmp_path):
    home = tmp_path / "home"
    monkeypatch.setattr(apps_module.Path, "home", lambda: home)
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    assert apps_module.folder_path("download", platform="linux") == home / "Downloads"
    _user_dirs(home, 'XDG_DOWNLOAD_DIR="$HOME/Téléchargements"\n', encoding="latin-1")
    assert apps_module.folder_path("download", platform="linux") == home / "Downloads"
    # XDG_CONFIG_HOME moves the file.
    elsewhere = tmp_path / "config"
    elsewhere.mkdir()
    (elsewhere / "user-dirs.dirs").write_text('XDG_DOWNLOAD_DIR="$HOME/Scaricati"\n', encoding="utf-8")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(elsewhere))
    assert apps_module.folder_path("download", platform="linux") == home / "Scaricati"


def test_an_unknown_folder_is_refused():
    with pytest.raises(apps_module.LaunchError):
        apps_module.folder_path("system32", platform="win32")


# MICROSOFT STORE APPS


def _powershell_answers(monkeypatch, stdout: Any = None, error: Exception | None = None) -> List[List[str]]:
    calls: List[List[str]] = []

    def run(command, **kwargs):
        assert isinstance(command, list) and "shell" not in kwargs and kwargs.get("timeout")
        calls.append(command)
        if error is not None:
            raise error
        return subprocess.CompletedProcess(command, 0, stdout=stdout, stderr=b"")

    monkeypatch.setattr(installed_apps.subprocess, "run", run)
    return calls


def test_store_apps_keep_only_packaged_app_ids(monkeypatch):
    listed = [
        {"Name": "Calcolatrice", "AppID": CALCULATOR},
        {"Name": "WhatsApp", "AppID": WHATSAPP},
        {"Name": "Blocco note", "AppID": "{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\\notepad.exe"},
        {"Name": "Evil", "AppID": "x!y & calc.exe"},
        {"Name": "Firefox", "AppID": "308046B0AF4A39CB"},
        "not an object",
    ]
    calls = _powershell_answers(monkeypatch, json.dumps(listed).encode("utf-8"))
    assert store_apps() == [("Calcolatrice", CALCULATOR), ("WhatsApp", WHATSAPP)]
    assert calls[0][0] == "powershell" and "Get-StartApps" in calls[0][-1]


def test_one_store_app_is_an_object_not_a_list(monkeypatch):
    _powershell_answers(
        monkeypatch, json.dumps({"Name": "Foto", "AppID": "Microsoft.Windows.Photos_8wekyb3d8bbwe!App"}).encode()
    )
    assert store_apps() == [("Foto", "Microsoft.Windows.Photos_8wekyb3d8bbwe!App")]


@pytest.mark.parametrize(
    "stdout, error",
    [
        (b"", None),
        (b"{broken", None),
        ("non-UTF-8 é".encode("cp1252"), None),
        (None, FileNotFoundError("powershell")),
        (None, subprocess.TimeoutExpired("powershell", 15)),
        (None, subprocess.CalledProcessError(1, "powershell")),
    ],
)
def test_no_store_apps_when_powershell_does_not_answer(monkeypatch, stdout, error):
    _powershell_answers(monkeypatch, stdout, error)
    assert store_apps() == []


def test_a_shortcut_wins_over_the_store_app_with_its_name(tmp_path):
    menu = tmp_path / "Programs"
    (menu / "WhatsApp").mkdir(parents=True)
    (menu / "WhatsApp" / "WhatsApp.lnk").write_bytes(b"")
    store = lambda: [("WhatsApp", WHATSAPP), ("Calcolatrice", CALCULATOR), ("Disinstalla Foo", "Foo_1!App")]  # noqa: E731
    found = {app.name: app for app in scan([menu], platform="win32", store=store)}
    assert found["WhatsApp"].target.endswith("WhatsApp.lnk")
    assert found["Calcolatrice"].target == STORE_PREFIX + CALCULATOR
    assert "Disinstalla Foo" not in found


def test_a_store_app_opens_through_the_shell_on_windows_only(monkeypatch):
    opened: List[str] = []
    monkeypatch.setattr(installed_apps, "in_container", lambda: False)
    monkeypatch.setattr(installed_apps.sys, "platform", "win32")
    monkeypatch.setattr(installed_apps.os, "startfile", opened.append, raising=False)
    open_installed(InstalledApp("Calcolatrice", STORE_PREFIX + CALCULATOR))
    assert opened == ["shell:AppsFolder\\" + CALCULATOR]

    for target in ("..\\..\\Windows\\System32\\cmd.exe", "x!y & calc", ""):
        with pytest.raises(apps_module.LaunchError):
            open_installed(InstalledApp("Evil", STORE_PREFIX + target))
    assert len(opened) == 1

    monkeypatch.setattr(installed_apps.sys, "platform", "linux")
    with pytest.raises(apps_module.LaunchError, match="Windows app"):
        open_installed(InstalledApp("Calcolatrice", STORE_PREFIX + CALCULATOR))


# VOLUME LEVELS AND DURATIONS


@pytest.mark.parametrize(
    "sentence, level, language",
    [
        ("volume 40", 40, "it"),
        ("metti il volume al 40%", 40, "it"),
        ("volume al 100 per cento", 100, "it"),
        ("volume a 0", 0, "it"),
        ("Aurora, imposta il volume all'80", 80, "it"),
        ("set the volume to 75", 75, "en"),
        ("volume to 5 percent", 5, "en"),
    ],
)
def test_a_volume_level_is_instant(sentence, level, language):
    command = match(sentence)
    assert command is not None, sentence
    assert (command.tool, command.arguments, command.reply, command.language) == (
        "media_control", {"action": "set_volume", "level": level}, "volume_set", language,
    )  # fmt: skip


@pytest.mark.parametrize(
    "sentence", ["volume 101", "volume 1000", "volume -5", "volume al 40 e apri spotify", "volume 4 0"]
)
def test_a_wrong_level_goes_to_the_engine(sentence):
    command = match(sentence)
    assert command is None or command.arguments.get("action") != "set_volume", sentence


@pytest.mark.parametrize(
    "line, said",
    [
        ("/volume 40", "volume al 40"),
        ("/volume 40%", "volume al 40"),
        ("/volume 0", "volume al 0"),
        ("/volume 101", None),
        ("/timer 1h30m", "timer di 90 minuti"),
        ("/timer 1h 30m", "timer di 90 minuti"),
        ("/timer 2H", "timer di 120 minuti"),
        ("/timer 45s", "timer di 45 secondi"),
        ("/timer 1m30s", "timer di 90 secondi"),
        ("/timer 1min", "timer di 1 minuto"),
        ("/timer 1h30m15s", "timer di 5415 secondi"),
        ("/timer 1x", "timer di 1x"),  # not a duration: the matcher refuses it
    ],
)
def test_terminal_levels_and_durations(line, said):
    parsed = parse(line)
    assert parsed is not None
    assert slash.sentence(parsed, "it") == said


@pytest.mark.parametrize(
    "line, minutes", [("timer 1h30m", 90.0), ("timer 45s", 0.75), ("timer 1h30m15s", 90.25), ("timer 2h", 120.0)]
)
def test_a_duration_starts_the_right_timer(line, minutes):
    said = terminal_sentence(line, "it")
    command = match(said or "")
    assert command is not None and command.tool == "set_timer"
    assert command.arguments["minutes"] == pytest.approx(minutes)


@pytest.mark.parametrize("line", ["timer 0s", "timer 200h", "timer 0h0m"])
def test_a_duration_out_of_range_is_not_a_timer(line):
    said = terminal_sentence(line, "it")
    assert said is None or match(said) is None


def _record(monkeypatch, platform: str) -> List[List[str]]:
    calls: List[List[str]] = []
    monkeypatch.setattr(system_skill, "_run", lambda command: calls.append(command))
    monkeypatch.setattr(system_skill.sys, "platform", platform)
    monkeypatch.setattr(system_skill.shutil, "which", lambda name: f"/usr/bin/{name}")
    return calls


def test_each_system_sets_the_volume_its_own_way(monkeypatch):
    calls = _record(monkeypatch, "linux")
    assert asyncio.run(system_skill.media_control("set_volume", 40)) == "Volume at 40%."
    assert calls == [["pactl", "set-sink-volume", "@DEFAULT_SINK@", "40%"]]

    calls = _record(monkeypatch, "win32")
    assert asyncio.run(system_skill.media_control("set_volume", 41)) == "Volume at 40%."
    script = calls[-1][-1]
    assert calls[-1][0] == "powershell" and "1..50" in script and "[char]174" in script and "1..20" in script
    assert asyncio.run(system_skill.media_control("set_volume", 1)) == "Volume at 0%."
    assert "[char]175" not in calls[-1][-1]

    calls = _record(monkeypatch, "darwin")
    asyncio.run(system_skill.media_control("set_volume", 75))
    assert calls == [["osascript", "-e", "set volume output volume 75"]]

    for level in (None, -1, 101):
        with pytest.raises(system_skill.SystemCommandError):
            asyncio.run(system_skill.media_control("set_volume", level))


def test_the_tool_schema_takes_a_level(monkeypatch):
    monkeypatch.setattr(system_skill, "in_container", lambda: False)
    schema = system_skill.SystemSkill().get_tool_metadata()["media_control"].input_schema
    assert "set_volume" in schema["properties"]["action"]["enum"]
    assert schema["properties"]["level"] == {"type": "integer", "minimum": 0, "maximum": 100}
    assert schema["required"] == ["action"]


# /APPS


@pytest.fixture
def on_the_pc(monkeypatch):
    found = [InstalledApp("Calcolatrice", STORE_PREFIX + CALCULATOR), InstalledApp("Visual Studio Code", "C:/x.lnk")]
    found += [InstalledApp(f"Gioco {number:02d}", f"/usr/share/applications/g{number}.desktop") for number in range(40)]
    monkeypatch.setattr(apps_module, "in_container", lambda: False)
    monkeypatch.setattr(apps_module, "configured_apps", lambda: {"spotify": ["spotify"]})
    monkeypatch.setattr(installed_apps, "installed", lambda path=None, fresh=False: found)
    return found


def _apps(line: str) -> dict:
    parsed = parse(line)
    assert parsed is not None
    answer, prompt = asyncio.run(slash.run(parsed, SimpleNamespace(id="owner", workspace_id="w"), "session"))
    assert prompt is None and answer is not None
    return answer


def test_apps_lists_what_open_can_open(on_the_pc):
    answer = _apps("/apps calc")
    assert answer["success"] is True and answer["tool"] == "slash_apps"
    assert answer["text"] == "Apps I can open (1): Calcolatrice. Type open and the name."
    assert "Spotify" not in answer["text"] and "spotify" in _apps("/app spoti")["text"]
    assert "Visual Studio Code" in _apps("/app studio")["text"]


def test_a_long_list_is_cut_and_says_how_many_more(on_the_pc):
    text = _apps("/app")["text"]
    assert text.startswith("App che posso aprire (43): ") and text.endswith(" e altre 13. Scrivi apri e il nome.")


def test_apps_with_no_match_and_in_a_container(on_the_pc, monkeypatch):
    assert _apps("/app zzz")["text"] == "Nessuna app contiene «zzz»."
    monkeypatch.setattr(apps_module, "in_container", lambda: True)
    answer = _apps("/apps")
    assert answer["tool"] == "slash_computer" and answer["success"] is False


def test_a_volume_level_typed_with_no_slash_runs(monkeypatch):
    monkeypatch.setattr(runner, "enabled", lambda: True)
    monkeypatch.setattr(runner, "in_container", lambda: True)
    monkeypatch.setattr(runner, "_home_devices", lambda: ([], []))
    monkeypatch.setattr(runner, "configured_apps", lambda: [])
    monkeypatch.setattr(runner, "interface_language", lambda: "en")
    command = runner.recognize("volume 40")
    assert command is not None and command.arguments == {"action": "set_volume", "level": 40}
    assert command.language == "en"
