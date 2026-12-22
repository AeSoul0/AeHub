"""
@file backend/app/api/drafts.py
@description The drafts of a conversation (roadmap point 12, ADR-112): the
files a model made, kept in the chat until the owner saves them.

GET    /api/conversations/{id}/drafts               the drafts, newest first
GET    /api/conversations/{id}/drafts/{name}        the draft itself, for the
                                                    preview or a download
POST   /api/conversations/{id}/drafts/{name}/save   Save to computer: into the
                                                    Downloads folder or an
                                                    allowed folder, never over
                                                    a file
DELETE /api/conversations/{id}/drafts/{name}        delete a draft

{id} is a conversation of the caller ("_" for their own session): only the
caller's own drafts are reached. A draft is served with a type that cannot
run in the page: text as text/plain, the four image types as images,
anything else as an attachment, always with nosniff and a sandboxing CSP
(an .html or .svg draft is shown as its source, never rendered).
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel, Field

from app.agents.orchestrator import command_id_of, conversation_session
from app.api.guards import http_errors
from app.api.shapes import Shape
from app.core.guardrails import GuardrailException, allowed_directories, validate_path
from app.core.security import Principal, resolve_principal
from app.files import drafts

router = APIRouter(prefix="/api/conversations", tags=["conversations"])

OWN_SESSION = "_"


class DraftView(Shape):
    name: str
    size: int
    modified: float
    # "text" and "image" have a preview; "file" is only saved.
    kind: str
    mime: str


class DraftList(Shape):
    drafts: List[DraftView]
    # Where Save to computer puts a draft when no folder is chosen.
    downloads: str
    # The other folders a draft can be saved into (AEHUB_AGENT_FOLDERS).
    folders: List[str]


class SaveRequest(BaseModel):
    folder: Optional[str] = Field(default=None, max_length=1024)


class SavedDraft(Shape):
    path: str


class RemovedDraft(Shape):
    removed: str


def _session(principal: Principal, conversation_id: str) -> str:
    if conversation_id == OWN_SESSION:
        return conversation_session(principal.id, "")
    if not command_id_of(conversation_id):
        raise HTTPException(status_code=404, detail="No such conversation.")
    return conversation_session(principal.id, conversation_id)


def _view(draft: drafts.Draft) -> Dict[str, Any]:
    return {"name": draft.name, "size": draft.size, "modified": draft.modified, "kind": draft.kind, "mime": draft.mime}


@router.get("/{conversation_id}/drafts", response_model=DraftList)
async def list_drafts(conversation_id: str, principal: Principal = Depends(resolve_principal)) -> Dict[str, Any]:
    session = _session(principal, conversation_id)
    found = await asyncio.to_thread(drafts.list_drafts, session)
    return {
        "drafts": [_view(draft) for draft in found],
        "downloads": str(drafts.downloads_folder()),
        "folders": [str(folder) for folder in allowed_directories()],
    }


@router.get("/{conversation_id}/drafts/{name}")
async def get_draft(conversation_id: str, name: str, principal: Principal = Depends(resolve_principal)) -> Response:
    session = _session(principal, conversation_id)
    with http_errors(drafts.DraftError):
        body = await asyncio.to_thread(drafts.read, session, name)
    kind, mime = drafts.kind_of(name)
    headers = {
        "X-Content-Type-Options": "nosniff",
        "Content-Security-Policy": "sandbox; default-src 'none'",
        "Cache-Control": "no-store",
    }
    if kind == "file":
        # Never shown in the page: only downloaded.
        mime = "application/octet-stream"
        headers["Content-Disposition"] = f"attachment; filename*=UTF-8''{_quoted(name)}"
    return Response(content=body, media_type=mime, headers=headers)


def _quoted(name: str) -> str:
    from urllib.parse import quote

    return quote(name, safe="")


def _folder(raw: Optional[str]) -> Path:
    if not raw or not raw.strip():
        return drafts.downloads_folder()
    try:
        return validate_path(raw.strip())
    except GuardrailException as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/{conversation_id}/drafts/{name}/save", response_model=SavedDraft)
async def save_draft(
    conversation_id: str, name: str, request: SaveRequest, principal: Principal = Depends(resolve_principal)
) -> Dict[str, str]:
    session = _session(principal, conversation_id)
    folder = _folder(request.folder)
    try:
        with http_errors(drafts.DraftError):
            saved = await asyncio.to_thread(drafts.save_to_computer, session, name, folder)
    except OSError as exc:
        detail = exc.strerror or str(exc)
        raise HTTPException(status_code=500, detail=f"The draft could not be saved: {detail}") from exc
    return {"path": str(saved)}


@router.delete("/{conversation_id}/drafts/{name}", response_model=RemovedDraft)
async def delete_draft(
    conversation_id: str, name: str, principal: Principal = Depends(resolve_principal)
) -> Dict[str, str]:
    session = _session(principal, conversation_id)
    with http_errors(drafts.DraftError):
        await asyncio.to_thread(drafts.delete, session, name)
    return {"removed": name}


__all__ = ["router"]
