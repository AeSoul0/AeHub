"""
@file backend/app/planner/store.py
@description The planner's records in the database and their exchange with
the owner's devices (ADR-122).

Every change gets the next number of the workspace's book. A device sends
what changed on it and the last number it has seen, and gets back what
changed here since. When both changed the same record, the later change
stays. The book's row is locked while a change is numbered, so two writers
never share a number and a device never skips one.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any, Dict, List, Optional, Sequence, Set

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session as DBSession

from app.core.clock import utc_now
from app.domain.models.planner import PlannerBook, PlannerRecord

# Records in one reply; `more` asks the device to come back for the rest.
PAGE = 1000


@dataclass(frozen=True)
class Change:
    """A record as it should be; `data` is None when it was deleted."""

    id: str
    kind: str
    data: Optional[Dict[str, Any]]
    changed_at: datetime


@dataclass(frozen=True)
class SyncResult:
    rev: int
    count: int
    more: bool
    changes: List[PlannerRecord]


def _locked_book(db: DBSession, workspace_id: str) -> PlannerBook:
    wanted = (
        select(PlannerBook)
        .where(PlannerBook.workspace_id == workspace_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    book = db.scalar(wanted)
    if book is None:
        try:
            with db.begin_nested():
                db.add(PlannerBook(workspace_id=workspace_id, rev=0))
        except IntegrityError:
            # Another device's first exchange made it a moment ago.
            pass
        book = db.scalars(wanted).one()
    return book


def _write(db: DBSession, book: PlannerBook, change: Change, now: datetime) -> bool:
    """Number and keep a change; False when the record here is newer."""
    # A device whose clock runs ahead must not win against later changes.
    changed_at = min(change.changed_at, now)
    row = db.get(PlannerRecord, (book.workspace_id, change.id), populate_existing=True)
    if row is not None:
        if row.changed_at > changed_at:
            return False
        if row.kind != change.kind:
            raise ValueError(f"'{change.id}' is a {row.kind}")
        if row.data == change.data:
            # The same change again, after a lost reply: nothing to tell anyone.
            return True
    book.rev += 1
    if row is None:
        row = PlannerRecord(workspace_id=book.workspace_id, id=change.id, kind=change.kind)
        db.add(row)
    row.data = change.data
    row.rev = book.rev
    row.changed_at = changed_at
    db.flush()
    return True


def sync(db: DBSession, workspace_id: str, since: int, changes: Sequence[Change]) -> SyncResult:
    now = utc_now()
    book = _locked_book(db, workspace_id)
    if since > book.rev:
        # A database restored from a backup, or another ÆHub: start over.
        since = 0
    accepted: Set[str] = {change.id for change in changes if _write(db, book, change, now)}

    rows = list(
        db.scalars(
            select(PlannerRecord)
            .where(PlannerRecord.workspace_id == workspace_id, PlannerRecord.rev > since)
            .order_by(PlannerRecord.rev)
            .limit(PAGE + 1)
        )
    )
    more = len(rows) > PAGE
    rows = rows[:PAGE]
    count = db.scalar(
        select(func.count())
        .select_from(PlannerRecord)
        .where(PlannerRecord.workspace_id == workspace_id, PlannerRecord.data.is_not(None))
    )
    result = SyncResult(
        rev=rows[-1].rev if more else book.rev,
        count=count or 0,
        more=more,
        changes=[row for row in rows if row.id not in accepted],
    )
    for row in result.changes:
        db.expunge(row)
    db.commit()
    return result


def write(db: DBSession, workspace_id: str, records: Sequence[tuple[str, str, Optional[Dict[str, Any]]]]) -> None:
    """Changes made on this computer, now: (id, kind, data)."""
    now = utc_now()
    book = _locked_book(db, workspace_id)
    for record_id, kind, data in records:
        _write(db, book, Change(record_id, kind, data, now), now)
    db.commit()


def live_records(db: DBSession, workspace_id: str) -> List[PlannerRecord]:
    return list(
        db.scalars(
            select(PlannerRecord)
            .where(PlannerRecord.workspace_id == workspace_id, PlannerRecord.data.is_not(None))
            .order_by(PlannerRecord.id)
        )
    )


def in_use() -> bool:
    """True once a device has sent its expenses: until then Aurora has no planner tools."""
    from app.core.db import SessionLocal

    with SessionLocal() as db:
        return db.scalar(select(PlannerBook.workspace_id).limit(1)) is not None


__all__ = ["Change", "PAGE", "SyncResult", "in_use", "live_records", "sync", "write"]
