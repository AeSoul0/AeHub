"""
@file tests/agent_engine/test_hitl.py
@description Human-in-the-loop end-to-end tests (roadmap M2 exit, spec 3.4).

A HIGH-risk tool proposed by the model parks the run on a durable approval
request. The run resumes with the same run_id once a Principal of the same
workspace decides:

    task -> function_call (HIGH tool) -> ToolGateway -> WAITING_APPROVAL
         -> POST /api/approvals/{id} -> resume -> tool runs -> ACCEPT

Silence is never consent: an undecided request past its TTL is a DENY, and
an approval only covers the exact arguments it was requested for.
"""

from __future__ import annotations

import json
from datetime import timedelta
from typing import Any, List
from unittest.mock import patch

import pytest
from agent_test_data import scripted_engine
from approval_test_data import (
    SESSION_ID,
    WORKSPACE_ID,
    RecordsSkill,
    approval_row,
    control_client,
    decide_and_resume,
    resumed_payload,
    start_parked_run,
    worker_context_of,
)
from db_test_data import run_row
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from app.agent_engine.application import AgentEngine
from app.agent_engine.approval.manager import TIMEOUT_DECIDER, ApprovalManager
from app.agent_engine.control import run_registry
from app.api import approvals as approvals_api
from app.api import runs as runs_api
from app.core.clock import utc_now
from app.core.security import Principal, RoleEnum, resolve_principal
from app.domain.models.audit import ApprovalRecord
from app.domain.models.runtime_state import AgentRun as DbAgentRun

# FIXTURES


@pytest.fixture
def records_skill(agent_infrastructure) -> RecordsSkill:
    skill = RecordsSkill()
    agent_infrastructure.use_skills(skill)
    return skill


@pytest.fixture
def owner() -> Principal:
    # HIGH tools require EXECUTE_SENSITIVE_TOOL: USER is denied outright.
    return Principal(id="admin-owner", role=RoleEnum.ADMIN, workspace_id=WORKSPACE_ID)


@pytest.fixture
def decider() -> Principal:
    return Principal(id="admin-decider", role=RoleEnum.ADMIN, workspace_id=WORKSPACE_ID)


@pytest.fixture
def make_engine(fake_model):
    """
    Build an AgentEngine whose worker proposes delete_record(r1) first.
    """

    def build(after_tool: List[Any], checker: List[Any]) -> AgentEngine:
        proposal = fake_model.function_call("call_del", "delete_record", {"record_id": "r1"})
        return scripted_engine(fake_model, [proposal, *after_tool], checker)

    return build


# HIGH TOOL NEVER RUNS UNAPPROVED


async def test_high_tool_does_not_run_without_approval(
    agent_infrastructure,
    records_skill,
    db_session_factory,
    make_engine,
    owner,
):
    engine = make_engine(after_tool=[], checker=[])

    parked = await start_parked_run(engine, owner)

    assert records_skill.calls == []

    row = run_row(db_session_factory, parked["run_id"])
    assert row.status.lower() == "waiting_approval"

    pending = worker_context_of(row)["pending_tool_call"]
    assert pending["tool_name"] == "delete_record"
    assert pending["arguments"] == {"record_id": "r1"}
    assert pending["approval_id"] == parked["approval_id"]

    request = approval_row(db_session_factory, parked["approval_id"])
    assert request.decision is None
    assert request.run_id == parked["run_id"]
    assert request.requested_by == owner.id
    assert request.arguments_hash == ApprovalManager.argument_hash(
        {"record_id": "r1"}
    )

    events = [event_type for _, event_type, _ in agent_infrastructure.published]
    assert "approval.requested" in events

    # Resuming while still undecided keeps the run parked.
    outcome = await engine.resume(
        run_id=parked["run_id"],
        session_id=SESSION_ID,
        principal=owner,
    )
    assert outcome["status"] == "WAITING_APPROVAL"
    assert records_skill.calls == []


# APPROVE -> RESUME -> COMPLETED


async def test_approve_resumes_same_run_to_completion(
    agent_infrastructure,
    records_skill,
    db_session_factory,
    make_engine,
    fake_model,
    owner,
    decider,
):
    engine = make_engine(
        after_tool=[fake_model.text("Record r1 deleted.")],
        checker=[fake_model.accept()],
    )

    parked = await start_parked_run(engine, owner)

    pending = await ApprovalManager.list_pending(WORKSPACE_ID)
    assert [item["id"] for item in pending] == [parked["approval_id"]]

    approval = await decide_and_resume(
        engine,
        parked["approval_id"],
        "allow",
        decider,
    )

    assert approval["decision"] == "ALLOW"
    assert approval["decided_by"] == decider.id

    payload = resumed_payload(agent_infrastructure.published)
    assert payload["run_id"] == parked["run_id"]
    assert payload["result"] == "Record r1 deleted."
    assert payload["input_channel"] == "text"

    # The tool ran exactly once, with the approved arguments.
    assert records_skill.calls == [{"record_id": "r1"}]

    # The resumed turn threads the real call output back to the model.
    worker_requests = engine.model_provider._client.responses.requests
    assert len(worker_requests) == 2
    outputs = [
        item
        for item in worker_requests[1]["input"]
        if item.get("type") == "function_call_output"
    ]
    assert [item["call_id"] for item in outputs] == ["call_del"]
    assert outputs[0]["output"] == "deleted r1"

    row = run_row(db_session_factory, parked["run_id"])
    assert row.status.lower() == "completed"
    assert worker_context_of(row)["pending_tool_call"] is None

    assert await ApprovalManager.list_pending(WORKSPACE_ID) == []


# DENY AND TIMEOUT


async def test_deny_cancels_run_without_running_tool(
    agent_infrastructure,
    records_skill,
    db_session_factory,
    make_engine,
    owner,
    decider,
):
    engine = make_engine(after_tool=[], checker=[])

    parked = await start_parked_run(engine, owner)

    await decide_and_resume(
        engine,
        parked["approval_id"],
        "deny",
        decider,
    )

    payload = resumed_payload(agent_infrastructure.published)
    assert payload["result"] == {
        "status": "DENIED",
        "run_id": parked["run_id"],
    }

    assert records_skill.calls == []

    row = run_row(db_session_factory, parked["run_id"])
    assert row.status.lower() == "cancelled"


async def test_timeout_is_deny(
    agent_infrastructure,
    records_skill,
    db_session_factory,
    make_engine,
    owner,
    decider,
):
    engine = make_engine(after_tool=[], checker=[])

    parked = await start_parked_run(engine, owner)

    with db_session_factory() as db:
        request = (
            db.query(ApprovalRecord)
            .filter(ApprovalRecord.id == parked["approval_id"])
            .one()
        )
        request.expires_at = utc_now() - timedelta(seconds=1)
        db.commit()

    # A late decision is refused: the request is denied by timeout.
    with pytest.raises(HTTPException) as late:
        await approvals_api.decide_approval(
            parked["approval_id"],
            approvals_api.ApprovalDecision(decision="allow"),
            principal=decider,
        )

    assert late.value.status_code == 409

    request = approval_row(db_session_factory, parked["approval_id"])
    assert request.decision == "DENY"
    assert request.decided_by == TIMEOUT_DECIDER

    outcome = await engine.resume(
        run_id=parked["run_id"],
        session_id=SESSION_ID,
        principal=owner,
    )

    assert outcome["status"] == "DENIED"
    assert records_skill.calls == []
    assert run_row(db_session_factory, parked["run_id"]).status.lower() == (
        "cancelled"
    )


# APPROVAL IS BOUND TO THE EXACT ARGUMENTS


async def test_modified_arguments_invalidate_approval(
    agent_infrastructure,
    records_skill,
    db_session_factory,
    make_engine,
    owner,
    decider,
):
    engine = make_engine(after_tool=[], checker=[])

    parked = await start_parked_run(engine, owner)

    await ApprovalManager.grant_approval(
        req_id=parked["approval_id"],
        decision="ALLOW",
        decided_by=decider.id,
        workspace_id=WORKSPACE_ID,
    )

    context = {
        "session_id": SESSION_ID,
        "workspace_id": WORKSPACE_ID,
        "principal_id": owner.id,
        "run_id": parked["run_id"],
        "tool_name": "delete_record",
    }

    assert await ApprovalManager.check_approval_status(
        **context,
        arguments={"record_id": "r1"},
    ) == "APPROVED"

    assert await ApprovalManager.check_approval_status(
        **context,
        arguments={"record_id": "r2"},
    ) == "NONE"

    # Tamper with the parked call in durable state after the approval.
    with db_session_factory() as db:
        row = db.query(DbAgentRun).filter(DbAgentRun.id == parked["run_id"]).one()
        snapshot = json.loads(row.input_data)
        pending = snapshot["current_state"]["worker_context"]["pending_tool_call"]
        pending["arguments"] = {"record_id": "r2"}
        row.input_data = json.dumps(snapshot)
        db.commit()

    outcome = await engine.resume(
        run_id=parked["run_id"],
        session_id=SESSION_ID,
        principal=owner,
    )

    assert outcome["status"] == "DENIED"
    assert records_skill.calls == []


# WORKSPACE ISOLATION


async def test_decider_from_other_workspace_cannot_decide(
    agent_infrastructure,
    records_skill,
    db_session_factory,
    make_engine,
    owner,
):
    engine = make_engine(after_tool=[], checker=[])

    parked = await start_parked_run(engine, owner)

    outsider = Principal(
        id="admin-outsider",
        role=RoleEnum.ADMIN,
        workspace_id="workspace-other",
    )

    assert await ApprovalManager.list_pending(outsider.workspace_id) == []

    with pytest.raises(HTTPException) as missing:
        await approvals_api.decide_approval(
            parked["approval_id"],
            approvals_api.ApprovalDecision(decision="allow"),
            principal=outsider,
        )

    assert missing.value.status_code == 404
    assert approval_row(db_session_factory, parked["approval_id"]).decision is None


# HTTP CONTRACT


def test_approvals_http_contract(
    agent_infrastructure,
    db_session_factory,
    decider,
):
    """
    GET lists the caller's pending requests; POST decides once (409 after).
    """
    with db_session_factory() as db:
        record = ApprovalRecord(
            run_id="run-http",
            session_id=SESSION_ID,
            workspace_id=WORKSPACE_ID,
            tool="delete_record",
            arguments_hash=ApprovalManager.argument_hash({"record_id": "r1"}),
            risk="high",
            requested_by="admin-owner",
            expires_at=utc_now() + timedelta(minutes=5),
        )
        db.add(record)
        db.commit()
        approval_id = record.id

    app = FastAPI()
    app.include_router(approvals_api.router)
    app.dependency_overrides[resolve_principal] = lambda: decider
    client = TestClient(app)

    listed = client.get("/api/approvals")
    assert listed.status_code == 200
    assert [item["id"] for item in listed.json()] == [approval_id]

    with patch.object(approvals_api, "_schedule_resume") as schedule:
        decided = client.post(
            f"/api/approvals/{approval_id}",
            json={"decision": "deny"},
        )
        again = client.post(
            f"/api/approvals/{approval_id}",
            json={"decision": "allow"},
        )

    assert decided.status_code == 200
    assert decided.json()["decision"] == "DENY"
    assert again.status_code == 409
    schedule.assert_called_once()

    assert client.post(
        "/api/approvals/does-not-exist",
        json={"decision": "allow"},
    ).status_code == 404

    assert client.post(
        f"/api/approvals/{approval_id}",
        json={"decision": "maybe"},
    ).status_code == 422

    assert client.get("/api/approvals").json() == []


# CONTROL PLANE (M11)


STRANGER = Principal(
    id="admin-elsewhere",
    role=RoleEnum.ADMIN,
    workspace_id="workspace-other",
)


async def test_control_plane_sees_the_parked_call(
    agent_infrastructure,
    records_skill,
    db_session_factory,
    make_engine,
    owner,
    decider,
):
    engine = make_engine(after_tool=[], checker=[])
    parked = await start_parked_run(engine, owner)
    run_id = parked["run_id"]

    # The workspace channel carries the events the Control Plane reacts to.
    workspace_events = {
        (workspace, event_type)
        for workspace, event_type, _ in agent_infrastructure.workspace_published
    }
    assert (WORKSPACE_ID, "approval.requested") in workspace_events
    assert (WORKSPACE_ID, "run.state") in workspace_events

    client = control_client(decider)

    # The decider sees what will run, not only its hash.
    listed = client.get("/api/approvals").json()
    assert [item["arguments"] for item in listed] == [{"record_id": "r1"}]

    # Missing or superseded requests in the same batch must never borrow a valid call.
    (request,) = await ApprovalManager.list_pending(WORKSPACE_ID)
    batch = [request, dict(request, run_id="missing"), dict(request, id="superseded")]
    with patch.object(ApprovalManager, "list_pending", return_value=batch):
        with patch("app.core.db.SessionLocal", wraps=db_session_factory) as sessions:
            items = await approvals_api.list_pending_approvals(decider)
            sessions.assert_called_once_with()
    assert [item["arguments"] for item in items] == [{"record_id": "r1"}, None, None]

    detail = client.get(f"/api/runs/{run_id}")
    assert detail.status_code == 200
    body = detail.json()
    assert body["status"] == "waiting_approval"
    assert body["pending_tool_call"]["tool_name"] == "delete_record"
    assert body["pending_tool_call"]["approval_id"] == parked["approval_id"]

    # Fixed paths are not read as run ids.
    assert client.get("/api/runs/live").status_code == 200
    assert client.get("/api/runs/does-not-exist").status_code == 404

    stranger = control_client(STRANGER)
    assert stranger.get(f"/api/runs/{run_id}").status_code == 404
    assert stranger.get("/api/approvals").json() == []

    # Arguments that no longer match the approved hash are not shown.
    with db_session_factory() as db:
        row = db.query(DbAgentRun).filter(DbAgentRun.id == run_id).one()
        snapshot = json.loads(row.input_data)
        snapshot["current_state"]["worker_context"]["pending_tool_call"][
            "arguments"
        ] = {"record_id": "r2"}
        row.input_data = json.dumps(snapshot)
        db.commit()

    assert client.get("/api/approvals").json()[0]["arguments"] is None


async def test_run_view_and_audit_after_approval(
    agent_infrastructure,
    records_skill,
    make_engine,
    fake_model,
    owner,
    decider,
):
    engine = make_engine(
        after_tool=[fake_model.text("Record r1 deleted.")],
        checker=[fake_model.accept()],
    )
    parked = await start_parked_run(engine, owner)
    run_id = parked["run_id"]

    await decide_and_resume(engine, parked["approval_id"], "allow", decider)

    workspace_events = [
        event_type
        for _, event_type, _ in agent_infrastructure.workspace_published
    ]
    assert "approval.decided" in workspace_events
    assert "run.resumed" in workspace_events

    client = control_client(decider)

    body = client.get(f"/api/runs/{run_id}").json()
    assert body["status"] == "completed"
    assert body["pending_tool_call"] is None
    assert [item["tool_name"] for item in body["observations"]] == ["delete_record"]
    # Audit is fail-closed: one record before the tool runs, one after.
    assert [entry["decision"] for entry in body["audit"]] == ["EXECUTING", "ALLOW"]
    assert body["audit"][-1]["success"] is True

    audit = client.get("/api/audit").json()
    assert audit["chain"]["valid"] is True
    assert {entry["run_id"] for entry in audit["entries"]} == {run_id}

    assert control_client(STRANGER).get("/api/audit").json()["entries"] == []


# STOPPING A PARKED RUN (Z2)


async def test_stop_everything_closes_a_run_waiting_for_approval(
    agent_infrastructure,
    records_skill,
    db_session_factory,
    make_engine,
    owner,
):
    """
    A parked run is not live, so the kill switch used to leave it waiting:
    now its approval is denied and the stopped engine closes it.
    """
    engine = make_engine(after_tool=[], checker=[])
    parked = await start_parked_run(engine, owner)

    try:
        with patch.object(approvals_api, "get_agent_engine", return_value=engine):
            stopped = await runs_api.stop_all_runs(principal=owner)
    finally:
        run_registry.resume()

    assert stopped == {"halted": True, "cancelled_runs": 1}
    row = run_row(db_session_factory, parked["run_id"])
    assert row.status.lower() == "cancelled"
    assert worker_context_of(row)["pending_tool_call"] is None
    assert approval_row(db_session_factory, parked["approval_id"]).decision == "DENY"
    assert await ApprovalManager.list_pending(WORKSPACE_ID) == []
    assert records_skill.calls == []


async def test_the_run_page_says_why_a_run_stopped_in_the_chosen_language(
    agent_infrastructure,
    records_skill,
    db_session_factory,
    make_engine,
    owner,
    monkeypatch,
):
    """Z2: the stop reason is stored in English and read in the interface's language."""
    from app.core import interface
    from app.core.messages import translate

    engine = make_engine(after_tool=[], checker=[])
    parked = await start_parked_run(engine, owner)
    try:
        with patch.object(approvals_api, "get_agent_engine", return_value=engine):
            await runs_api.stop_all_runs(principal=owner)
    finally:
        run_registry.resume()

    stored = run_row(db_session_factory, parked["run_id"]).error
    monkeypatch.setattr(interface, "interface_language", lambda: "it")
    shown = runs_api.run_detail(parked["run_id"], WORKSPACE_ID)["error"]
    assert stored and shown == translate(stored, "it") and shown != stored, (stored, shown)


async def test_stopping_one_waiting_run_denies_its_approval(
    agent_infrastructure,
    records_skill,
    db_session_factory,
    make_engine,
    owner,
):
    engine = make_engine(after_tool=[], checker=[])
    parked = await start_parked_run(engine, owner)

    with patch.object(approvals_api, "get_agent_engine", return_value=engine):
        stopped = await runs_api.cancel_run(parked["run_id"], principal=owner)

    assert stopped == {"run_id": parked["run_id"], "status": "cancelled"}
    assert run_row(db_session_factory, parked["run_id"]).status.lower() == "cancelled"
    assert records_skill.calls == []

    stranger = Principal(id="someone", role=RoleEnum.USER, workspace_id=WORKSPACE_ID)
    with pytest.raises(HTTPException) as missing:
        await runs_api.cancel_run(parked["run_id"], principal=stranger)
    assert missing.value.status_code == 404


async def test_a_decision_while_everything_is_stopped_closes_the_run(
    agent_infrastructure,
    records_skill,
    db_session_factory,
    make_engine,
    fake_model,
    owner,
    decider,
):
    """
    Allowing a parked call while the engine is stopped must neither run it
    nor leave the run waiting on an approval that is already spent.
    """
    engine = make_engine(
        after_tool=[fake_model.text("Record r1 deleted.")],
        checker=[fake_model.accept()],
    )
    parked = await start_parked_run(engine, owner)

    run_registry.stop_all(reason="Stopped for the test.")
    try:
        await decide_and_resume(engine, parked["approval_id"], "allow", decider)
    finally:
        run_registry.resume()

    row = run_row(db_session_factory, parked["run_id"])
    assert row.status.lower() == "cancelled"
    assert worker_context_of(row)["pending_tool_call"] is None
    assert records_skill.calls == []

