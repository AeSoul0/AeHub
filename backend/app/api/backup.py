"""
@file backend/app/api/backup.py
@description The encrypted backup of the database, from SISTEMA (Z5, ADR-060).

POST /api/system/backup            the backup file, encrypted with the passphrase given (owner only)
POST /api/system/backup/restore    replace every table with a backup's rows (owner only)

The passphrase travels in the request body only, over the loopback, and is
never stored or written to the log. A restore closes every session, this
one too: the owner signs in again with the access key.
"""

from __future__ import annotations

import asyncio
import json
from typing import Any, Dict

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel

from app.api.guards import require_admin
from app.api.shapes import Shape
from app.core.security import SESSION_COOKIE, Principal, resolve_principal
from app.system import backup

router = APIRouter(prefix="/api/system/backup", tags=["system"])
_ADMIN_ONLY = "Only the owner can back up or restore ÆHub."


class BackupRequest(BaseModel):
    passphrase: str


class BackupRestored(Shape):
    # Rows brought back per table.
    tables: Dict[str, int]
    rows: int


def _audit(principal: Principal, tool_name: str, result: Dict[str, Any]) -> None:
    from app.core.db import SessionLocal
    from app.runtime.audit_chain import append_audit_record

    with SessionLocal() as db:
        append_audit_record(
            db,
            session_id="control-plane",
            principal_id=principal.id,
            workspace_id=principal.workspace_id,
            tool_name=tool_name,
            risk="high",
            decision="ALLOW",
            success=True,
            execution_result=json.dumps(result),
        )


def _make(passphrase: str) -> bytes:
    from app.core.db import SessionLocal
    from app.core.migrations import head_revision

    with SessionLocal() as db:
        return backup.create_backup(db.connection(), passphrase, head_revision())


def _restore(data: bytes, passphrase: str) -> Dict[str, int]:
    from app.core.db import SessionLocal
    from app.core.migrations import head_revision

    with SessionLocal() as db:
        try:
            restored = backup.restore_backup(db.connection(), data, passphrase, head_revision())
        except Exception:
            db.rollback()
            raise
        db.commit()
        return restored


@router.post(
    "",
    response_class=Response,
    responses={200: {"content": {"application/octet-stream": {}}, "description": "The encrypted backup."}},
)
async def make_backup(payload: BackupRequest, principal: Principal = Depends(resolve_principal)) -> Response:
    require_admin(principal, _ADMIN_ONLY)
    if principal.device_id is not None:
        raise HTTPException(status_code=403, detail="Sign in with the owner's access key to manage backups.")
    try:
        backup.check_passphrase(payload.passphrase)
    except backup.BackupError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    data = await asyncio.to_thread(_make, payload.passphrase)
    header = backup.read_header(data)
    await asyncio.to_thread(_audit, principal, "system.backup", {"bytes": len(data), "tables": header["tables"]})
    day = header["created_at"][:10]
    return Response(
        content=data,
        media_type="application/octet-stream",
        headers={
            "Content-Disposition": f'attachment; filename="aehub-backup-{day}.aehub"',
            "Cache-Control": "no-store",
        },
    )


@router.post("/restore", response_model=BackupRestored)
async def restore(
    file: UploadFile = File(...),
    passphrase: str = Form(...),
    confirm: bool = Form(default=False),
    principal: Principal = Depends(resolve_principal),
) -> Any:
    require_admin(principal, _ADMIN_ONLY)
    if principal.device_id is not None:
        raise HTTPException(status_code=403, detail="Sign in with the owner's access key to manage backups.")
    if not confirm:
        raise HTTPException(
            status_code=428, detail="Confirm the restore: every table is replaced and every session closed."
        )

    data = await file.read(backup.MAX_BACKUP_BYTES + 1)
    try:
        restored = await asyncio.to_thread(_restore, data, passphrase)
    except backup.BackupError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    rows = sum(restored.values())
    # The audit of the restored database says it was restored, and by whom.
    await asyncio.to_thread(_audit, principal, "system.restore", {"rows": rows})
    answer = JSONResponse({"tables": restored, "rows": rows})
    answer.delete_cookie(SESSION_COOKIE)
    return answer


__all__ = ["router"]
