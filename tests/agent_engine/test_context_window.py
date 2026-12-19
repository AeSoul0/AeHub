"""
@file tests/agent_engine/test_context_window.py
@description Context self-management (ADR-087): each model's window bounds
the budget, every model call records how full it got, and a run past the
threshold compacts its conversation as soon as it ends.
"""

from __future__ import annotations

import json

import pytest

from app.agent_engine.application import NativeAgentWorker
from app.agent_engine.checker import AgentChecker
from app.agent_engine.context import DEFAULT_CONTEXT_BUDGET, ContextBudget
from app.agent_engine.runtime import AgentRuntime
from app.agent_engine.state.manager import AgentStateManager
from app.core.security import Principal, RoleEnum
from app.domain.models.runtime_state import AgentRun as DbAgentRun
from app.llm_config.context_window import (
    DEFAULT_COMPACT_AT,
    DEFAULT_LOCAL_WINDOW,
    DEFAULT_WINDOW,
    WINDOW_SHARE,
    compact_threshold,
    context_fill,
    context_window,
    parse_windows,
    window_budget,
    window_known,
)
from app.memory import store as memory_store
from app.memory.store import MemoryStore


@pytest.fixture(autouse=True)
def no_overrides(monkeypatch):
    for name in ("AEHUB_MODEL_CONTEXT", "AEHUB_MODEL_ROLES", "AEHUB_CONTEXT_COMPACT_AT", "AEHUB_CONTEXT_BUDGET"):
        monkeypatch.delenv(name, raising=False)


def test_the_published_windows_are_matched_by_the_start_of_the_name():
    assert context_window("claude-opus-5-5") == 200_000
    assert context_window("gpt-5.5") == 400_000
    assert context_window("gemini-3-pro") == 1_048_576
    # The longest start wins: grok-4 is not grok-3.
    assert context_window("grok-4-fast") == 256_000
    assert context_window("grok-3-mini") == 131_072
    # An OpenRouter name carries its vendor first.
    assert context_window("anthropic/claude-sonnet-5-5") == 200_000
    # Nobody listed it: the common size of a cloud model; a local server's own value.
    assert context_window("mystery-model") == DEFAULT_WINDOW
    assert context_window("qwen3:8b", "local") == DEFAULT_LOCAL_WINDOW


def test_the_setting_overrides_and_adds_windows(monkeypatch):
    monkeypatch.setenv("AEHUB_MODEL_CONTEXT", json.dumps({"qwen3:8b": 8192, "claude-": 1_000_000}))
    assert context_window("qwen3:8b", "local") == 8192
    assert context_window("claude-opus-5-5") == 1_000_000
    assert window_known("qwen3:8b", "local") and not window_known("other:3b", "local")

    # Below 1,000 tokens it is a typo: the setting is refused, and a bad
    # value in the environment leaves the known windows.
    with pytest.raises(ValueError):
        parse_windows(json.dumps({"tiny": 5}))
    with pytest.raises(ValueError):
        parse_windows("[1, 2]")
    monkeypatch.setenv("AEHUB_MODEL_CONTEXT", json.dumps({"qwen3:8b": 8192, "tiny": 5}))
    assert context_window("qwen3:8b", "local") == DEFAULT_LOCAL_WINDOW

    monkeypatch.setenv("AEHUB_MODEL_CONTEXT", "{not json")
    assert context_window("claude-opus-5-5") == 200_000


def test_the_fill_is_the_share_of_the_window():
    assert context_fill("claude-opus-5-5", 0) == 0.0
    assert context_fill("claude-opus-5-5", 120_000) == pytest.approx(0.6)


def test_the_threshold_is_sixty_percent_and_stays_in_its_range(monkeypatch):
    assert compact_threshold() == DEFAULT_COMPACT_AT == 0.6
    monkeypatch.setenv("AEHUB_CONTEXT_COMPACT_AT", "0.75")
    assert compact_threshold() == 0.75
    monkeypatch.setenv("AEHUB_CONTEXT_COMPACT_AT", "0.01")
    assert compact_threshold() == 0.3
    monkeypatch.setenv("AEHUB_CONTEXT_COMPACT_AT", "2")
    assert compact_threshold() == 0.95
    monkeypatch.setenv("AEHUB_CONTEXT_COMPACT_AT", "sixty")
    assert compact_threshold() == 0.6


def test_the_budget_never_exceeds_what_the_smallest_model_can_read(monkeypatch):
    # Cloud models only: their windows are far above the budget.
    monkeypatch.setenv("AEHUB_MODEL_ROLES", json.dumps({"architect": ["anthropic:claude-opus-5-5"]}))
    assert ContextBudget.from_env().total == DEFAULT_CONTEXT_BUDGET

    # A small local model in a chain: a run may fail over to it mid-way.
    monkeypatch.setenv(
        "AEHUB_MODEL_ROLES",
        json.dumps({"architect": ["anthropic:claude-opus-5-5", "local:qwen3:8b"]}),
    )
    monkeypatch.setenv("AEHUB_MODEL_CONTEXT", json.dumps({"qwen3:8b": 16_384}))
    assert window_budget() == int(16_384 * WINDOW_SHARE)
    assert ContextBudget.from_env().total == int(16_384 * WINDOW_SHARE)

    # The triage model does not answer runs: its window does not count.
    monkeypatch.setenv("AEHUB_MODEL_ROLES", json.dumps({"triage": ["local:qwen3:8b"]}))
    assert ContextBudget.from_env().total == DEFAULT_CONTEXT_BUDGET

    # A broken routing leaves the configured budget.
    monkeypatch.setenv("AEHUB_MODEL_ROLES", "{broken")
    assert window_budget() is None
    assert ContextBudget.from_env().total == DEFAULT_CONTEXT_BUDGET


def _episodes(store: MemoryStore, session: str, count: int) -> None:
    for number in range(count):
        store.add(
            f"Task: domanda {number}\nResult: risposta {number}",
            "episode",
            source="runtime",
            session_id=session,
            run_id=f"{session}-run-{number}",
        )


def test_a_full_context_compacts_all_but_the_last_turns(agent_infrastructure, memory_on):
    store = MemoryStore(workspace_id="workspace-087", principal_id="owner-087")
    _episodes(store, "piena", 8)

    # Far below SUMMARY_AFTER: without a full context nothing happens.
    assert store.condense_session("piena") == 0
    assert store.condense_session("piena", compact=True) == 8 - memory_store.RECENT_TURNS
    # The last turns stay whole for the next follow-up.
    assert [hit.content for hit in store.recent_episodes("piena")] == [
        f"Task: domanda {number}\nResult: risposta {number}" for number in range(5, 8)
    ]
    # Nothing left to compact.
    assert store.condense_session("piena", compact=True) == 0
    summary = "\n".join(
        hit.content for hit in store.list(kinds=["episode"], limit=50) if hit.source == memory_store.SUMMARY_SOURCE
    )
    assert "Summary of 5 earlier exchanges" in summary and "- domanda 0 -> risposta 0" in summary


async def _run(runtime: AgentRuntime, worker, checker, session: str, principal: Principal):
    return await runtime.execute_task(
        task={"description": "Riassumi il documento lungo."},
        orchestrator=None,
        worker=NativeAgentWorker(model_provider=worker, system_prompt="You are the ÆHub test worker."),
        checker=AgentChecker(model_provider=checker),
        session_id=session,
        workspace_id=principal.workspace_id,
        principal=principal,
    )


@pytest.mark.parametrize(("input_tokens", "compacted"), [(int(DEFAULT_WINDOW * 0.7), True), (2_000, False)])
async def test_a_run_past_the_threshold_compacts_its_session_when_it_ends(
    agent_infrastructure,
    db_session_factory,
    fake_model,
    memory_on,
    input_tokens,
    compacted,
):
    principal = Principal(id="user-087", role=RoleEnum.USER, workspace_id="workspace-087")
    session = f"session-087-{compacted}"
    _episodes(MemoryStore(workspace_id=principal.workspace_id, principal_id=principal.id), session, 6)

    await _run(
        AgentRuntime(),
        fake_model.adapter([fake_model.text("Ecco il riassunto.", usage=(input_tokens, 50))]),
        fake_model.checker([fake_model.accept()]),
        session,
        principal,
    )

    # The run recorded how full the fake model's window got.
    with db_session_factory() as db:
        run_id = db.query(DbAgentRun).filter(DbAgentRun.session_id == session).one().id
    run = AgentStateManager.load_agent_run(
        run_id,
        session_id=session,
        workspace_id=principal.workspace_id,
        principal_id=principal.id,
    )
    assert run.usage["peak_context_fill"] == pytest.approx(input_tokens / DEFAULT_WINDOW, abs=1e-3)

    store = MemoryStore(workspace_id=principal.workspace_id, principal_id=principal.id)
    runs = [
        hit
        for hit in store.list(kinds=["episode"], limit=100)
        if hit.session_id == session and hit.source != memory_store.SUMMARY_SOURCE
    ]
    # Six earlier runs and this one: compacted, only the last three stay whole.
    assert len(runs) == (memory_store.RECENT_TURNS if compacted else 7)


def test_a_guessed_window_is_named_by_the_configuration_check(monkeypatch):
    from app.core.settings_service import check_configuration

    monkeypatch.setenv("AEHUB_MODEL_ROLES", json.dumps({"architect": ["local:qwen3:8b"], "critic": ["anthropic:claude-opus-5-5"]}))
    [issue] = [issue for issue in check_configuration() if issue.code == "window_unknown"]
    assert issue.severity == "info" and issue.setting == "AEHUB_MODEL_CONTEXT"
    assert issue.params["models"] == "local:qwen3:8b"

    monkeypatch.setenv("AEHUB_MODEL_CONTEXT", json.dumps({"qwen3:8b": 8192}))
    assert not [issue for issue in check_configuration() if issue.code == "window_unknown"]


def test_the_efficiency_view_measures_the_cache_and_the_fill(monkeypatch):
    # ADR-087 measured, not claimed: from the runs' own usage.
    from app.api.runs import efficiency_of
    from app.llm_config.pricing import price_for

    monkeypatch.delenv("AEHUB_CONTEXT_COMPACT_AT", raising=False)
    calls = [
        {"model": "fake-model", "input_tokens": 1_000, "cache_read_tokens": 800, "cache_write_tokens": 0},
        {"model": "fake-model", "input_tokens": 500, "cache_read_tokens": 0, "cache_write_tokens": 400},
    ]
    runs = [
        {"usage": {"calls": calls, "peak_context_fill": 0.7}},
        {"usage": {"calls": [], "peak_context_fill": 0.1}},
        # A run from before ADR-087: no fill recorded.
        {"usage": {"calls": [{"model": "fake-model", "input_tokens": 300}]}},
    ]
    view = efficiency_of(runs)
    price = price_for("fake-model")[0] / 1_000_000
    assert view["input_tokens"] == 1_800
    assert view["cache_read_tokens"] == 800 and view["cache_write_tokens"] == 400
    assert view["cache_hit_ratio"] == pytest.approx(800 / 1_800, abs=1e-4)
    assert view["cache_saved"] == pytest.approx(800 * price * 0.9 - 400 * price * 0.25, rel=1e-4)
    assert view["runs_measured"] == 2
    assert view["average_context_fill"] == pytest.approx(0.4)
    assert view["peak_context_fill"] == pytest.approx(0.7)
    assert view["runs_compacted"] == 1 and view["compact_at"] == 0.6

    empty = efficiency_of([])
    assert empty["cache_hit_ratio"] == 0.0 and empty["runs_measured"] == 0
    assert empty["short_runs"] == empty["long_runs"] == 0 and empty["long_first_try"] == 0.0


def test_the_efficiency_view_counts_first_answers_on_short_and_long_tasks(monkeypatch):
    # ADR-087's open question: does the terse style cost Critic retries on
    # long tasks? Completed runs only; 6 model calls or more is a long task.
    from app.api.runs import LONG_RUN_CALLS, efficiency_of

    monkeypatch.delenv("AEHUB_TERSE_STYLE", raising=False)

    def run(calls: int, attempts: int, status: str = "completed"):
        return {"status": status, "attempts": attempts, "usage": {"calls": [{"model": "m"}] * calls}}

    view = efficiency_of(
        [
            run(1, 1),
            run(2, 1),
            run(3, 2),
            run(LONG_RUN_CALLS, 1),
            run(LONG_RUN_CALLS + 4, 3),
            run(LONG_RUN_CALLS + 1, 2),
            # Not counted: failed, still running, or from before attempts were saved.
            run(1, 1, status="failed"),
            run(9, 0, status="running"),
            run(2, 0),
        ]
    )

    assert view["terse_style"] is True
    assert view["short_runs"] == 3 and view["short_first_try"] == pytest.approx(2 / 3, abs=1e-4)
    assert view["long_runs"] == 3 and view["long_first_try"] == pytest.approx(1 / 3, abs=1e-4)

    monkeypatch.setenv("AEHUB_TERSE_STYLE", "off")
    assert efficiency_of([])["terse_style"] is False
