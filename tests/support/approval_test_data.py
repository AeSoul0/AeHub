"""
@file tests/support/approval_test_data.py
@description A high-risk records tool, parked-run snapshots and an authenticated control client for approval scenarios.
"""

from __future__ import annotations

import json
from typing import Any, Dict, List
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.agent_engine.application import AgentEngine
from app.api import approvals as approvals_api
from app.api import runs as runs_api
from app.core.security import Principal, resolve_principal
from app.domain.models.audit import ApprovalRecord
from app.domain.models.runtime_state import AgentRun as DbAgentRun
from app.skills.base import BaseSkill, RiskLevel, SkillMetadata, ToolMetadata

SESSION_ID = "session-hitl"
WORKSPACE_ID = "workspace-hitl"


class RecordsSkill(BaseSkill):
    """
    Skill with one HIGH-risk tool that must never run unapproved.
    """

    def __init__(self) -> None:
        self.calls: List[Dict[str, Any]] = []

    @property
    def metadata(self) -> SkillMetadata:
        return SkillMetadata(name="records", description="Destructive record management.")

    @property
    def tools(self):
        def delete_record(record_id: str) -> str:
            self.calls.append({"record_id": record_id})
            return f"deleted {record_id}"

        return [delete_record]

    def get_tool_metadata(self) -> Dict[str, ToolMetadata]:
        return {
            "delete_record": ToolMetadata(
                name="delete_record",
                description="Permanently delete one record.",
                risk_level=RiskLevel.HIGH,
                requires_approval=True,
                input_schema={
                    "type": "object",
                    "properties": {"record_id": {"type": "string"}},
                    "required": ["record_id"],
                    "additionalProperties": False,
                },
            )
        }


async def start_parked_run(engine: AgentEngine, owner: Principal) -> Dict[str, Any]:
    """
    Run the task until it parks on the approval request.
    """
    result = await engine.run(session_id=SESSION_ID, task="Delete record r1.", principal=owner)

    parked = result.result
    assert parked["status"] == "WAITING_APPROVAL"
    assert parked["run_id"] == result.run_id
    assert parked["approval_id"]

    return parked


def worker_context_of(row: DbAgentRun) -> Dict[str, Any]:
    """
    Durable worker context from the run snapshot.
    """
    return json.loads(row.input_data)["current_state"]["worker_context"]


def approval_row(db_session_factory, approval_id: str) -> ApprovalRecord:
    with db_session_factory() as db:
        return db.query(ApprovalRecord).filter(ApprovalRecord.id == approval_id).one()


async def decide_and_resume(engine: AgentEngine, approval_id: str, decision: str, decider: Principal) -> Dict[str, Any]:
    """
    Decide through the API route and run the background resume inline.
    """
    with patch.object(approvals_api, "_schedule_resume") as schedule:
        approval = await approvals_api.decide_approval(
            approval_id, approvals_api.ApprovalDecision(decision=decision), principal=decider
        )

    schedule.assert_called_once_with(approval)

    with patch.object(approvals_api, "get_agent_engine", return_value=engine):
        await approvals_api.resume_after_decision(approval)

    return approval


def resumed_payload(published: List[Any]) -> Dict[str, Any]:
    payloads = [data for _, event_type, data in published if event_type == "run.resumed"]
    assert len(payloads) == 1
    return payloads[0]


def control_client(principal: Principal) -> TestClient:
    """
    The Control Plane routes, authenticated as the given Principal.
    """
    from app.api import audit as audit_api

    app = FastAPI()
    for module in (approvals_api, runs_api, audit_api):
        app.include_router(module.router)
    app.dependency_overrides[resolve_principal] = lambda: principal
    return TestClient(app)
