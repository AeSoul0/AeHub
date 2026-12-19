"""
@file tests/agent_engine/test_plan_estimate.py
@description Z4 (ADR-054): the estimate of a long task.

- estimate_plan: what is spent plus the calls the steps still need, at the
  cost and time of the calls already made (8 s each when none is measured);
- the limits come from IMPOSTAZIONI, and 0 turns one off;
- under the limits the first plan carries its estimate, in the run and in
  plan.updated, and the run goes on without asking;
- over a limit the plan waits for the user's yes: the pending approval and
  the question said aloud carry the estimate; a yes goes on, a no ends the
  run and says why.
"""

from __future__ import annotations

import json
from typing import Any, Dict, List

import pytest
from agent_test_data import scripted_engine
from approval_test_data import decide_and_resume
from db_test_data import run_row

from app.agent_engine.application import AgentEngine
from app.agent_engine.planning.plan_estimate import DEFAULT_CALL_SECONDS, confirmation_limits, estimate_plan, over_limit
from app.api import approvals as approvals_api
from app.api import runs as runs_api
from app.core.security import Principal, RoleEnum
from app.instant.approvals import plan_question, question_for_run
from app.skills.plan_skill import PlanSkill

WORKSPACE = "workspace-z4"
OWNER = Principal(id="owner-z4", role=RoleEnum.ADMIN, workspace_id=WORKSPACE)
DECIDER = Principal(id="decider-z4", role=RoleEnum.ADMIN, workspace_id=WORKSPACE)
STEPS = ["Trova i file", "Riassumili", "Scrivi il report"]


def test_the_estimate_counts_what_is_spent_and_what_the_steps_need():
    # 2 calls made, 0.02 USD and 10 s in all: 0.01 USD and 5 s a call.
    estimate = estimate_plan(3, {"model_calls": 2, "cost": 0.02}, 10.0)
    # (3 steps x 2 calls + 2 final calls) x 1.5 = 12 calls more.
    assert estimate == {"cost_usd": 0.14, "seconds": 70.0, "steps": 3}

    # Nothing measured yet: no cost, and 8 s a call.
    assert estimate_plan(2, {}, 0.0) == {"cost_usd": 0.0, "seconds": 9 * DEFAULT_CALL_SECONDS, "steps": 2}


def test_the_limits_come_from_the_settings(monkeypatch):
    assert confirmation_limits() == {"cost_usd": 0.5, "seconds": 600.0}
    assert not over_limit(None)
    assert not over_limit({"cost_usd": 0.4, "seconds": 500})
    assert over_limit({"cost_usd": 0.6, "seconds": 10})
    assert over_limit({"cost_usd": 0.0, "seconds": 601})

    # 0 turns a limit off; a wrong value counts as off.
    monkeypatch.setenv("AEHUB_PLAN_CONFIRM_COST", "0")
    monkeypatch.setenv("AEHUB_PLAN_CONFIRM_MINUTES", "tanti")
    assert confirmation_limits() == {"cost_usd": 0.0, "seconds": 0.0}
    assert not over_limit({"cost_usd": 100, "seconds": 100000})


def test_the_question_said_aloud():
    estimate = {"cost_usd": 0.734, "seconds": 750, "steps": 4}
    assert plan_question(estimate, "it") == (
        "Il piano ha 4 passi: costa circa 0,73 USD e ci vogliono circa 12 minuti. Procedo? Sì o no."
    )
    assert plan_question(estimate, "en").startswith("The plan has 4 steps: it costs about 0.73 USD")
    assert "circa 1 minuti" in plan_question({"cost_usd": 0, "seconds": 5, "steps": 2}, "fr")


# END TO END


def _engine(fake_model, after_plan: List[Any], checker: List[Any]) -> AgentEngine:
    plan = fake_model.function_call("c1", "plan_steps", {"steps": STEPS})
    return scripted_engine(fake_model, [plan, *after_plan], checker)


def _snapshot(db_session_factory, run_id: str) -> Dict[str, Any]:
    row = run_row(db_session_factory, run_id)
    return {"status": row.status.lower(), **json.loads(row.input_data)}


def _plan_events(published: List[Any]) -> List[Dict[str, Any]]:
    return [
        data["details"]
        for _, kind, data in published
        if kind == "engine.event" and data["event_type"] == "plan.updated"
    ]


@pytest.fixture(autouse=True)
def calls_of_eight_seconds(monkeypatch):
    # The fake model answers at once: with no time measured a call counts
    # 8 s, so a plan of 3 steps is estimated at 12 calls, 96 s.
    monkeypatch.setattr("app.agent_engine.runtime_tools.live_active_seconds", lambda run_id, stored: 0.0)


@pytest.fixture
def over_the_limit(monkeypatch):
    monkeypatch.setenv("AEHUB_PLAN_CONFIRM_MINUTES", "1")


async def test_under_the_limits_the_plan_carries_its_estimate(agent_infrastructure, fake_model, db_session_factory):
    agent_infrastructure.use_skills(PlanSkill())
    engine = _engine(fake_model, [fake_model.text("Fatto.")], [fake_model.accept()])

    result = await engine.run(session_id="s-z4", task="Fai il report.", principal=OWNER)

    assert result.result == "Fatto."
    snapshot = _snapshot(db_session_factory, result.run_id)
    assert snapshot["status"] == "completed"
    estimate = snapshot["current_state"]["worker_context"]["plan"]["estimate"]
    assert estimate == {"cost_usd": 0.0, "seconds": 96.0, "steps": 3}
    assert _plan_events(agent_infrastructure.published)[0]["estimate"] == estimate
    assert runs_api.run_detail(result.run_id, WORKSPACE)["estimate"] == estimate


async def test_over_a_limit_the_plan_waits_and_a_yes_goes_on(
    agent_infrastructure, fake_model, db_session_factory, over_the_limit
):
    agent_infrastructure.use_skills(PlanSkill())
    engine = _engine(fake_model, [fake_model.text("Fatto.")], [fake_model.accept()])

    result = await engine.run(session_id="s-z4", task="Fai il report.", principal=OWNER)
    parked = result.result
    assert parked["status"] == "WAITING_APPROVAL"

    [pending] = await approvals_api.list_pending_approvals(principal=DECIDER)
    assert pending["tool"] == "plan_steps"
    assert pending["arguments"] == {"steps": STEPS}
    assert pending["estimate"]["steps"] == 3

    question = await question_for_run(parked["run_id"], DECIDER, "it")
    assert question.startswith("Il piano ha 3 passi: costa circa 0,00 USD")

    await decide_and_resume(engine, parked["approval_id"], "allow", DECIDER)

    snapshot = _snapshot(db_session_factory, parked["run_id"])
    assert snapshot["status"] == "completed"
    plan = snapshot["current_state"]["worker_context"]["plan"]
    assert [step["text"] for step in plan["steps"]] == STEPS
    assert plan["estimate"]["steps"] == 3


async def test_over_a_limit_a_no_ends_the_run(agent_infrastructure, fake_model, db_session_factory, over_the_limit):
    agent_infrastructure.use_skills(PlanSkill())
    engine = _engine(fake_model, [], [])

    result = await engine.run(session_id="s-z4", task="Fai il report.", principal=OWNER)
    parked = result.result

    await decide_and_resume(engine, parked["approval_id"], "deny", DECIDER)

    snapshot = _snapshot(db_session_factory, parked["run_id"])
    assert snapshot["status"] == "cancelled"
    detail = runs_api.run_detail(parked["run_id"], WORKSPACE)
    assert detail["error"] == "The plan was not confirmed: its estimate is over the limits set in Settings."
    # The plan was never written.
    assert not snapshot["current_state"]["worker_context"]["plan"].get("steps")
