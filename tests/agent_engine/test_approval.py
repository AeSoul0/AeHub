"""
@file tests/agent_engine/test_approval.py
@description Unit tests for the durable ApprovalManager.

The tests validate that approval records remain bound to the exact
session, principal, workspace, run, tool, and canonical argument hash.
"""

from datetime import timedelta
from unittest.mock import MagicMock, patch

import pytest
from db_test_data import mock_session

from app.agent_engine.approval.manager import TIMEOUT_DECIDER, ApprovalClosedError, ApprovalManager
from app.core.clock import utc_now
from app.domain.models.audit import ApprovalRecord

pytestmark = pytest.mark.anyio

CALL = {
    "session_id": "session_1",
    "workspace_id": "workspace_1",
    "principal_id": "principal_1",
    "run_id": "run_1",
    "tool_name": "tool_a",
    "arguments": {"a": 1},
}


@pytest.fixture
def db():
    context, session = mock_session()
    with patch("app.agent_engine.approval.manager.SessionLocal", return_value=context):
        yield session


def make_record(*, decision=None, expires_at=None):
    """Build an isolated approval record mock with the required fields."""
    record = MagicMock(spec=ApprovalRecord)
    record.id = "req_123"
    record.session_id = CALL["session_id"]
    record.workspace_id = CALL["workspace_id"]
    record.requested_by = CALL["principal_id"]
    record.run_id = CALL["run_id"]
    record.tool = CALL["tool_name"]
    record.arguments_hash = ApprovalManager.argument_hash(CALL["arguments"])
    record.risk = "low"
    record.requested_at = utc_now()
    record.expires_at = expires_at or (utc_now() + timedelta(hours=1))
    record.decision = decision
    record.decided_by = None
    record.decided_at = None
    return record


async def status_for(db, record):
    db.query.return_value.filter_by.return_value.order_by.return_value.first.return_value = record
    return await ApprovalManager.check_approval_status(**CALL)


async def test_check_approval_status_none(db):
    assert await status_for(db, None) == "NONE"
    db.query.assert_called_once()


async def test_check_approval_status_expired(db):
    record = make_record(expires_at=utc_now() - timedelta(hours=1))
    assert await status_for(db, record) == "DENIED"
    assert record.decision == "DENY"
    assert record.decided_by == TIMEOUT_DECIDER
    db.commit.assert_called_once()


async def test_check_approval_status_approved(db):
    assert await status_for(db, make_record(decision="ALLOW")) == "APPROVED"


async def test_check_approval_status_denied(db):
    assert await status_for(db, make_record(decision="DENY")) == "DENIED"


async def test_check_approval_status_pending(db):
    assert await status_for(db, make_record()) == "WAITING_APPROVAL"


async def test_request_approval(db):
    """Create a durable approval bound to the complete security context."""
    created_id = await ApprovalManager.request_approval(**CALL, risk="high")

    added_record = db.add.call_args.args[0]

    assert added_record.session_id == CALL["session_id"]
    assert added_record.workspace_id == CALL["workspace_id"]
    assert added_record.requested_by == CALL["principal_id"]
    assert added_record.run_id == CALL["run_id"]
    assert added_record.tool == CALL["tool_name"]
    assert added_record.arguments_hash == ApprovalManager.argument_hash(CALL["arguments"])
    assert added_record.risk == "high"

    db.add.assert_called_once()
    db.commit.assert_called_once()
    db.refresh.assert_called_once()

    # SQLAlchemy does not assign an ID in this mock; the return contract is
    # therefore validated through the created record only in integration tests.
    assert created_id is None or isinstance(created_id, str)


async def grant(db, record):
    db.query.return_value.filter.return_value.first.return_value = record
    return await ApprovalManager.grant_approval(
        req_id=record.id, decision="ALLOW", decided_by=CALL["principal_id"], workspace_id=CALL["workspace_id"]
    )


async def test_grant_approval(db):
    record = make_record()
    result = await grant(db, record)

    assert result["id"] == "req_123"
    assert result["run_id"] == CALL["run_id"]
    assert record.decision == "ALLOW"
    assert record.decided_by == CALL["principal_id"]
    assert record.decided_at is not None
    db.commit.assert_called_once()


async def test_grant_approval_rejects_already_decided_request(db):
    record = make_record(decision="DENY")
    with pytest.raises(ApprovalClosedError):
        await grant(db, record)

    assert record.decision == "DENY"
    db.commit.assert_not_called()


async def test_grant_approval_rejects_expired_request(db):
    record = make_record(expires_at=utc_now() - timedelta(hours=1))
    with pytest.raises(ApprovalClosedError):
        await grant(db, record)

    assert record.decision == "DENY"
    assert record.decided_by == TIMEOUT_DECIDER


@pytest.mark.parametrize("field", CALL)
async def test_approval_is_bound_to_each_call_field(db_session_factory, field):
    """Change one input at a time against the real lookup on an isolated database."""
    with patch("app.agent_engine.approval.manager.SessionLocal", db_session_factory):
        request = await ApprovalManager.request_approval(**CALL)
        await ApprovalManager.grant_approval(request, "ALLOW", CALL["principal_id"], CALL["workspace_id"])
        assert await ApprovalManager.check_approval_status(**CALL) == "APPROVED"
        changed = {"a": 2} if field == "arguments" else "other"
        assert await ApprovalManager.check_approval_status(**{**CALL, field: changed}) == "NONE"
