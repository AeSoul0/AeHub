"""
@file tests/agent_engine/test_idempotency_claim.py
@description Z5 (ADR-064): two concurrent calls with the same idempotency key
run the tool once; a failed call releases its claim; a claim left by a
crashed process expires.
"""

from __future__ import annotations

import asyncio
from datetime import timedelta

import pytest
from db_test_data import memory_database
from gateway_test_data import make_invocation, make_spec, policy_allow

from app.agent_engine.state import idempotency
from app.agent_engine.state.idempotency import BUSY, CLAIMED, DONE, PENDING, IdempotencyManager
from app.domain.models.runtime_state import IdempotencyKey
from app.runtime.tool_gateway import ToolGateway


@pytest.fixture
def store(monkeypatch):
    with memory_database(IdempotencyKey, autoflush=True) as factory:
        monkeypatch.setattr(idempotency, "SessionLocal", factory)
        yield factory


def test_only_one_caller_claims_a_key(store):
    assert IdempotencyManager.claim("k") == (CLAIMED, None)
    assert IdempotencyManager.claim("k") == (BUSY, None)
    assert IdempotencyManager.get_result("k") is None, "a pending claim is not a result"

    IdempotencyManager.save_result("k", "output")
    assert IdempotencyManager.claim("k") == (DONE, "output")


def test_a_released_claim_can_be_taken_again(store):
    IdempotencyManager.claim("k")
    IdempotencyManager.release("k")
    assert IdempotencyManager.claim("k") == (CLAIMED, None)

    IdempotencyManager.save_result("k", "output")
    IdempotencyManager.release("k")
    assert IdempotencyManager.claim("k") == (DONE, "output"), "release never drops a result"


def test_a_claim_left_by_a_crashed_process_expires(store):
    assert IdempotencyManager.claim("k", lease=timedelta(seconds=-1)) == (CLAIMED, None)
    assert IdempotencyManager.claim("k") == (CLAIMED, None)
    with store() as db:
        assert db.get(IdempotencyKey, "k").result == PENDING


@pytest.fixture
def invocation(store, monkeypatch):
    monkeypatch.setattr("app.runtime.tool_gateway.PolicyEngine.authorize_tool", policy_allow)
    monkeypatch.setattr(
        "app.runtime.tool_gateway.ToolGuardrail.validate_pre_execution", lambda tool_name, arguments: arguments
    )
    monkeypatch.setattr("app.runtime.tool_gateway.ToolGateway._log_audit", lambda **kwargs: "audit")
    monkeypatch.setattr("app.runtime.tool_gateway.IDEMPOTENT_POLL_SECONDS", 0.01)
    return make_invocation(spec=make_spec(idempotent=True))


async def test_two_concurrent_calls_with_the_same_key_run_the_tool_once(invocation):
    runs = []

    async def executor(**kwargs):
        runs.append(1)
        await asyncio.sleep(0.2)
        return "the one result"

    first, second = await asyncio.gather(
        ToolGateway.execute(invocation, executor), ToolGateway.execute(invocation, executor)
    )

    assert len(runs) == 1
    assert first.success and second.success
    assert first.output == second.output == "the one result"


async def test_a_failed_call_releases_its_claim(invocation):

    async def failing(**kwargs):
        raise RuntimeError("down")

    async def working(**kwargs):
        return "ok"

    assert (await ToolGateway.execute(invocation, failing)).success is False
    retried = await ToolGateway.execute(invocation, working)
    assert (retried.success, retried.output) == (True, "ok")


@pytest.mark.parametrize("blocked", ["audit", "budget"])
async def test_a_blocked_execution_releases_its_claim(invocation, monkeypatch, blocked):
    invocation.spec.max_cost = 1.0
    monkeypatch.setattr("app.runtime.tool_gateway.BudgetManager.check_budget", lambda *_: True)
    monkeypatch.setattr("app.runtime.tool_gateway.BudgetManager.consume", lambda *_: False)
    if blocked == "audit":
        monkeypatch.setattr(ToolGateway, "_log_audit", lambda **_: None)

    async def executor(**kwargs):
        pytest.fail("A blocked tool must never run")

    result = await ToolGateway.execute(invocation, executor)
    assert not result.success and blocked in result.error.lower()
    assert IdempotencyManager.claim(ToolGateway._idempotency_key(invocation)) == (CLAIMED, None)


async def test_cancellation_releases_the_claim_and_propagates(invocation):
    async def executor(**kwargs):
        raise asyncio.CancelledError

    with pytest.raises(asyncio.CancelledError):
        await ToolGateway.execute(invocation, executor)
    assert IdempotencyManager.claim(ToolGateway._idempotency_key(invocation)) == (CLAIMED, None)


async def test_cancellation_during_intent_write_releases_the_claim(invocation, monkeypatch):
    writing = asyncio.Event()

    async def audit(**kwargs):
        assert kwargs["decision"] == "EXECUTING"
        writing.set()
        await asyncio.Event().wait()

    async def executor(**kwargs):
        pytest.fail("The tool cannot run before intent is persisted")

    monkeypatch.setattr(ToolGateway, "_log_audit_async", audit)
    task = asyncio.create_task(ToolGateway.execute(invocation, executor))
    await asyncio.wait_for(writing.wait(), timeout=5)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert IdempotencyManager.claim(ToolGateway._idempotency_key(invocation)) == (CLAIMED, None)


async def test_budget_storage_error_releases_the_claim(invocation, monkeypatch):
    invocation.spec.max_cost = 1.0
    monkeypatch.setattr("app.runtime.tool_gateway.BudgetManager.check_budget", lambda *_: True)

    def unavailable(*args):
        raise RuntimeError("budget storage unavailable")

    async def executor(**kwargs):
        pytest.fail("The tool cannot run without a reservation")

    monkeypatch.setattr("app.runtime.tool_gateway.BudgetManager.consume", unavailable)
    with pytest.raises(RuntimeError, match="budget storage unavailable"):
        await ToolGateway.execute(invocation, executor)
    assert IdempotencyManager.claim(ToolGateway._idempotency_key(invocation)) == (CLAIMED, None)
