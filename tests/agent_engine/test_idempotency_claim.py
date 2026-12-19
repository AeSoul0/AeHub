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


def _gateway_patches(monkeypatch):
    monkeypatch.setattr("app.runtime.tool_gateway.PolicyEngine.authorize_tool", policy_allow)
    monkeypatch.setattr(
        "app.runtime.tool_gateway.ToolGuardrail.validate_pre_execution", lambda tool_name, arguments: arguments
    )
    monkeypatch.setattr("app.runtime.tool_gateway.ToolGateway._log_audit", lambda **kwargs: "audit")
    monkeypatch.setattr("app.runtime.tool_gateway.IDEMPOTENT_POLL_SECONDS", 0.01)


def test_two_concurrent_calls_with_the_same_key_run_the_tool_once(store, monkeypatch):
    _gateway_patches(monkeypatch)
    invocation = make_invocation(spec=make_spec(idempotent=True))
    runs = []

    async def executor(**kwargs):
        runs.append(1)
        await asyncio.sleep(0.2)
        return "the one result"

    async def both():
        return await asyncio.gather(
            ToolGateway.execute(invocation, executor), ToolGateway.execute(invocation, executor)
        )

    first, second = asyncio.run(both())

    assert len(runs) == 1
    assert first.success and second.success
    assert first.output == second.output == "the one result"


def test_a_failed_call_releases_its_claim(store, monkeypatch):
    _gateway_patches(monkeypatch)
    invocation = make_invocation(spec=make_spec(idempotent=True))

    async def failing(**kwargs):
        raise RuntimeError("down")

    async def working(**kwargs):
        return "ok"

    assert asyncio.run(ToolGateway.execute(invocation, failing)).success is False
    retried = asyncio.run(ToolGateway.execute(invocation, working))
    assert (retried.success, retried.output) == (True, "ok")
