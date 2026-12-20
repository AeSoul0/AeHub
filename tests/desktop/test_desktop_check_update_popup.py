"""
@file tests/desktop/test_desktop_check_update_popup.py
@description Check now on the SYSTEM page opens the app's own update dialog, with the release's notes.

Before this, Check now in the desktop app only wrote "ÆHub 1.0.3 is
available: restart the app to install it"; the dialog with Install and
Later came only at the next start, and it never said what was new. Now:

1. the page asks the engine (POST /api/system/updates/check), as before;
2. when a newer version is published and this is the desktop app, the
   engine writes {"event": "offer_update"} on its stdout, the channel the
   shell already reads for "ready" (backend/app/desktop/shell.py);
3. the shell runs its own signed check and shows the same dialog as at
   start, with the release's notes, then the progress window;
4. the notes come from docs/releases/<version>.md, turned into plain text
   for latest.json by release_manifest.py.

The edges, on the system the tests run on (Windows and Linux): the Docker
setup (no shell: nothing written), no newer version, a failed check, the
shell's channel closed while the app closes, many checks at once (whole
lines, never two halves mixed), only known events; Check now pressed while
the start's dialog is open (one dialog only); the signed manifest without
an update for this system yet, or unreachable (a message, not silence);
notes missing, empty, bare, very long, with Windows line endings, Markdown,
links and pull request numbers, or an install section.
"""

from __future__ import annotations

import importlib.util
import io
import json
import re
import sys
import threading

import pytest
from update_shell import MAIN, ROOT, run_update_tests, rust_function

MANIFEST = ROOT / "desktop" / "scripts" / "release_manifest.py"
PUBLISH = ROOT / ".github" / "workflows" / "desktop-publish.yml"
RELEASES = ROOT / "docs" / "releases"

fastapi = pytest.importorskip("fastapi")
from fastapi import FastAPI  # noqa: E402 - after the skip
from fastapi.testclient import TestClient  # noqa: E402

from app.api import system as system_api  # noqa: E402
from app.core.security import Principal, RoleEnum, resolve_principal  # noqa: E402
from app.desktop import launch, shell  # noqa: E402
from app.system import status  # noqa: E402

ADMIN = Principal(id="owner", role=RoleEnum.ADMIN, workspace_id="workspace-update")
MEMBER = Principal(id="member", role=RoleEnum.MEMBER, workspace_id="workspace-update")


class Pipe(io.StringIO):
    """The engine's stdout as the shell reads it."""

    def lines(self) -> list[dict]:
        return [json.loads(line) for line in self.getvalue().splitlines()]


@pytest.fixture
def stdout(monkeypatch) -> Pipe:
    pipe = Pipe()
    monkeypatch.setattr(sys, "__stdout__", pipe)
    return pipe


@pytest.fixture
def desktop():
    launch.enable(None)
    yield
    launch.disable()


def _found(newer, error=None) -> dict:
    return {
        "current": "1.0.2",
        "latest": None if error else "1.0.3",
        "newer": newer,
        "published_at": None,
        "notes": None,
        "error": error,
    }


def _check(monkeypatch, found: dict, principal: Principal = ADMIN):
    async def fake_check() -> dict:
        return found

    monkeypatch.setattr(status, "check_updates", fake_check)
    app = FastAPI()
    app.include_router(system_api.router)
    app.dependency_overrides[resolve_principal] = lambda: principal
    return TestClient(app).post("/api/system/updates/check")


# THE ENGINE TELLS THE SHELL (backend/app/desktop/shell.py)


def test_a_newer_version_opens_the_apps_dialog(monkeypatch, stdout, desktop):
    response = _check(monkeypatch, _found(True))

    assert response.status_code == 200
    assert response.json()["newer"] is True
    # One whole line, the shape the shell reads (EngineEvent in main.rs).
    assert stdout.getvalue() == '{"event": "offer_update"}\n'


@pytest.mark.parametrize(
    "found",
    [_found(False), _found(None), _found(None, error="ConnectError: no network")],
    ids=["latest-already", "unknown-current", "check-failed"],
)
def test_nothing_newer_or_a_failed_check_opens_nothing(monkeypatch, stdout, desktop, found):
    response = _check(monkeypatch, found)

    assert response.status_code == 200
    assert response.json() == found
    assert stdout.getvalue() == ""


def test_the_docker_setup_has_no_shell_to_tell(monkeypatch, stdout):
    launch.disable()
    response = _check(monkeypatch, _found(True))

    assert response.json()["newer"] is True
    assert stdout.getvalue() == ""
    assert shell.tell_shell("offer_update") is False


def test_a_member_cannot_open_the_dialog(monkeypatch, stdout, desktop):
    response = _check(monkeypatch, _found(True), principal=MEMBER)

    assert response.status_code == 403
    assert stdout.getvalue() == ""


def test_only_known_events_reach_the_shell(stdout, desktop):
    for event in ("ready", "error", "restart", 'offer_update\n{"event":"ready"}'):
        with pytest.raises(ValueError):
            shell.tell_shell(event)
    assert stdout.getvalue() == ""


def test_a_closed_channel_while_the_app_closes_is_not_an_error(monkeypatch, desktop):
    closed = io.StringIO()
    closed.close()
    monkeypatch.setattr(sys, "__stdout__", closed)
    assert shell.tell_shell("offer_update") is False

    monkeypatch.setattr(sys, "__stdout__", None)
    assert shell.tell_shell("offer_update") is False

    class Broken(io.StringIO):
        def flush(self) -> None:
            raise BrokenPipeError(32, "Broken pipe")

    monkeypatch.setattr(sys, "__stdout__", Broken())
    assert shell.tell_shell("offer_update") is False


def test_many_checks_at_once_write_whole_lines(stdout, desktop):
    threads = [threading.Thread(target=shell.tell_shell, args=("offer_update",)) for _ in range(32)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert stdout.lines() == [{"event": "offer_update"}] * 32


def test_the_engine_and_the_shell_name_the_same_event():
    source = MAIN.read_text(encoding="utf-8")
    for event in shell.SHELL_EVENTS:
        assert f'"{event}" => offer_update(app.clone(), Check::Asked)' in source


# THE SHELL'S DIALOG (main.rs, update_progress.rs)


def test_check_now_and_the_start_show_the_same_dialog_one_at_a_time():
    source = MAIN.read_text(encoding="utf-8")
    offer = rust_function(source, "offer_update")
    # One dialog at a time: Check now while the start's dialog is open does nothing.
    assert offer.index("UPDATE_BUSY.swap(true") < offer.index("std::thread::spawn")
    assert "let _turn = UpdateTurn;" in offer
    assert "UPDATE_BUSY.store(false" in source[source.index("impl Drop for UpdateTurn") :]
    # The start's call and the one from the engine use the same function.
    assert "offer_update(handle, Check::AtStart)" in source
    # The question carries the release's notes, in ÆHub's own window.
    assert "update_progress::offer(" in offer
    assert "update.body.as_deref()" in offer
    assert "open_update_window(&app" in offer


def test_check_now_is_never_answered_with_silence():
    offer = rust_function(MAIN.read_text(encoding="utf-8"), "offer_update")
    none = offer[offer.index("Ok(None) =>") : offer.index("Err(error) =>")]
    failed = offer[
        offer.index("Err(error) =>") : offer.index(
            "if STOPPING.load(Ordering::SeqCst) {\n            return;"
        )
    ]
    # The signed manifest has no update for this system yet.
    assert "check == Check::Asked" in none and "No update for this system is ready yet" in none
    # The check failed (no network, GitHub down): the reason, as for a download.
    assert "check == Check::Asked" in failed and "failure_of(&error).message()" in failed
    # At start, both stay silent as before.
    assert "Check::AtStart" not in none + failed


def test_the_dialog_rules_pass_their_own_tests(tmp_path):
    output = run_update_tests(tmp_path)
    for name in ("the_offer_shows_real_notes_only", "long_notes_are_cut_to_fit_the_dialog"):
        assert f"tests::{name} ... ok" in output, output


# THE NOTES (release_manifest.py, docs/releases/)


def _manifest():
    spec = importlib.util.spec_from_file_location("release_manifest", MANIFEST)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


NOTES = """# ÆHub 1.0.3

The app offers the update at start: nothing to do on your side.

## Install

| System | File |
|---|---|
| Windows 10/11, x64 | `AEHub_1.0.3_x64-setup.exe` |

* **Not news**: a bullet in the install section.

## New

* **Update progress**: a window shows the download and the installation. (#275)
- **Check now** opens the update dialog, with these notes. (#276, #277)
+ See [the guide](https://example.com/guide) for `AEHUB_PORT`.

Some text between the lists.

## Improved

* Plain point without marks
"""


def test_the_notes_are_plain_text_without_the_install_section():
    assert _manifest().plain_notes(NOTES) == (
        "• Update progress: a window shows the download and the installation.\n"
        "• Check now opens the update dialog, with these notes.\n"
        "• See the guide for AEHUB_PORT.\n"
        "• Plain point without marks"
    )


def test_notes_written_on_windows_read_the_same():
    module = _manifest()
    assert module.plain_notes(NOTES.replace("\n", "\r\n")) == module.plain_notes(NOTES)


def test_an_italian_install_section_is_left_out_too():
    notes = "## Installazione\n\n* `sudo dnf install ./AEHub.rpm`\n\n## Novità\n\n* Finestra di avanzamento\n"
    assert _manifest().plain_notes(notes) == "• Finestra di avanzamento"


def test_long_notes_are_cut_between_points():
    module = _manifest()
    many = "\n".join(f"* Point {i}" for i in range(1, 30))
    notes = module.plain_notes(many)
    assert notes.splitlines()[-2:] == ["• Point 12", "…"]

    wide = "\n".join(f"* {'word ' * 60}{i}" for i in range(10))
    notes = module.plain_notes(wide)
    assert len(notes) <= module.NOTES_CHARS + 2
    assert notes.endswith("\n…")
    assert all(line.startswith("• ") or line == "…" for line in notes.splitlines())

    one = module.plain_notes("* " + "parola " * 400)
    assert len(one) <= module.NOTES_CHARS + 2 and one.endswith("parola\n…")


def test_a_release_without_notes_keeps_the_bare_title(tmp_path):
    module = _manifest()
    (tmp_path / "AEHub_1.0.3_x64-setup.exe").write_bytes(b"MZ")
    (tmp_path / "AEHub_1.0.3_x64-setup.exe.sig").write_text("c2lnbmF0dXJl\n", encoding="utf-8")

    # No file, an empty one, one without bullet points: the dialog shows no notes.
    assert module.manifest("v1.0.3", tmp_path)["notes"] == "ÆHub v1.0.3"
    assert (
        module.manifest("v1.0.3", tmp_path, notes=tmp_path / "missing.md")["notes"] == "ÆHub v1.0.3"
    )
    empty = tmp_path / "empty.md"
    empty.write_text("# ÆHub 1.0.3\n\nJust a paragraph.\n", encoding="utf-8")
    assert module.manifest("v1.0.3", tmp_path, notes=empty)["notes"] == "ÆHub v1.0.3"

    written = tmp_path / "1.0.3.md"
    written.write_text(NOTES, encoding="utf-8")
    notes = module.manifest("v1.0.3", tmp_path, notes=written)["notes"]
    assert notes.startswith("• Update progress")
    assert "(#275)" not in notes and "**" not in notes and "AEHub_1.0.3_x64-setup.exe" not in notes


def test_the_release_passes_its_notes_to_the_manifest():
    workflow = PUBLISH.read_text(encoding="utf-8")
    assert re.search(
        r'release_manifest\.py .*--notes "docs/releases/\$\{GITHUB_REF_NAME#v\}\.md"', workflow
    )
    assert (RELEASES / "README.md").is_file()
