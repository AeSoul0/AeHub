"""
@file tests/agent_engine/test_files_skill.py
@description F11 (ADR-036): the agents use the user's files, only in the folders the owner chose.

- the folders: the working folder plus AEHUB_AGENT_FOLDERS, validated as a
  setting; anything outside is refused;
- inside an allowed folder ÆHub's own code and data, the device file,
  hidden files and AppData stay out of reach;
- each tool: list, find, read, write (never replaces), make a folder, move
  (never replaces), replace and delete;
- through the Tool Gateway: a path outside is refused before the tool runs,
  replacing and deleting wait for the owner's approval, reading marks the
  output untrusted.
"""

from __future__ import annotations

import asyncio
import json

import pytest

from app.contracts.errors import ApprovalRequiredError
from app.core import guardrails
from app.core.guardrails import GuardrailException, allowed_directories, validate_path
from app.core.runtime_config import replace_stored
from app.core.security import Principal, RoleEnum
from app.core.settings_service import SettingsValidationError, validate_changes
from app.skills import files_skill
from app.skills.files_skill import FilesSkill

OWNER = Principal(id="owner", role=RoleEnum.ADMIN, workspace_id="workspace-f11")


@pytest.fixture
def folders(tmp_path, monkeypatch):
    """A working folder and one folder the owner chose, with a few files."""
    work = tmp_path / "work"
    work.mkdir()
    mine = tmp_path / "Documents"
    (mine / "Progetti").mkdir(parents=True)
    (mine / "Progetti" / "piano.md").write_text("# Piano\nPrima riga.", encoding="utf-8")
    (mine / "report.pdf").write_bytes(b"%PDF\x00\x01binary")
    (mine / ".ssh").mkdir()
    (mine / ".ssh" / "id_ed25519").write_text("secret", encoding="utf-8")
    (mine / ".env").write_text("KEY=secret", encoding="utf-8")
    (tmp_path / "outside.txt").write_text("no", encoding="utf-8")

    monkeypatch.setenv("AEHUB_ALLOWED_DIRS", str(work))
    replace_stored({"AEHUB_AGENT_FOLDERS": json.dumps([str(mine)])})
    yield type("Folders", (), {"work": work, "mine": mine, "root": tmp_path})
    replace_stored({})


def run(coroutine):
    return asyncio.run(coroutine)


# WHERE THE AGENTS MAY GO


def test_the_chosen_folders_join_the_working_folder(folders):
    assert allowed_directories() == [folders.work.resolve(), folders.mine.resolve()]
    assert (
        validate_path(str(folders.mine / "Progetti" / "piano.md")) == (folders.mine / "Progetti" / "piano.md").resolve()
    )
    # A relative path is inside the working folder.
    assert validate_path("notes.txt") == (folders.work / "notes.txt").resolve()

    for outside in (str(folders.root / "outside.txt"), str(folders.mine / ".." / "outside.txt"), "/etc/passwd"):
        with pytest.raises(GuardrailException, match="outside"):
            validate_path(outside)


def test_hidden_files_and_aehub_itself_stay_out_of_reach(folders, monkeypatch):
    for hidden in (folders.mine / ".ssh" / "id_ed25519", folders.mine / ".env", folders.mine / "AppData" / "x"):
        with pytest.raises(GuardrailException, match="hidden"):
            validate_path(str(hidden))

    # Even a folder chosen around ÆHub's code does not reach it.
    replace_stored({"AEHUB_AGENT_FOLDERS": json.dumps([str(guardrails._BACKEND_DIR.parent)])})
    with pytest.raises(GuardrailException, match="ÆHub itself"):
        validate_path(str(guardrails._BACKEND_DIR / "main.py"))

    # The home device file, wherever it is.
    device_file = folders.mine / "home.json"
    device_file.write_text("{}", encoding="utf-8")
    replace_stored({"AEHUB_AGENT_FOLDERS": json.dumps([str(folders.mine)])})
    monkeypatch.setenv("AEHUB_HOME_DEVICES", str(device_file))
    with pytest.raises(GuardrailException, match="ÆHub itself"):
        validate_path(str(device_file))


def test_the_folder_list_is_validated(tmp_path):
    validate_changes({"AEHUB_AGENT_FOLDERS": json.dumps([str(tmp_path)])})
    validate_changes({"AEHUB_AGENT_FOLDERS": ""})

    for bad in ("not json", '"one"', "[1]", '["relative/path"]', json.dumps([str(tmp_path / "missing")])):
        with pytest.raises(SettingsValidationError) as refused:
            validate_changes({"AEHUB_AGENT_FOLDERS": bad})
        assert "AEHUB_AGENT_FOLDERS" in refused.value.errors


# THE TOOLS


def test_list_find_and_read(folders):
    listing = run(files_skill.list_folder(str(folders.mine)))
    assert "[folder] Progetti/" in listing and "report.pdf" in listing
    assert ".ssh" not in listing and ".env" not in listing

    found = run(files_skill.find_files("piano"))
    assert str(folders.mine / "Progetti" / "piano.md") in found
    assert "id_ed25519" not in run(files_skill.find_files("*"))

    assert run(files_skill.read_file(str(folders.mine / "Progetti" / "piano.md"))) == "# Piano\nPrima riga."
    # A broken PDF is reported, not raised.
    assert "PDF that could not be read" in run(files_skill.read_file(str(folders.mine / "report.pdf")))


def test_windows_line_ends_read_as_newlines(folders):
    """N9: a file written on Windows (CRLF, as Notepad does) reads like any other."""
    note = folders.mine / "nota.txt"
    note.write_bytes(b"Prima riga.\r\nSeconda riga.\r\n")

    assert run(files_skill.read_file(str(note))) == "Prima riga.\nSeconda riga.\n"


def test_content_search_limits_hits_per_file_and_across_files(folders, monkeypatch):
    monkeypatch.setattr(files_skill, "MAX_HITS_PER_FILE", 2)
    monkeypatch.setattr(files_skill, "MAX_SEARCH_HITS", 3)
    for name in ("a.txt", "b.txt"):
        (folders.work / name).write_text("word one\nword two\nword three", encoding="utf-8")
    lines = run(files_skill.search_in_files("word", str(folders.work))).splitlines()
    assert lines == [
        f"{folders.work / 'a.txt'}:L1: word one",
        f"{folders.work / 'a.txt'}:L2: word two",
        f"{folders.work / 'b.txt'}:L1: word one",
        "(first 3 matches)",
    ]


def test_search_inside_text_files_and_pdfs(folders):
    """N4: the lines that contain a text, in text files and PDF pages, with where they are."""
    from tests.agent_engine.test_documents import _pdf

    (folders.mine / "Progetti" / "spese.csv").write_text(
        "data,voce\n2026-11-01,Affitto di novembre\n", encoding="utf-8"
    )
    (folders.mine / "bolletta.pdf").write_bytes(_pdf("Importo bolletta luce: 82 euro"))
    (folders.mine / ".env").write_text("affitto segreto", encoding="utf-8")
    (folders.work / "nota.txt").write_text("Ricordarsi l'affitto.", encoding="utf-8")
    (folders.root / "outside.txt").write_text("affitto fuori", encoding="utf-8")

    found = run(files_skill.search_in_files("affitto"))
    assert f"{folders.mine / 'Progetti' / 'spese.csv'}:L2: 2026-11-01,Affitto di novembre" in found
    assert f"{folders.work / 'nota.txt'}:L1:" in found
    assert "segreto" not in found and "fuori" not in found

    # Every word on one line, in any order; a PDF by page.
    assert f"{folders.mine / 'bolletta.pdf'}:p1: Importo bolletta luce: 82 euro" in run(
        files_skill.search_in_files("luce bolletta")
    )
    assert run(files_skill.search_in_files("bolletta", str(folders.work))).startswith("No file contains")
    assert "Importo bolletta luce" in run(files_skill.read_file(str(folders.mine / "bolletta.pdf")))

    (folders.mine / "foto.jpg").write_bytes(b"\xff\xd8\xff\x00jpeg")
    assert "JPEG image" in run(files_skill.read_file(str(folders.mine / "foto.jpg")))


def test_write_make_and_move_never_replace(folders):
    target = folders.mine / "Progetti" / "nuovo.txt"
    assert run(files_skill.write_file(str(target), "ciao")).startswith("Wrote")
    assert target.read_text(encoding="utf-8") == "ciao"

    assert "already exists" in run(files_skill.write_file(str(target), "altro"))
    assert target.read_text(encoding="utf-8") == "ciao"

    assert run(files_skill.make_folder(str(folders.mine / "Archivio"))).startswith("Created")
    moved = run(files_skill.move_path(str(target), str(folders.mine / "Archivio")))
    assert moved.startswith("Moved") and (folders.mine / "Archivio" / "nuovo.txt").exists()

    (folders.mine / "altro.txt").write_text("x", encoding="utf-8")
    assert "already exists" in run(
        files_skill.move_path(str(folders.mine / "altro.txt"), str(folders.mine / "Archivio" / "nuovo.txt"))
    )


def test_replace_and_delete(folders):
    file = folders.mine / "Progetti" / "piano.md"
    assert run(files_skill.replace_file(str(file), "nuovo")).startswith("Replaced")
    assert file.read_text(encoding="utf-8") == "nuovo"

    # N5: deleting moves to ÆHub's trash, where no file tool can reach.
    assert run(files_skill.delete_path(str(file))).startswith(f"Moved {file} to ÆHub's trash")
    assert not file.exists()
    assert run(files_skill.delete_path(str(folders.mine / "Progetti"))).startswith("Moved the folder")
    assert "cannot be deleted" in run(files_skill.delete_path(str(folders.mine)))
    assert ".aehub-trash" not in run(files_skill.list_folder(str(folders.mine)))
    with pytest.raises(GuardrailException):
        validate_path(str(folders.mine / ".aehub-trash"))


def test_the_trash_restores_and_forgets(folders, monkeypatch):
    from datetime import datetime, timedelta, timezone

    from app.files import trash

    note = folders.work / "nota.txt"
    note.write_text("da tenere", encoding="utf-8")
    run(files_skill.delete_path(str(note)))
    [item] = trash.list_items()
    assert (item.original, item.kind, item.size) == (str(note), "file", len("da tenere"))

    # Never over something that is there now.
    note.write_text("nuova", encoding="utf-8")
    with pytest.raises(trash.TrashError):
        trash.restore(item.id)
    note.unlink()
    assert trash.restore(item.id) == str(note)
    assert note.read_text(encoding="utf-8") == "da tenere" and trash.list_items() == []

    # An item.json edited to point elsewhere is not followed.
    run(files_skill.delete_path(str(note)))
    [moved] = trash.list_items()
    meta = moved.folder / "item.json"
    data = json.loads(meta.read_text(encoding="utf-8"))
    meta.write_text(json.dumps({**data, "original": str(folders.root / "outside.txt")}), encoding="utf-8")
    with pytest.raises(trash.TrashError):
        trash.restore(moved.id)
    trash.empty()
    note.write_text("da tenere", encoding="utf-8")

    # Old items go for good; one can also be removed, or all.
    run(files_skill.delete_path(str(note)))
    assert trash.purge(now=datetime.now(timezone.utc) + timedelta(days=trash.keep_days() + 1)) == 1
    (folders.work / "a.txt").write_text("a", encoding="utf-8")
    (folders.work / "b.txt").write_text("b", encoding="utf-8")
    run(files_skill.delete_path(str(folders.work / "a.txt")))
    run(files_skill.delete_path(str(folders.work / "b.txt")))
    trash.remove(trash.list_items()[0].id)
    assert len(trash.list_items()) == 1 and trash.empty() == 1 and trash.list_items() == []


def test_the_tools_check_paths_themselves(folders):
    with pytest.raises(GuardrailException):
        run(files_skill.read_file(str(folders.root / "outside.txt")))
    with pytest.raises(GuardrailException):
        run(files_skill.write_file(str(folders.mine / ".env"), "KEY=other"))
    assert (folders.mine / ".env").read_text(encoding="utf-8") == "KEY=secret"


def test_risks_and_flags():
    tools = FilesSkill().get_tool_metadata()

    assert {name: meta.risk_level.value for name, meta in tools.items()} == {
        "list_folder": "low",
        "find_files": "low",
        "search_in_files": "low",
        "read_file": "low",
        "write_file": "medium",
        "make_folder": "low",
        "move_path": "medium",
        "replace_file": "high",
        "delete_path": "high",
        "create_draft": "low",
        "save_draft": "medium",
    }
    # A draft is not a file of the computer: no path to check (ADR-112).
    assert not tools["create_draft"].filesystem_access
    assert all(meta.filesystem_access for name, meta in tools.items() if name != "create_draft")
    assert tools["replace_file"].requires_approval and tools["delete_path"].requires_approval
    assert tools["read_file"].untrusted_output and tools["list_folder"].untrusted_output
    assert tools["search_in_files"].untrusted_output


# THROUGH THE TOOL GATEWAY


@pytest.fixture
def gateway(agent_infrastructure, folders, monkeypatch):
    registry = agent_infrastructure.use_skills(FilesSkill())
    monkeypatch.setattr("app.skills.registry.skill_registry", registry)
    return folders


def _call(tool: str, arguments: dict):
    from app.runtime.direct_tool import run_tool

    return run(run_tool(OWNER, tool, arguments, session_id="s-f11", run_id=f"run-{tool}", call_id=f"call-{tool}"))


def test_the_gateway_refuses_a_path_outside_before_the_tool_runs(gateway):
    result = _call("read_file", {"path": str(gateway.root / "outside.txt")})
    assert result.success is False and "outside" in (result.error or "")
    blocked = _call("write_file", {"path": str(gateway.root / "blocked.txt"), "content": "no"})
    assert blocked.success is False and not (gateway.root / "blocked.txt").exists()

    written = _call("write_file", {"path": str(gateway.mine / "via-gateway.txt"), "content": "ok"})
    assert written.success is True and (gateway.mine / "via-gateway.txt").read_text(encoding="utf-8") == "ok"


async def test_file_creation_is_scoped_to_the_original_request(gateway, fake_model):
    from app.agent_engine.application import AgentEngine

    def create(call: str, name: str):
        return fake_model.function_call("write-" + call, "write_file", {"path": name, "content": "note"})

    engine = AgentEngine(
        model_provider=fake_model.adapter(
            [
                create("unasked", "unasked.txt"),
                fake_model.text("Listing complete."),
                create("requested", "requested.txt"),
                fake_model.text("Note saved."),
            ]
        ),
        checker_provider=fake_model.checker([fake_model.accept(), fake_model.accept()]),
    )

    await engine.run("files", "List the notes in my folder.", OWNER)
    await engine.run("files", "Create a file named requested.txt in the working folder.", OWNER)

    assert not (gateway.work / "unasked.txt").exists()
    assert (gateway.work / "requested.txt").read_text(encoding="utf-8") == "note"


async def test_requested_edit_runs_once_after_the_owner_approves(gateway, fake_model):
    from app.agent_engine.application import AgentEngine
    from app.agent_engine.approval.manager import ApprovalManager

    file = gateway.mine / "Progetti" / "piano.md"
    engine = AgentEngine(
        model_provider=fake_model.adapter(
            [
                fake_model.function_call("edit1", "replace_file", {"path": str(file), "content": "Updated."}),
                fake_model.text("File updated."),
            ]
        ),
        checker_provider=fake_model.checker([fake_model.accept()]),
    )

    parked = (await engine.run("files", "Update the file piano.md.", OWNER)).result
    assert parked["status"] == "WAITING_APPROVAL"
    assert file.read_text(encoding="utf-8") == "# Piano\nPrima riga."
    await ApprovalManager.grant_approval(
        parked["approval_id"], "allow", decided_by=OWNER.id, workspace_id=OWNER.workspace_id
    )
    await engine.resume(run_id=parked["run_id"], session_id="files", principal=OWNER)

    assert file.read_text(encoding="utf-8") == "Updated."


def test_replacing_or_deleting_waits_for_the_owner(gateway):
    for tool, arguments in (
        ("replace_file", {"path": str(gateway.mine / "Progetti" / "piano.md"), "content": "x"}),
        ("delete_path", {"path": str(gateway.mine / "Progetti" / "piano.md")}),
    ):
        with pytest.raises(ApprovalRequiredError):
            _call(tool, arguments)

    assert (gateway.mine / "Progetti" / "piano.md").read_text(encoding="utf-8") == "# Piano\nPrima riga."
