"""
@file tests/agent_engine/test_runtime.py
@description Security and behavior tests for the native AgentRuntime.

The suite validates explicit Principal propagation, deterministic execution,
tool proposal/run binding, retry behavior, timeout handling, cancellation,
and checker failure semantics without requiring a live LLM or database.
"""

from __future__ import annotations

import asyncio
from contextlib import ExitStack, contextmanager
from unittest.mock import AsyncMock, patch

import pytest

from app.agent_engine.runtime import AgentRuntime
from app.contracts.errors import MaxTurnsReachedError, TaskTimeoutError
from app.contracts.models import CheckerDecision, CheckerDecisionEnum, ToolProposal, ToolSpec
from app.core.security import Principal, RoleEnum
from app.runtime.tool_gateway import ToolResult

# TEST FIXTURES


@pytest.fixture(autouse=True)
def spend_ledger():
    """
    These unit tests run without a database: fake the monthly spend ledger,
    which otherwise fails closed and blocks every model call.
    """
    with patch("app.agent_engine.runtime_limits.SpendLedger") as ledger:
        ledger.spent.return_value = 0.0
        ledger.add.return_value = 0.0
        yield ledger


@pytest.fixture(autouse=True)
def event_bus():
    """No Redis in unit tests: live-state notifications go to a fake bus."""
    with patch("app.core.event_bus.event_bus.publish", new=AsyncMock()) as publish:
        yield publish


@pytest.fixture
def principal() -> Principal:
    """Return a stable authenticated Principal for runtime tests."""
    return Principal(id="user-1", role=RoleEnum.USER, workspace_id="workspace-1")


@pytest.fixture
def runtime_context(principal: Principal) -> dict:
    """Return the trusted runtime identity parameters."""
    return {
        "run_id": "run-test-1",
        "session_id": "session-test-1",
        "workspace_id": principal.workspace_id,
        "principal": principal,
    }


@pytest.fixture
def tool_spec() -> ToolSpec:
    """Return a minimal safe tool specification."""
    return ToolSpec(
        name="my_tool",
        version="1.0.0",
        description="Test tool.",
        input_schema={"type": "object"},
        output_schema={"type": "string"},
        risk_level="LOW",
        permissions=[],
        network_access=False,
        filesystem_access=False,
        max_runtime=30,
        max_output=4000,
        max_cost=0.0,
        idempotent=False,
        requires_approval=False,
        sandbox_profile="default",
        audit_policy="standard",
    )


class CancellationToken:
    """Minimal cancellation token used by the runtime tests."""

    def __init__(self) -> None:
        self.is_cancelled = False

    def cancel(self) -> None:
        self.is_cancelled = True


class MockWorker:
    """Deterministic worker returning predefined responses."""

    def __init__(self, responses):
        self.responses = list(responses)
        self.call_count = 0
        self.contexts = []

    async def generate(self, context):
        self.contexts.append(dict(context))

        if self.call_count >= len(self.responses):
            raise RuntimeError("No more mocked worker responses.")

        response = self.responses[self.call_count]
        self.call_count += 1

        if isinstance(response, Exception):
            raise response

        return response


class MockChecker:
    """Deterministic checker returning predefined decisions."""

    def __init__(self, decisions):
        self.decisions = list(decisions)
        self.call_count = 0
        self.calls = []

    async def evaluate(self, task, result, trace):
        self.calls.append({"task": task, "result": result, "trace": trace})

        if self.call_count >= len(self.decisions):
            raise RuntimeError("No more mocked checker decisions.")

        decision = self.decisions[self.call_count]
        self.call_count += 1

        if isinstance(decision, Exception):
            raise decision

        return decision


class MockToolGateway:
    """Minimal gateway implementing the current native execute contract."""

    def __init__(self, output="tool_success"):
        self.output = output
        self.invocations = []

    async def execute(self, invocation, executor_callback, task_context=None):
        self.invocations.append(invocation)

        result = await executor_callback(**invocation.arguments)

        return ToolResult(success=True, output=result)


# TEST HELPERS


@contextmanager
def isolated_runtime(tool_spec: ToolSpec | None = None):
    """Replace persistence and event dispatch, optionally resolving a single test tool."""
    with ExitStack() as stack:
        for method in ("load_agent_run", "save_agent_run"):
            stack.enter_context(patch(f"app.agent_engine.state.manager.AgentStateManager.{method}", return_value=None))
        if tool_spec is not None:
            stack.enter_context(
                patch.object(AgentRuntime, "_resolve_tool", return_value=(lambda **_: "tool_success", tool_spec))
            )
        stack.enter_context(patch("app.agent_engine.events.EventDispatcher.dispatch", return_value=None))
        yield


def _successful_worker() -> MockWorker:
    return MockWorker([{"output": "success", "tool_proposals": []}])


def _accepting_checker() -> MockChecker:
    return MockChecker([CheckerDecision(status=CheckerDecisionEnum.ACCEPT)])


def _proposal(call_id: str, run_id: str = "run-test-1") -> dict:
    proposal = ToolProposal(tool_call_id=call_id, tool_name="my_tool", arguments={}, run_id=run_id)
    return {"tool_proposals": [proposal]}


def _execute(runtime, context, worker, checker, *, task=None, **options):
    """Use the same task and caller identity unless the scenario overrides them."""
    return asyncio.run(
        runtime.execute_task(
            task=task if task is not None else {"description": "test"},
            orchestrator=None,
            worker=worker,
            checker=checker,
            **context,
            **options,
        )
    )


# BASIC EXECUTION


def test_task_without_tool(runtime_context):
    """A worker output without tool calls must pass through the checker."""
    runtime = AgentRuntime()
    worker = _successful_worker()
    checker = _accepting_checker()

    with isolated_runtime():
        result = _execute(runtime, runtime_context, worker, checker)

    assert result == "success"

    assert worker.contexts[0]["run_id"] == "run-test-1"
    assert worker.contexts[0]["session_id"] == "session-test-1"
    assert worker.contexts[0]["workspace_id"] == "workspace-1"
    assert worker.contexts[0]["principal_id"] == "user-1"


# TOOL EXECUTION


def test_task_with_tool(runtime_context, tool_spec):
    """Tool execution must use the current ToolGateway invocation contract."""
    gateway = MockToolGateway()

    runtime = AgentRuntime(tool_gateway=gateway)

    worker = MockWorker([_proposal("call-1"), {"output": "final result", "tool_proposals": []}])
    checker = _accepting_checker()

    with isolated_runtime(tool_spec):
        result = _execute(runtime, runtime_context, worker, checker)

    assert result == "final result"
    assert len(gateway.invocations) == 1
    assert gateway.invocations[0].run_id == "run-test-1"
    assert gateway.invocations[0].principal.id == "user-1"


def test_tool_proposal_run_id_mismatch_is_rejected(runtime_context, tool_spec):
    """A worker cannot execute a tool proposal belonging to another run."""
    runtime = AgentRuntime(tool_gateway=MockToolGateway())
    worker = MockWorker([_proposal("call-1", run_id="different-run")])
    checker = MockChecker([])

    with isolated_runtime(tool_spec), pytest.raises(PermissionError):
        _execute(runtime, runtime_context, worker, checker)


# SECURITY CONTEXT VALIDATION


def test_runtime_requires_explicit_principal(runtime_context):
    """AgentRuntime must fail closed when authentication context is missing."""
    runtime = AgentRuntime()
    worker = _successful_worker()
    checker = _accepting_checker()

    with pytest.raises(PermissionError):
        _execute(runtime, {**runtime_context, "principal": None}, worker, checker)


def test_runtime_rejects_workspace_mismatch(runtime_context):
    """A Principal cannot execute a run in another workspace."""
    runtime = AgentRuntime()
    worker = _successful_worker()
    checker = _accepting_checker()

    with pytest.raises(PermissionError):
        _execute(runtime, {**runtime_context, "workspace_id": "other-workspace"}, worker, checker)


# CONTROL FLOW


def test_timeout(runtime_context):
    """Worker timeout must fail the execution deterministically."""

    class SlowWorker:
        async def generate(self, context):
            await asyncio.sleep(0.5)
            return {"output": "slow", "tool_proposals": []}

    runtime = AgentRuntime()
    checker = _accepting_checker()

    with isolated_runtime(), pytest.raises(TaskTimeoutError):
        _execute(runtime, runtime_context, SlowWorker(), checker, timeout=0.1)


def test_cancellation(runtime_context):
    """A pre-cancelled execution must stop before worker execution."""
    runtime = AgentRuntime()
    worker = _successful_worker()
    checker = _accepting_checker()

    token = CancellationToken()
    token.cancel()

    with isolated_runtime():
        result = _execute(runtime, runtime_context, worker, checker, cancellation_token=token)

    assert result["status"] == "CANCELLED"
    assert worker.call_count == 0


def test_max_turns(runtime_context, tool_spec):
    """Repeated worker tool proposals must respect the turn limit."""
    runtime = AgentRuntime(tool_gateway=MockToolGateway())
    worker = MockWorker([_proposal(f"call-{index}") for index in range(4)])
    checker = MockChecker([])

    with isolated_runtime(tool_spec), pytest.raises(MaxTurnsReachedError):
        _execute(runtime, runtime_context, worker, checker, max_turns=3)


# WORKER / CHECKER FAILURE


def test_model_failure(runtime_context):
    """Worker failures must result in a deterministic runtime failure."""
    runtime = AgentRuntime()
    worker = MockWorker([RuntimeError("LLM crashed")])
    checker = MockChecker([])

    with isolated_runtime(), pytest.raises(MaxTurnsReachedError):
        _execute(runtime, runtime_context, worker, checker)


def test_checker_reject_and_retry(runtime_context):
    """A retry decision must create a fresh attempt with checker feedback."""
    runtime = AgentRuntime()
    worker = MockWorker(
        [{"output": "bad result", "tool_proposals": []}, {"output": "good result", "tool_proposals": []}]
    )
    checker = MockChecker(
        [
            CheckerDecision(status=CheckerDecisionEnum.RETRY, retry_instruction="fix it"),
            CheckerDecision(status=CheckerDecisionEnum.ACCEPT),
        ]
    )

    with isolated_runtime():
        result = _execute(runtime, runtime_context, worker, checker)

    assert result == "good result"
    assert worker.contexts[1]["feedback"] == "fix it"


def test_max_attempts(runtime_context):
    """An untrusted attachment rules out delivering an unverified answer at the retry limit (ADR-118)."""
    runtime = AgentRuntime()
    worker = MockWorker([{"output": "bad result", "tool_proposals": []}] * 3)
    checker = MockChecker([CheckerDecision(status=CheckerDecisionEnum.RETRY, retry_instruction="fix it")] * 3)

    task = {"description": "test", "attachments": [{"name": "a.txt", "kind": "document", "text": "x"}]}
    with isolated_runtime(), pytest.raises(MaxTurnsReachedError):
        _execute(runtime, runtime_context, worker, checker, task=task, max_attempts=2)


def test_checker_failure(runtime_context):
    """A checker exception must fail closed as an execution failure."""
    runtime = AgentRuntime()
    worker = _successful_worker()
    checker = MockChecker([RuntimeError("Checker crashed")])

    with isolated_runtime(), pytest.raises(MaxTurnsReachedError):
        _execute(runtime, runtime_context, worker, checker)
