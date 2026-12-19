"""
@file tests/support/db_test_data.py
@description Create an independent session and context manager for SQLAlchemy boundary tests.
"""

from __future__ import annotations

from unittest.mock import MagicMock

from app.domain.models.runtime_state import AgentRun as DbAgentRun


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
