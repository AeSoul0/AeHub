"""
@file tests/desktop/test_desktop_audit_off_loop.py
@description The audit chain off the event loop (ADR-094). The desktop app
runs the API, the runs and the voice on one event loop, so a synchronous
database write there stalls all of them while the database answers.

- the Tool Gateway writes its records in a worker thread: the loop keeps
  turning while a slow write waits, and the records keep their order and
  their fail-closed rule (no record, no side effect);
- calls running at the same time write one valid chain, the writers
  serialized by the chain's lock in their threads;
- a cancellation while the record is written does not lose it;
- no `async def` of the backend calls a synchronous audit writer directly:
  it goes through `asyncio.to_thread` (checked on the source, so a new
  route cannot bring the stall back).
"""

from __future__ import annotations

import ast
import asyncio
import threading
import time
from pathlib import Path
from typing import Any, List
from unittest.mock import patch

import pytest
from db_test_data import memory_database
from gateway_test_data import audit_invocation

from app.domain.models.audit import AuditChainLink, AuditLog
from app.runtime.audit_chain import verify_audit_chain
from app.runtime.tool_gateway import ToolGateway

APP = Path(__file__).resolve().parents[2] / "backend" / "app"

# The synchronous functions that write an audit record.
AUDIT_WRITERS = {"append_audit_record", "_log_audit", "_audit", "save_settings", "save_devices"}


@pytest.fixture
def audit_db():
    with memory_database(AuditLog, AuditChainLink) as factory:
        yield factory


async def test_the_loop_keeps_turning_while_a_slow_audit_write_waits():
    loop_thread = threading.get_ident()
    writes: List[Any] = []
    ticks: List[float] = []

    def slow_write(**record: Any) -> str:
        writes.append((record["decision"], threading.get_ident()))
        time.sleep(0.3)  # a database that answers slowly
        return f"audit-{len(writes)}"

    async def executor(**kwargs: Any) -> str:
        return "written"

    async def ticker(stop: asyncio.Event) -> None:
        while not stop.is_set():
            ticks.append(time.monotonic())
            await asyncio.sleep(0.02)

    stop = asyncio.Event()
    with patch.object(ToolGateway, "_log_audit", side_effect=slow_write):
        beat = asyncio.create_task(ticker(stop))
        result = await ToolGateway.execute(audit_invocation(), executor)
        stop.set()
        await beat

    assert result.success is True and result.output == "written" and result.audit_id == "audit-2"
    # Intent first, then the outcome, both away from the loop's thread.
    assert [decision for decision, _ in writes] == ["EXECUTING", "ALLOW"]
    assert all(thread != loop_thread for _, thread in writes)
    # 0.6 s of writes: the loop turned all along (a blocked loop gives one tick).
    assert len(ticks) >= 10


async def test_no_record_still_means_no_side_effect():
    calls: List[Any] = []

    async def executor(**kwargs: Any) -> str:
        calls.append(kwargs)
        return "written"

    with patch.object(ToolGateway, "_log_audit", return_value=None):
        result = await ToolGateway.execute(audit_invocation(), executor)

    assert calls == []
    assert result.success is False and "Audit log unavailable" in (result.error or "")


async def test_calls_at_the_same_time_write_one_valid_chain(audit_db):
    async def executor(**kwargs: Any) -> str:
        await asyncio.sleep(0)
        return "written"

    with patch("app.core.db.SessionLocal", audit_db):
        results = await asyncio.gather(
            *(ToolGateway.execute(audit_invocation(f"call_{n}"), executor) for n in range(8))
        )

    assert all(result.success for result in results)
    with audit_db() as db:
        chain = verify_audit_chain(db)
        decisions = sorted(row.decision for row in db.query(AuditLog).all())
    assert chain.valid and chain.checked == 16
    assert decisions == ["ALLOW"] * 8 + ["EXECUTING"] * 8


async def test_a_cancellation_during_the_write_does_not_lose_the_record(audit_db):
    started = threading.Event()
    real = ToolGateway._log_audit

    def slow_write(**record: Any) -> Any:
        started.set()
        time.sleep(0.2)
        return real(**record)

    async def executor(**kwargs: Any) -> str:
        return "written"

    with patch("app.core.db.SessionLocal", audit_db), patch.object(ToolGateway, "_log_audit", side_effect=slow_write):
        task = asyncio.create_task(ToolGateway.execute(audit_invocation(), executor))
        await asyncio.to_thread(started.wait, 5)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        # The thread finishes the write it began.
        await asyncio.sleep(0.4)

    with audit_db() as db:
        assert [row.decision for row in db.query(AuditLog).all()] == ["EXECUTING"]
        assert verify_audit_chain(db).valid


def _direct_audit_writes(tree: ast.AST) -> List[str]:
    """`async def`s calling an audit writer in their own body (not through to_thread)."""
    found: List[str] = []
    for function in ast.walk(tree):
        if not isinstance(function, ast.AsyncFunctionDef):
            continue
        # Nested sync functions are run in a thread by their caller.
        nested = {
            id(node)
            for inner in ast.walk(function)
            if isinstance(inner, (ast.FunctionDef, ast.Lambda)) and inner is not function
            for node in ast.walk(inner)
        }
        for node in ast.walk(function):
            if id(node) in nested or not isinstance(node, ast.Call):
                continue
            callee = node.func
            name = callee.attr if isinstance(callee, ast.Attribute) else getattr(callee, "id", "")
            if name in AUDIT_WRITERS:
                found.append(f"{function.name}:{node.lineno} calls {name}")
    return found


def test_no_async_function_writes_the_audit_on_the_loop():
    offenders = []
    for path in sorted(APP.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        offenders += [f"{path.relative_to(APP)}:{entry}" for entry in _direct_audit_writes(tree)]
    assert offenders == [], "call these through asyncio.to_thread:\n" + "\n".join(offenders)


def test_the_guard_finds_a_direct_write():
    source = (
        "async def route():\n"
        "    append_audit_record(db)\n"
        "async def fine():\n"
        "    await asyncio.to_thread(append_audit_record, db)\n"
        "    def inner():\n"
        "        append_audit_record(db)\n"
        "    await asyncio.to_thread(inner)\n"
    )
    assert _direct_audit_writes(ast.parse(source)) == ["route:2 calls append_audit_record"]
