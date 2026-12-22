"""
@file tests/unit/test_approval_idempotency.py
@description Unit tests for durable approval and idempotency services.

Approval lookups use isolated SQLite. Idempotency tests mock the session boundary.
"""

from datetime import timedelta
from unittest.mock import patch

import pytest
from db_test_data import memory_database, mock_session

from app.agent_engine.approval.manager import ApprovalManager
from app.agent_engine.state.idempotency import IdempotencyManager
from app.core.clock import utc_now
from app.domain.models.audit import ApprovalRecord
from app.domain.models.runtime_state import IdempotencyKey


def test_argument_hash_is_deterministic() -> None:
    """
    Equivalent argument dictionaries must produce the same hash.
    """
    first = ApprovalManager.argument_hash({"b": 2, "a": 1})
    second = ApprovalManager.argument_hash({"a": 1, "b": 2})

    assert first == second
    assert len(first) == 64


CALL = {
    "session_id": "session-1",
    "workspace_id": "workspace-1",
    "principal_id": "principal-1",
    "run_id": "run-1",
    "tool_name": "dangerous_tool",
    "arguments": {"value": 1},
}


@pytest.fixture
def approvals(monkeypatch):
    with memory_database(ApprovalRecord) as factory:
        monkeypatch.setattr("app.agent_engine.approval.manager.SessionLocal", factory)
        yield factory


def allow(approvals, approval_id, expires_at):
    # Seed the row independently so the lookup must use the right column names.
    with approvals() as db:
        db.add(
            ApprovalRecord(
                id=approval_id,
                session_id=CALL["session_id"],
                workspace_id=CALL["workspace_id"],
                requested_by=CALL["principal_id"],
                run_id=CALL["run_id"],
                tool=CALL["tool_name"],
                arguments_hash=ApprovalManager.argument_hash(CALL["arguments"]),
                risk="high",
                expires_at=expires_at,
                decision="ALLOW",
            )
        )
        db.commit()


@pytest.mark.asyncio
async def test_missing_approval_is_not_approved(approvals) -> None:
    assert await ApprovalManager.check_approval_status(**CALL) == "NONE"


@pytest.mark.asyncio
async def test_approved_execution_requires_exact_context(approvals) -> None:
    allow(approvals, "approval-1", utc_now() + timedelta(hours=1))
    assert await ApprovalManager.check_approval_status(**CALL) == "APPROVED"


@pytest.mark.asyncio
async def test_expired_approval_is_not_authorized(approvals) -> None:
    allow(approvals, "approval-2", utc_now() - timedelta(minutes=1))
    assert await ApprovalManager.check_approval_status(**CALL) == "EXPIRED"


@pytest.mark.asyncio
async def test_idempotency_result_is_persisted() -> None:
    """
    Saving an idempotency result must create a durable DB record.
    """
    context, db = mock_session()

    db.query.return_value.filter.return_value.first.return_value = None

    with patch("app.agent_engine.state.idempotency.SessionLocal", return_value=context):
        IdempotencyManager.save_result("idem-1", {"status": "ok"})

    db.add.assert_called_once()
    db.commit.assert_called_once()

    created = db.add.call_args.args[0]

    assert isinstance(created, IdempotencyKey)
    assert created.key == "idem-1"
    assert created.result == '{"status": "ok"}'


def test_idempotency_expiry_is_a_cache_miss() -> None:
    """
    Expired records must be deleted and treated as absent.
    """
    context, db = mock_session()

    expired = IdempotencyKey(key="idem-expired", result='{"status":"ok"}', expires_at=utc_now() - timedelta(seconds=1))

    db.query.return_value.filter.return_value.first.return_value = expired

    with patch("app.agent_engine.state.idempotency.SessionLocal", return_value=context):
        result = IdempotencyManager.get_result("idem-expired")

    assert result is None
    db.delete.assert_called_once_with(expired)
    db.commit.assert_called_once()


def test_idempotency_returns_json_result() -> None:
    """
    A valid non-expired record must return its decoded result.
    """
    context, db = mock_session()

    valid = IdempotencyKey(
        key="idem-valid", result='{"status":"ok","value":42}', expires_at=utc_now() + timedelta(hours=1)
    )

    db.query.return_value.filter.return_value.first.return_value = valid

    with patch("app.agent_engine.state.idempotency.SessionLocal", return_value=context):
        result = IdempotencyManager.get_result("idem-valid")

    assert result == {"status": "ok", "value": 42}
