"""
@file tests/agent_engine/test_drafts.py
@description The files a model makes are drafts of their chat (roadmap point
12, ADR-112): kept in the conversation's own folder, never written on the
computer by themselves, previewed safely, saved only by Save to computer (or
save_draft on a clear request), never over an existing file.

- names: one safe file name (no folder, no "..", no hidden or reserved
  name, nothing Windows refuses);
- limits per draft and per chat; the same name replaces the model's draft;
- one chat never reaches another's drafts;
- links and devices in a folder are ignored, never followed;
- the sandbox's /tmp/out becomes drafts (Python without Docker);
- create_draft and save_draft through the Tool Gateway; save_draft only on
  a clear request;
- the routes: the caller's own drafts, served with a type that cannot run.
"""

from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.agent_engine.app_access import scope_app_tools
from app.api import drafts as drafts_api
from app.core.runtime_config import replace_stored
from app.core.security import Principal, RoleEnum, resolve_principal
from app.files import drafts
from app.skills import files_skill
from app.skills.files_skill import FilesSkill
from app.workers import sandbox

OWNER = Principal(id="owner", role=RoleEnum.ADMIN, workspace_id="workspace-drafts")
OTHER = Principal(id="other", role=RoleEnum.ADMIN, workspace_id="workspace-drafts")
CHAT = "owner~c-1234abcd"


@pytest.fixture
def home(tmp_path, monkeypatch):
    """A data folder for the drafts, a home with Downloads, an allowed folder."""
    monkeypatch.setenv("AEHUB_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("USERPROFILE", str(tmp_path / "home"))
    (tmp_path / "home" / "Downloads").mkdir(parents=True)
    work = tmp_path / "work"
    work.mkdir()
    monkeypatch.setenv("AEHUB_ALLOWED_DIRS", str(work))
    replace_stored({})
    yield type("Home", (), {"root": tmp_path, "downloads": tmp_path / "home" / "Downloads", "work": work})
    replace_stored({})


def run(coroutine):
    return asyncio.run(coroutine)


# --- Names and limits ---------------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "clean"),
    [
        ("report.md", "report.md"),
        ("../../etc/passwd", "passwd"),
        ("C:\\Users\\me\\notes.txt", "notes.txt"),
        ("a:b*c?.txt", "a_b_c_.txt"),
        ("  spaced name .txt  ", "spaced name .txt"),
        ("CON.txt", "_CON.txt"),
        ("..hidden", "hidden"),
        ("x" * 300 + ".csv", "x" * 116 + ".csv"),
        ("Résumé.md", "Résumé.md"),
    ],
)
def test_a_name_is_one_safe_file_name(raw, clean):
    assert drafts.clean_name(raw) == clean


@pytest.mark.parametrize("raw", ["", "   ", "..", "../", "///"])
def test_an_empty_name_is_refused(raw):
    with pytest.raises(drafts.DraftError, match="file name"):
        drafts.clean_name(raw)


def test_save_list_replace_and_limits(home, monkeypatch):
    first, replaced = drafts.save(CHAT, "report.md", b"# One")
    assert replaced is False and first.kind == "text"
    _, replaced = drafts.save(CHAT, "report.md", b"# Two")
    assert replaced is True
    drafts.save(CHAT, "chart.png", b"\x89PNG....")
    assert [(draft.name, draft.kind) for draft in drafts.list_drafts(CHAT)] == [
        ("chart.png", "image"),
        ("report.md", "text"),
    ]
    assert drafts.read(CHAT, "report.md") == b"# Two"
    # The folder is a hash: no principal or conversation id on the disk.
    assert "owner" not in str(drafts.folder_of(CHAT)) and drafts.folder_of(CHAT).parent == home.root / "data" / "drafts"

    monkeypatch.setattr(drafts, "MAX_DRAFT_BYTES", 10)
    with pytest.raises(drafts.DraftError, match="at most") as big:
        drafts.save(CHAT, "big.txt", b"x" * 11)
    assert big.value.status == 413
    monkeypatch.setattr(drafts, "MAX_DRAFTS", 2)
    with pytest.raises(drafts.DraftError, match="already has 2 drafts"):
        drafts.save(CHAT, "third.txt", b"3")
    # Replacing one is still possible at the limit.
    drafts.save(CHAT, "report.md", b"# 3")
    monkeypatch.setattr(drafts, "MAX_DRAFTS", 100)
    monkeypatch.setattr(drafts, "MAX_CHAT_BYTES", 20)
    with pytest.raises(drafts.DraftError, match="at most 0 MB|can take at most"):
        drafts.save(CHAT, "more.txt", b"y" * 10)


def test_one_chat_never_reaches_another(home):
    drafts.save(CHAT, "mine.txt", b"mine")
    assert drafts.list_drafts("owner~c-other123") == []
    with pytest.raises(drafts.DraftError) as missing:
        drafts.read("owner~c-other123", "mine.txt")
    assert missing.value.status == 404
    for name in ("../mine.txt", "sub/mine.txt", ".writing-x"):
        with pytest.raises(drafts.DraftError):
            drafts.read(CHAT, name)


@pytest.mark.skipif(os.name == "nt", reason="symlinks need privileges on Windows")
def test_links_in_the_folder_are_never_followed(home):
    secret = home.root / "secret.txt"
    secret.write_text("secret")
    drafts.save(CHAT, "real.txt", b"real")
    (drafts.folder_of(CHAT) / "link.txt").symlink_to(secret)
    assert [draft.name for draft in drafts.list_drafts(CHAT)] == ["real.txt"]
    with pytest.raises(drafts.DraftError):
        drafts.read(CHAT, "link.txt")


# --- The sandbox's files --------------------------------------------------------


def test_the_sandbox_output_becomes_drafts(home, monkeypatch):
    out = home.root / "scratch" / "out"
    (out / "charts").mkdir(parents=True)
    (out / "table.csv").write_text("a,b\n1,2\n")
    (out / "charts" / "bars.png").write_bytes(b"\x89PNG")
    (out / "huge.bin").write_bytes(b"0" * 64)
    if os.name != "nt":
        (out / "escape.txt").symlink_to(home.root / "secret.txt")
        os.mkfifo(out / "pipe")
    monkeypatch.setattr(drafts, "MAX_DRAFT_BYTES", 32)

    token = drafts.set_session(CHAT)
    try:
        note = sandbox._collect_drafts(home.root / "scratch")
    finally:
        drafts.reset_session(token)

    assert sorted(draft.name for draft in drafts.list_drafts(CHAT)) == ["charts_bars.png", "table.csv"]
    assert "charts_bars.png" in note and "table.csv" in note
    # Without a conversation, nothing is collected.
    assert sandbox._collect_drafts(home.root / "scratch") == ""


def test_at_most_twenty_files_are_collected(home):
    out = home.root / "out"
    out.mkdir()
    for number in range(30):
        (out / f"f{number:02}.txt").write_text(str(number))
    assert len(drafts.collect(CHAT, out)) == drafts.MAX_COLLECTED


# --- Saving on the computer -------------------------------------------------------


def test_saving_never_replaces_a_file(home):
    drafts.save(CHAT, "report.md", b"draft")
    (home.downloads / "report.md").write_text("mine, older")
    first = drafts.save_to_computer(CHAT, "report.md", home.downloads)
    second = drafts.save_to_computer(CHAT, "report.md", home.downloads)
    assert first.name == "report (1).md" and second.name == "report (2).md"
    assert (home.downloads / "report.md").read_text() == "mine, older"
    assert first.read_bytes() == b"draft"


def test_downloads_or_home(home, monkeypatch, tmp_path):
    assert drafts.downloads_folder() == home.downloads
    bare = tmp_path / "bare"
    bare.mkdir()
    monkeypatch.setenv("HOME", str(bare))
    monkeypatch.setenv("USERPROFILE", str(bare))
    assert drafts.downloads_folder() == bare


# --- The tools ------------------------------------------------------------------------


def test_create_draft_needs_a_conversation(home):
    with pytest.raises(drafts.DraftError, match="belong to a conversation"):
        run(files_skill.create_draft("a.txt", "x"))
    token = drafts.set_session(CHAT)
    try:
        said = run(files_skill.create_draft("notes.md", "# Notes"))
        again = run(files_skill.create_draft("notes.md", "# Notes, better"))
        saved = run(files_skill.save_draft("notes.md"))
    finally:
        drafts.reset_session(token)
    assert said.startswith("Draft made: notes.md") and "not on the computer" in said
    assert again.startswith("Draft updated: notes.md")
    assert (home.downloads / "notes.md").read_text() == "# Notes, better"
    assert str(home.downloads / "notes.md") in saved
    # Nothing in the working folder: a draft is not a file of the computer.
    assert list(home.work.iterdir()) == []


def test_tools_through_the_gateway_keep_drafts_per_conversation(home, agent_infrastructure, monkeypatch):
    from app.runtime.direct_tool import run_tool

    registry = agent_infrastructure.use_skills(FilesSkill())
    monkeypatch.setattr("app.skills.registry.skill_registry", registry)

    made = run(
        run_tool(
            OWNER, "create_draft", {"name": "plan.md", "content": "# Plan"}, session_id=CHAT, run_id="r1", call_id="c1"
        )
    )
    assert made.success is True, made.error
    assert drafts.read(CHAT, "plan.md") == b"# Plan"
    assert drafts.list_drafts("owner") == []

    # save_draft's folder is a path: outside the allowed folders, refused before it runs.
    refused = run(
        run_tool(
            OWNER,
            "save_draft",
            {"name": "plan.md", "folder": str(home.root)},
            session_id=CHAT,
            run_id="r2",
            call_id="c2",
        )
    )
    assert refused.success is False and "outside" in (refused.error or "")
    kept = run(
        run_tool(
            OWNER,
            "save_draft",
            {"name": "plan.md", "folder": str(home.work)},
            session_id=CHAT,
            run_id="r3",
            call_id="c3",
        )
    )
    assert kept.success is True and (home.work / "plan.md").read_text() == "# Plan"


@pytest.mark.parametrize(
    ("request_text", "granted"),
    [
        ("Make me a table of the costs", False),
        ("Prepara una tabella dei costi", False),
        ("Save the report file to my computer", True),
        ("Salva il file report.md nei download", True),
        ("Don't save the file, just show it", False),
    ],
)
def test_save_draft_only_on_a_clear_request(request_text, granted):
    registered = ["create_draft", "save_draft", "read_file"]
    exposed = scope_app_tools(request_text, None, registered, subagent=False, file_writes=True)
    assert ("save_draft" in exposed) is granted
    assert "create_draft" in exposed


# --- The routes -------------------------------------------------------------------------


def client(principal: Principal = OWNER) -> TestClient:
    app = FastAPI()
    app.include_router(drafts_api.router)
    app.dependency_overrides[resolve_principal] = lambda: principal
    return TestClient(app)


def test_routes_list_preview_save_and_delete(home):
    drafts.save(CHAT, "page.html", b"<script>alert(1)</script>")
    drafts.save(CHAT, "chart.png", b"\x89PNG")
    drafts.save(CHAT, "report.pdf", b"%PDF-1.7")
    api = client()

    listed = api.get("/api/conversations/c-1234abcd/drafts").json()
    assert {draft["name"]: draft["kind"] for draft in listed["drafts"]} == {
        "page.html": "text",
        "chart.png": "image",
        "report.pdf": "file",
    }
    assert listed["downloads"] == str(home.downloads) and listed["folders"] == [str(home.work.resolve())]

    page = api.get("/api/conversations/c-1234abcd/drafts/page.html")
    # Shown as its source, never rendered; no script can run.
    assert page.headers["content-type"].startswith("text/plain")
    assert page.headers["x-content-type-options"] == "nosniff"
    assert "sandbox" in page.headers["content-security-policy"]
    assert api.get("/api/conversations/c-1234abcd/drafts/chart.png").headers["content-type"] == "image/png"
    pdf = api.get("/api/conversations/c-1234abcd/drafts/report.pdf")
    assert pdf.headers["content-type"] == "application/octet-stream"
    assert pdf.headers["content-disposition"].startswith("attachment")

    saved = api.post("/api/conversations/c-1234abcd/drafts/report.pdf/save", json={}).json()
    assert saved["path"] == str(home.downloads / "report.pdf")
    chosen = api.post("/api/conversations/c-1234abcd/drafts/report.pdf/save", json={"folder": str(home.work)}).json()
    assert chosen["path"] == str(home.work.resolve() / "report.pdf")
    outside = api.post("/api/conversations/c-1234abcd/drafts/report.pdf/save", json={"folder": str(home.root)})
    assert outside.status_code == 400

    assert api.delete("/api/conversations/c-1234abcd/drafts/page.html").json() == {"removed": "page.html"}
    assert api.get("/api/conversations/c-1234abcd/drafts/page.html").status_code == 404


def test_routes_reach_only_the_callers_drafts(home):
    drafts.save(CHAT, "mine.txt", b"mine")
    drafts.save("owner", "own-session.txt", b"own")
    assert client(OTHER).get("/api/conversations/c-1234abcd/drafts").json()["drafts"] == []
    assert client(OTHER).get("/api/conversations/c-1234abcd/drafts/mine.txt").status_code == 404
    assert [draft["name"] for draft in client().get("/api/conversations/_/drafts").json()["drafts"]] == [
        "own-session.txt"
    ]
    assert client().get("/api/conversations/not%20an%20id/drafts").status_code == 404
    assert client().get("/api/conversations/c-1234abcd/drafts/..%2Fmine.txt").status_code == 404


def test_the_model_is_told_where_python_files_go(monkeypatch):
    from app.skills.sandbox_skill import SandboxSkill

    monkeypatch.setattr(
        SandboxSkill,
        "tools",
        property(lambda self: [__import__("app.skills.sandbox_skill", fromlist=["x"]).execute_python_code]),
    )
    described = SandboxSkill().get_tool_metadata()["execute_python_code"].description
    assert "/tmp/out" in described and "drafts" in described


def test_json_of_a_draft_list_is_stable(home):
    drafts.save(CHAT, "a.json", json.dumps({"a": 1}).encode())
    assert Path(drafts.folder_of(CHAT) / "a.json").read_text() == '{"a": 1}'
