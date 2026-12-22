"""
@file backend/app/domain/models/runtime_state.py
@description SQLAlchemy persistence models for native Agent Runtime state.

This module provides durable records for:
- Agent Runtime execution state,
- tool idempotency results,
- principal execution budgets.

Security invariant:
principal_id is an explicit identity binding and must never be implicitly
replaced by a generic system identity.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Optional

from sqlalchemy import Float, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.clock import UTCDateTime, utc_now
from app.domain.models.identity import Base

# NATIVE AGENT RUN


class AgentRun(Base):
    """
    Durable persistence record for a native Agent Runtime execution.

    The input_data column stores the complete serialized AgentRun snapshot.
    """

    __tablename__ = "agent_runs"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=lambda: str(uuid.uuid4()))

    session_id: Mapped[str] = mapped_column(String, nullable=False, index=True)

    principal_id: Mapped[str] = mapped_column(String, nullable=False)

    role: Mapped[str] = mapped_column(String, nullable=False, default="agent")

    input_data: Mapped[str] = mapped_column(Text, nullable=False)

    status: Mapped[str] = mapped_column(String, nullable=False, default="queued", index=True)

    result: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    error: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now, nullable=False)

    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now, onupdate=utc_now, nullable=False)


# IDEMPOTENCY STATE


class IdempotencyKey(Base):
    """
    Durable storage for idempotent tool execution results.

    Expired entries are removed by IdempotencyManager during lookup.
    """

    __tablename__ = "idempotency_keys"

    key: Mapped[str] = mapped_column(String, primary_key=True)

    result: Mapped[str] = mapped_column(Text, nullable=False)

    expires_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, index=True)


# PRINCIPAL BUDGET


class Budget(Base):
    """
    Durable execution budget scoped to one principal.

    consumed_budget tracks cumulative usage while max_budget represents the
    configured spending ceiling.
    """

    __tablename__ = "budgets"

    principal_id: Mapped[str] = mapped_column(String, primary_key=True)

    max_budget: Mapped[float] = mapped_column(Float, nullable=False)

    consumed_budget: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)

    currency: Mapped[str] = mapped_column(String, nullable=False, default="USD")


# MONTHLY MODEL SPEND


class MonthlySpend(Base):
    """
    Model spend (USD) of one principal in one calendar month (YYYY-MM).

    A separate table, as was the rule before migrations (D1, ADR-031).
    """

    __tablename__ = "monthly_spend"

    principal_id: Mapped[str] = mapped_column(String, primary_key=True)

    period: Mapped[str] = mapped_column(String(7), primary_key=True)

    spent: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)

    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now, onupdate=utc_now, nullable=False)


__all__ = ["AgentRun", "IdempotencyKey", "Budget", "MonthlySpend"]
