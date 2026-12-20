"""
@file tests/agent_engine/test_folder_picker.py
@description The Nucleo's own file picker: GET /api/documents/browse lists the
allowed folders with the file tools' refusals, and a file chosen there is
read by the backend from its path as an attachment (file_paths).
"""

from __future__ import annotations

import base64
from pathlib import Path

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from app.agents.command.attachments import read_attachments
from app.api import documents as documents_api
from app.core.security import Principal, RoleEnum, resolve_principal

ADMIN = Principal(id="owner", role=RoleEnum.ADMIN, workspace_id="workspace-picker")
GUEST = Principal(id="guest", role=RoleEnum.GUEST, workspace_id="workspace-picker")
PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jRroAAAAASUVORK5CYII=")


@pytest.fixture
def folder(tmp_path, monkeypatch) -> Path:
    root = tmp_path / "workspace"
    (root / "Reports").mkdir(parents=True)
    (root / ".secrets").mkdir()
    (root / "notes.md").write_bytes(b"# Plan\nShip 1.1.0.\n")
    (root / "photo.png").write_bytes(PNG)
    (root / "tool.exe").write_bytes(b"MZ")
    (root / ".env").write_text("KEY=1", encoding="utf-8")
    (root / "Reports" / "q4.csv").write_text("a,b\n1,2\n", encoding="utf-8")
    monkeypatch.setenv("AEHUB_ALLOWED_DIRS", str(root))
    monkeypatch.setenv("AEHUB_AGENT_FOLDERS", "")
    return root.resolve()


def _client(principal: Principal = ADMIN) -> TestClient:
    app = FastAPI()
    app.include_router(documents_api.router)
    app.dependency_overrides[resolve_principal] = lambda: principal
    return TestClient(app)


def test_browse_starts_at_the_allowed_folders_and_lists_only_attachable_files(folder):
    roots = _client().get("/api/documents/browse").json()
    assert roots["path"] is None and [entry["path"] for entry in roots["folders"]] == [str(folder)]

    view = _client().get("/api/documents/browse", params={"path": str(folder)}).json()
    assert view["parent"] is None
    assert [entry["name"] for entry in view["folders"]] == ["Reports"]
    assert [(entry["name"], entry["size"]) for entry in view["files"]] == [("notes.md", 19), ("photo.png", len(PNG))]

    inner = _client().get("/api/documents/browse", params={"path": str(folder / "Reports")}).json()
    assert inner["parent"] == str(folder)
    assert [entry["name"] for entry in inner["files"]] == ["q4.csv"]


@pytest.mark.parametrize("target", ["{root}/..", "{root}/.secrets", "/etc"])
def test_browse_refuses_what_the_file_tools_refuse(folder, target):
    response = _client().get("/api/documents/browse", params={"path": target.format(root=folder)})
    assert response.status_code == 403


def test_browse_needs_file_access(folder):
    assert _client(GUEST).get("/api/documents/browse").status_code == 403


async def test_a_picked_file_is_read_from_its_path(folder):
    attachments = await read_attachments([], (), ADMIN, [str(folder / "notes.md"), str(folder / "photo.png")])

    assert attachments[0]["name"] == "notes.md" and "Ship 1.1.0." in attachments[0]["text"]
    assert attachments[1]["media_type"] == "image/png"


@pytest.mark.parametrize(
    "path,code", [("{root}/.env", 403), ("/etc/hostname", 403), ("{root}/tool.exe", 422), ("{root}/missing.md", 404)]
)
async def test_a_picked_file_keeps_the_guardrails(folder, path, code):
    with pytest.raises(HTTPException) as error:
        await read_attachments([], (), ADMIN, [path.format(root=folder)])
    assert error.value.status_code == code


async def test_a_picked_file_needs_file_access(folder):
    with pytest.raises(HTTPException) as error:
        await read_attachments([], (), GUEST, [str(folder / "notes.md")])
    assert error.value.status_code == 403
