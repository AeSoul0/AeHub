"""
@file backend/app/api/documents.py
@description Document index of the working folder (roadmap M13, extended in
F6, ADR-027).

GET  /api/documents           indexed files of the caller's workspace, the
                              folder, the size limit and the totals
POST /api/documents/sync      bring the index in line with the folder now
GET  /api/documents/index     the background indexing: state and progress
POST /api/documents/index     start indexing in the background (Z7, ADR-069)
DELETE /api/documents/index   stop it after the current file
POST /api/documents/upload    put a file in the working folder (admin), then
                              sync
GET  /api/documents/search    search the index, for the DOCUMENTI page
GET  /api/documents/passage   the text a citation [doc: path#location]
                              points to, for the answers that cite it
GET  /api/documents/browse    a folder inside the allowed folders, for the
                              Nucleo's own file picker: sub-folders and the
                              files a command can attach

The agent searches through its `search_documents` tool; what these routes
return goes to the user's screen only, never to a model. They read file
names and contents of the working folder, so they need the same
FILESYSTEM_ACCESS permission as the tool. An upload is written to the audit
chain before the file is written.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
from typing import Any, Dict, List, Literal, Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile

from app.api.guards import require_admin
from app.api.shapes import Shape
from app.core.guardrails import GuardrailException
from app.core.security import ROLE_PERMISSIONS, Permission, Principal, resolve_principal
from app.documents import background, ocr
from app.documents.browse import browse
from app.documents.index import SUPPORTED_SUFFIXES, DocumentIndex, max_file_bytes

router = APIRouter(prefix="/api/documents", tags=["documents"])


class Folder(Shape):
    path: str
    exists: bool


class DocumentFileInfo(Shape):
    path: str
    size: int
    chunks: Optional[int]
    error: Optional[str]
    indexed_at: Optional[str]


class DocumentTotals(Shape):
    files: int
    chunks: int
    errors: int


class OcrState(Shape):
    """OCR of scanned PDFs (ADR-071): the setting, and whether Tesseract is installed."""

    enabled: bool
    available: bool


class DocumentsView(Shape):
    root: str
    root_exists: bool
    # The agents' folders indexed too (N3).
    folders: List[Folder]
    files: List[DocumentFileInfo]
    max_file_mb: float
    suffixes: List[str]
    totals: DocumentTotals
    stale_vectors: int
    ocr: OcrState


class FailedFile(Shape):
    path: str
    error: str


class SyncReport(Shape):
    """One sync; `pending` counts changed files left for the next one."""

    root: str
    root_exists: bool
    folders: List[str]
    added: List[str]
    updated: List[str]
    removed: List[str]
    failed: List[FailedFile]
    unchanged: int
    pending: int
    truncated: bool
    busy: bool = False


class IndexProgress(Shape):
    """The background indexing of the caller's workspace (ADR-069)."""

    state: Literal["idle", "running", "done", "failed", "cancelled"]
    done: int
    total: int
    current: Optional[str]
    started_at: Optional[str]
    finished_at: Optional[str]
    report: Optional[SyncReport]
    error: Optional[str]


class Uploaded(Shape):
    path: str
    sync: SyncReport


class DocumentHit(Shape):
    path: str
    locator: str
    citation: str
    content: str
    score: float


class DocumentHits(Shape):
    hits: List[DocumentHit]


class Passage(Shape):
    path: str
    locator: str
    content: str


class BrowseEntry(Shape):
    name: str
    path: str
    # None for a folder.
    size: Optional[int]


class BrowseView(Shape):
    """One folder for the Nucleo's file picker; without `path`, the allowed folders."""

    path: Optional[str]
    parent: Optional[str]
    folders: List[BrowseEntry]
    files: List[BrowseEntry]
    truncated: bool


def _index(principal: Principal) -> DocumentIndex:
    if Permission.FILESYSTEM_ACCESS not in ROLE_PERMISSIONS.get(principal.role, []):
        raise HTTPException(status_code=403, detail="Reading the working folder needs file access.")

    return DocumentIndex(workspace_id=principal.workspace_id)


@router.get("", response_model=DocumentsView)
async def list_documents(principal: Principal = Depends(resolve_principal)) -> Dict[str, Any]:
    index = _index(principal)
    files = await asyncio.to_thread(index.files)

    return {
        "root": str(index.root),
        "root_exists": index.root.is_dir(),
        # The agents' folders indexed too (N3), with whether each exists.
        "folders": [{"path": str(folder), "exists": folder.is_dir()} for folder in index.folders],
        "files": files,
        "max_file_mb": round(max_file_bytes() / (1024 * 1024), 2),
        "suffixes": sorted(SUPPORTED_SUFFIXES),
        "totals": {
            "files": len(files),
            "chunks": sum(item["chunks"] or 0 for item in files),
            "errors": sum(1 for item in files if item["error"]),
        },
        "stale_vectors": await asyncio.to_thread(index.stale_vectors),
        "ocr": {"enabled": ocr.ocr_enabled(), "available": ocr.tesseract_path() is not None},
    }


@router.post("/sync", response_model=SyncReport)
async def sync_documents(principal: Principal = Depends(resolve_principal)) -> Dict[str, Any]:
    report = await asyncio.to_thread(_index(principal).sync, wait=False)

    return report.to_dict()


@router.get("/index", response_model=IndexProgress)
async def index_progress(principal: Principal = Depends(resolve_principal)) -> Dict[str, Any]:
    _index(principal)
    return background.status(principal.workspace_id).to_dict()


@router.post("/index", response_model=IndexProgress)
async def start_indexing(principal: Principal = Depends(resolve_principal)) -> Dict[str, Any]:
    _index(principal)
    return background.start(principal.workspace_id).to_dict()


@router.delete("/index", response_model=IndexProgress)
async def stop_indexing(principal: Principal = Depends(resolve_principal)) -> Dict[str, Any]:
    _index(principal)
    return background.cancel(principal.workspace_id).to_dict()


@router.post("/upload", response_model=Uploaded)
async def upload_document(
    file: UploadFile = File(...), replace: bool = Form(default=False), principal: Principal = Depends(resolve_principal)
) -> Dict[str, Any]:
    from app.core.db import SessionLocal
    from app.runtime.audit_chain import append_audit_record

    index = _index(principal)

    require_admin(principal, "Only an admin can add files to the working folder.")

    limit = max_file_bytes()
    data = await file.read(limit + 1)

    if len(data) > limit:
        raise HTTPException(status_code=413, detail="The file is larger than the document size limit.")

    # Checked before the audit entry, so a refused name is not recorded as
    # allowed; save_upload checks again right before writing.
    try:
        await asyncio.to_thread(index.upload_target, file.filename or "", len(data), replace)
    except FileExistsError as exc:
        raise HTTPException(status_code=409, detail="A file with this name is already in the working folder.") from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    def audit_upload() -> None:
        with SessionLocal() as db:
            append_audit_record(
                db,
                session_id="control-plane",
                principal_id=principal.id,
                workspace_id=principal.workspace_id,
                tool_name="document.upload",
                risk="medium",
                decision="ALLOW",
                success=True,
                execution_result=json.dumps(
                    {
                        "name": file.filename,
                        "size": len(data),
                        "sha256": hashlib.sha256(data).hexdigest(),
                        "replace": replace,
                    },
                    sort_keys=True,
                ),
            )

    # A synchronous database write: off the event loop.
    await asyncio.to_thread(audit_upload)

    try:
        path = await asyncio.to_thread(index.save_upload, file.filename or "", data, replace)
    except FileExistsError as exc:
        raise HTTPException(status_code=409, detail="A file with this name is already in the working folder.") from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    report = await asyncio.to_thread(index.sync, wait=False)

    return {"path": path, "sync": report.to_dict()}


@router.get("/search", response_model=DocumentHits)
async def search_documents(
    q: str = Query(min_length=1, max_length=500),
    limit: int = Query(default=10, ge=1, le=50),
    principal: Principal = Depends(resolve_principal),
) -> Dict[str, Any]:
    hits = await asyncio.to_thread(_index(principal).search, q, limit)

    return {"hits": [hit.to_dict() for hit in hits]}


@router.get("/passage", response_model=Passage)
async def citation_passage(
    path: str = Query(min_length=1, max_length=1024),
    locator: str = Query(pattern=r"^(L\d+-\d+|p\d+)$"),
    principal: Principal = Depends(resolve_principal),
) -> Dict[str, Any]:
    content = await asyncio.to_thread(_index(principal).passage, path, locator)

    if content is None:
        raise HTTPException(status_code=404, detail="This citation is not in the document index.")

    return {"path": path, "locator": locator, "content": content}


@router.get("/browse", response_model=BrowseView)
async def browse_folder(
    path: str = Query(default="", max_length=1024), principal: Principal = Depends(resolve_principal)
) -> Dict[str, Any]:
    """
    A folder for the Nucleo's file picker (the + of the dock): the same
    folders and refusals as the file tools (validate_path), only the files a
    command can attach. Names and sizes only, for the user's screen.
    """
    _index(principal)
    try:
        return await asyncio.to_thread(browse, path)
    except GuardrailException as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except (FileNotFoundError, NotADirectoryError) as exc:
        raise HTTPException(status_code=404, detail="This folder does not exist.") from exc
