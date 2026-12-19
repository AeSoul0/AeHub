"""
@file tests/support/db_test_data.py
@description Isolated SQLAlchemy sessions for database and boundary tests.
"""

from __future__ import annotations

from contextlib import contextmanager
from unittest.mock import MagicMock

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.domain.models.identity import Base
from app.domain.models.runtime_state import AgentRun as DbAgentRun


@contextmanager
def memory_database(*models, autoflush=False):
    """Share one in-memory database with worker threads for the lifetime of a test."""
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    try:
        Base.metadata.create_all(engine, tables=[model.__table__ for model in models])
        yield sessionmaker(bind=engine, autoflush=autoflush)
    finally:
        engine.dispose()


def mock_session():
    """
    Build a mocked SQLAlchemy session context.
    """
    session = MagicMock()
    context = MagicMock()
    context.__enter__.return_value = session
    context.__exit__.return_value = False
    return context, session


def run_row(db_session_factory, run_id: str) -> DbAgentRun:
    """Reload the durable run independently of the session that last wrote it."""
    with db_session_factory() as db:
        return db.query(DbAgentRun).filter(DbAgentRun.id == run_id).one()
