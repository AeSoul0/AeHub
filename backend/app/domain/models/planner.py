"""
@file backend/app/domain/models/planner.py
@description The month's expenses shared with the ÆPlan app (ADR-122).
"""

from datetime import datetime
from typing import Any

from sqlalchemy import JSON, BigInteger, Index, String
from sqlalchemy.orm import Mapped, mapped_column

from app.core.clock import UTCDateTime
from app.domain.models.identity import Base


class PlannerBook(Base):
    """One per workspace: the number of its last change, and the row writers lock."""

    __tablename__ = "planner_books"

    workspace_id: Mapped[str] = mapped_column(String, primary_key=True)
    rev: Mapped[int] = mapped_column(BigInteger, default=0)


class PlannerRecord(Base):
    """
    A category, a budget, a planned item, an expense or a quick expense. A
    deleted one stays without data, so a device that was away learns of it.
    """

    __tablename__ = "planner_records"
    __table_args__ = (Index("ix_planner_records_rev", "workspace_id", "rev"),)

    workspace_id: Mapped[str] = mapped_column(String, primary_key=True)
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    kind: Mapped[str] = mapped_column(String(16))
    data: Mapped[dict[str, Any] | None] = mapped_column(JSON(none_as_null=True))
    # The book's number when it last changed here: what a device asks from.
    rev: Mapped[int] = mapped_column(BigInteger)
    # When the owner or Aurora made the change: of two, the later one stays.
    changed_at: Mapped[datetime] = mapped_column(UTCDateTime)
