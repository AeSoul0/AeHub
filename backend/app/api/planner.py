"""
@file backend/app/api/planner.py
@description The exchange of the month's expenses with the ÆPlan app (ADR-122).

POST /api/v1/planner/sync   the device's changes in, this computer's out.

The device signs in with its own key (POST /api/v1/session, ADR-089).
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Annotated, Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy.orm import Session as DBSession

from app.api.guards import require_admin
from app.api.shapes import Shape
from app.core.db import get_db
from app.core.security import Principal, resolve_principal
from app.planner.records import Kind, RecordId, checked
from app.planner.store import Change, sync

router = APIRouter(prefix="/api/v1/planner", tags=["planner"])

MAX_CHANGES = 1000
# Milliseconds since 1970, up to the year 9999.
Millis = Annotated[int, Field(strict=True, ge=0, le=253_402_300_799_999)]


class RecordChange(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: RecordId
    kind: Kind
    # None: the record was deleted.
    data: Optional[Dict[str, Any]]
    changed_at: Millis

    @model_validator(mode="after")
    def _right_data(self) -> "RecordChange":
        if self.data is not None:
            self.data = checked(self.id, self.kind, self.data)
        return self


class SyncRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # The `rev` of the last reply; 0 the first time.
    since: Annotated[int, Field(strict=True, ge=0, le=2**62)]
    changes: List[RecordChange] = Field(max_length=MAX_CHANGES)


class RecordState(Shape):
    id: str
    kind: Kind
    data: Optional[Dict[str, Any]]
    changed_at: int


class SyncReply(Shape):
    rev: int
    # Records not deleted, so a device can tell that it misses some.
    count: int
    # Ask again from `rev`: there are more changes.
    more: bool
    changes: List[RecordState]


@router.post("/sync", response_model=SyncReply)
def sync_planner(
    body: SyncRequest,
    response: Response,
    principal: Principal = Depends(resolve_principal),
    db: DBSession = Depends(get_db),
) -> SyncReply:
    from app.skills.planner_skill import refresh_planner_tools

    require_admin(principal, "Only the owner can read the expenses.")
    changes = [
        Change(change.id, change.kind, change.data, datetime.fromtimestamp(change.changed_at / 1000, timezone.utc))
        for change in body.changes
    ]
    try:
        result = sync(db, principal.workspace_id, body.since, changes)
    except ValueError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="A record cannot change its kind.") from exc

    refresh_planner_tools()
    response.headers["Cache-Control"] = "no-store"
    return SyncReply(
        rev=result.rev,
        count=result.count,
        more=result.more,
        changes=[
            RecordState.model_validate(
                {
                    "id": row.id,
                    "kind": row.kind,
                    "data": row.data,
                    "changed_at": round(row.changed_at.timestamp() * 1000),
                }
            )
            for row in result.changes
        ],
    )
