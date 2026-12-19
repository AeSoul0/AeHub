"""
@file tests/unit/test_state_manager.py
@description Unit tests for durable native AgentRun state management.

The suite verifies:
- complete snapshot persistence;
- explicit principal binding;
- session/workspace/principal validation;
- protection against cross-principal overwrite;
- fail-closed handling of incomplete legacy security context.
"""

import json
from unittest.mock import MagicMock, patch

import pytest
from db_test_data import mock_session

from app.agent_engine.state.manager import AgentStateManager
from app.contracts.models import AgentRun, AgentRunStatus
from app.core.clock import utc_now
from app.domain.models.runtime_state import AgentRun as DbAgentRun

# TEST FIXTURES


def make_run(
    *,
    run_id="run-test",
    session_id="session-test",
    principal_id="user-1",
    workspace_id="workspace-1",
) -> AgentRun:
    """
    Create a complete native AgentRun test object.
    """
    now = utc_now()

    return AgentRun(
        run_id=run_id,
        session_id=session_id,
        workspace_id=workspace_id,
        principal_id=principal_id,
        role="user",
        status=AgentRunStatus.RUNNING,
        metadata={
            "source": "unit-test",
        },
        current_state={
            "turn": 1,
            "worker_context": {
                "task": {
                    "description": "test",
                },
            },
        },
        messages=[],
        task_attempts=1,
        errors=[],
        usage={
            "tokens": 10,
        },
        created_at=now,
        updated_at=now,
    )


@pytest.fixture
def db():
    """A missing row by default. Each test can seed one with store_run."""
    context, session = mock_session()
    session.query.return_value.filter.return_value.first.return_value = None
    with patch("app.agent_engine.state.manager.SessionLocal", return_value=context):
        yield session


def store_run(db, run: AgentRun, *, legacy=False):
    record = MagicMock(spec=DbAgentRun)

    record.id = run.run_id
    record.session_id = run.session_id
    record.principal_id = run.principal_id
    record.role = run.role
    if legacy:
        snapshot = run.model_dump(mode="json")
        snapshot.pop("workspace_id", None)
        record.input_data = json.dumps(snapshot)
    else:
        record.input_data = run.model_dump_json()
    record.status = run.status.value
    record.result = None
    record.error = None
    record.created_at = run.created_at
    record.updated_at = run.updated_at

    db.query.return_value.filter.return_value.first.return_value = record
    return record


# PERSISTENCE TESTS


def test_save_agent_run_persists_complete_snapshot(db):
    """
    Save the complete runtime snapshot together with its principal binding.
    """
    run = make_run()

    AgentStateManager.save_agent_run(run)

    record = db.add.call_args.args[0]

    assert record.id == run.run_id
    assert record.session_id == run.session_id
    assert record.principal_id == run.principal_id
    assert record.role == run.role
    assert record.status == run.status.value

    snapshot = json.loads(record.input_data)

    assert snapshot["run_id"] == run.run_id
    assert snapshot["workspace_id"] == run.workspace_id
    assert snapshot["principal_id"] == run.principal_id
    assert snapshot["current_state"] == run.current_state

    db.commit.assert_called_once()


@patch("app.agent_engine.state.manager.SessionLocal")
def test_save_agent_run_rejects_missing_principal(mock_session_local):
    """
    A run without principal identity must never be persisted.
    """
    run = make_run(principal_id=None)

    with pytest.raises(ValueError, match="principal_id"):
        AgentStateManager.save_agent_run(run)

    mock_session_local.assert_not_called()


def test_save_agent_run_updates_existing_record(db):
    """
    Existing durable runs may be updated only by the same security context.
    """
    run = make_run()

    record = store_run(db, run)

    AgentStateManager.save_agent_run(run)

    assert record.principal_id == "user-1"

    assert record.input_data
    db.add.assert_not_called()
    db.commit.assert_called_once()


def test_save_agent_run_rejects_cross_principal_overwrite(db):
    """
    An authenticated principal cannot overwrite another user's run.
    """
    stored_run = make_run(principal_id="user-1")

    attempted_run = make_run(principal_id="user-2")

    store_run(db, stored_run)

    with pytest.raises(PermissionError, match="principal"):
        AgentStateManager.save_agent_run(attempted_run)

    db.commit.assert_not_called()


# LOAD TESTS


def test_load_agent_run_restores_snapshot(db):
    """
    Reconstruct a native AgentRun from a complete durable snapshot.
    """
    run = make_run()

    store_run(db, run)

    restored = AgentStateManager.load_agent_run(
        run.run_id,
        session_id=run.session_id,
        workspace_id=run.workspace_id,
        principal_id=run.principal_id,
    )

    assert restored is not None
    assert restored.run_id == run.run_id
    assert restored.session_id == run.session_id
    assert restored.workspace_id == run.workspace_id
    assert restored.principal_id == run.principal_id
    assert restored.current_state == run.current_state


def test_load_agent_run_rejects_session_mismatch(db):
    """
    A run cannot be resumed from another authenticated session.
    """
    run = make_run()

    store_run(db, run)

    with pytest.raises(PermissionError, match="session"):
        AgentStateManager.load_agent_run(
            run.run_id,
            session_id="other-session",
            workspace_id=run.workspace_id,
            principal_id=run.principal_id,
        )


def test_load_agent_run_rejects_workspace_mismatch(db):
    """
    A run cannot cross workspace boundaries during resume.
    """
    run = make_run()

    store_run(db, run)

    with pytest.raises(PermissionError, match="workspace"):
        AgentStateManager.load_agent_run(
            run.run_id,
            session_id=run.session_id,
            workspace_id="other-workspace",
            principal_id=run.principal_id,
        )


def test_load_agent_run_rejects_principal_mismatch(db):
    """
    A run cannot be resumed by another principal.
    """
    run = make_run()

    store_run(db, run)

    with pytest.raises(PermissionError, match="principal"):
        AgentStateManager.load_agent_run(
            run.run_id,
            session_id=run.session_id,
            workspace_id=run.workspace_id,
            principal_id="other-user",
        )


def test_legacy_record_without_workspace_fails_closed(db):
    """
    A legacy record without tenant scope must never acquire a default
    workspace.
    """
    run = make_run()

    store_run(db, run, legacy=True)

    restored = AgentStateManager.load_agent_run(run.run_id)

    assert restored is not None
    assert restored.workspace_id == ""
    assert restored.principal_id == run.principal_id


def test_legacy_record_rejects_authenticated_workspace_resume(db):
    """
    A legacy record with no workspace binding must not resume into any
    authenticated workspace.
    """
    run = make_run()

    store_run(db, run, legacy=True)

    with pytest.raises(PermissionError, match="workspace"):
        AgentStateManager.load_agent_run(
            run.run_id,
            session_id=run.session_id,
            workspace_id=run.workspace_id,
            principal_id=run.principal_id,
        )


def test_load_unknown_run_returns_none(db):
    """
    Missing durable runs must produce an explicit cache miss.
    """
    result = AgentStateManager.load_agent_run("missing-run")

    assert result is None
