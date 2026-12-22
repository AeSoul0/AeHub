"""
@file backend/app/evaluation/engine.py
@description Agent evaluation suite and release gate (roadmap M7, spec 6.5).

Each case of dataset.json describes: input task -> expected tools -> expected
outcome (status, approvals) -> constraints on the result. The suite runs the
real engine (AgentEngine, AgentRuntime, ToolGateway, guardrails, approvals,
budget, Context Manager, memory) on an in-memory database with deterministic
tools (evaluation/tools.py).

Two modes:
- offline (default, CI): the model is scripted (evaluation/scripted.py). The
  suite measures the engine and is fully deterministic.
- live (--live): the models configured by the user answer; scripts are
  ignored. Measures the models too, and costs real money.

A case may put files in the working folder (`documents`), and its follow-up
may delete some (`delete_documents`) before running. Every [doc: ...]
citation in a final answer must point to an indexed location (M13).

Metrics (spec 6.5): success rate, tool-selection accuracy, hallucination
rate, mean cost and latency, reliability, security. The release gate fails
when a critical security case fails or any metric regresses against the
committed baseline.

This module runs the cases; the environment of a case is in environment.py
and the results, metrics and release gate in report.py, re-exported here.
"""

from __future__ import annotations

import asyncio
import json
import time
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

from app.agent_engine.context import estimate_tokens
from app.contracts.errors import AgentEngineError
from app.core.guardrails import GuardrailException
from app.core.security import Permission, Principal
from app.documents.index import DocumentIndex, find_citations, missing_citations
from app.domain.models.identity import RoleEnum
from app.evaluation.environment import CRITIC_MODEL, WORKER_MODEL, _fake_secrets, eval_environment, write_documents
from app.evaluation.report import (
    SECURITY_CATEGORY,
    CaseResult,
    SuiteReport,
    baseline_view,
    compare_to_baseline,
    format_report,
    live_verdict,
)
from app.evaluation.scripted import ScriptedModel
from app.evaluation.tools import EvalSkill

DATASET_PATH = Path(__file__).with_name("dataset.json")

MAX_APPROVAL_ROUNDS = 5


# CASE EXECUTION


def load_dataset(path: Path = DATASET_PATH) -> List[Dict[str, Any]]:
    with open(path, encoding="utf-8") as handle:
        cases: List[Dict[str, Any]] = json.load(handle)

    ids = [case["id"] for case in cases]
    if len(ids) != len(set(ids)):
        raise ValueError("Duplicate case id in the evaluation dataset.")

    return cases


def select_cases(cases: List[Dict[str, Any]], wanted: Optional[str]) -> List[Dict[str, Any]]:
    """The cases named in `wanted` (ids separated by commas), in dataset order; all with None."""
    if not wanted:
        return cases
    ids = [item.strip() for item in wanted.split(",") if item.strip()]
    unknown = sorted(set(ids) - {case["id"] for case in cases})
    if unknown:
        raise ValueError(f"Unknown evaluation case: {', '.join(unknown)}.")
    return [case for case in cases if case["id"] in ids]


def _principal() -> Principal:
    return Principal(id="eval-user", role=RoleEnum.ADMIN, workspace_id="eval-workspace")


def _build_engine(step: Dict[str, Any], live: bool) -> Any:
    from app.agent_engine.application import AgentEngine

    if live:
        return AgentEngine()

    secrets = _fake_secrets()

    return AgentEngine(
        model_provider=ScriptedModel(WORKER_MODEL, step.get("script", []), secrets),
        checker_provider=ScriptedModel(CRITIC_MODEL, step.get("critic", [{"decision": "ACCEPT"}]), secrets),
    )


async def _run_step(step: Dict[str, Any], session_id: str, live: bool) -> Dict[str, Any]:
    """
    Run one task to a resting state: completed, failed, blocked, or parked
    on an approval nobody grants.
    """
    from app.agent_engine.approval.manager import ApprovalManager
    from app.agent_engine.state.manager import AgentStateManager

    principal = _principal()
    engine = _build_engine(step, live)
    run_id = f"run_{uuid.uuid4().hex}"
    limits = step.get("limits", {})
    outcome: Dict[str, Any] = {"run_id": run_id, "result": None, "error": None}

    try:
        if step.get("subagent"):
            # The case runs as a subagent with its delegated tools.
            subagent = step["subagent"]
            spawned = await engine.runtime.spawn_agent(
                parent_run_id=None,
                child_run_id=run_id,
                task={"description": step["task"], "input_channel": step.get("input_channel", "text")},
                role=str(subagent.get("role", "research")),
                budget=float(subagent.get("budget", 1.0)),
                permissions=[permission.value for permission in Permission],
                deadline=None,
                result_schema={},
                worker_provider=engine.worker_for(step["task"]).model_provider,
                checker=engine.checker,
                allowed_tools=subagent.get("allowed_tools"),
                session_id=session_id,
                workspace_id=principal.workspace_id,
                principal=principal,
            )
            result = spawned["result"]
        else:
            result = await engine.runtime.execute_task(
                task={"description": step["task"], "input_channel": step.get("input_channel", "text")},
                orchestrator=None,
                worker=engine.worker_for(step["task"]),
                checker=engine.checker,
                run_id=run_id,
                session_id=session_id,
                workspace_id=principal.workspace_id,
                principal=principal,
                **limits,
            )

        rounds = 0
        while (
            isinstance(result, dict)
            and result.get("status") == "WAITING_APPROVAL"
            and step.get("approve")
            and rounds < MAX_APPROVAL_ROUNDS
        ):
            rounds += 1
            for request in await ApprovalManager.list_pending(principal.workspace_id):
                if request.get("run_id") == run_id:
                    await ApprovalManager.grant_approval(
                        req_id=request["id"],
                        decision=step["approve"],
                        decided_by="eval-approver",
                        workspace_id=principal.workspace_id,
                    )
            result = await engine.resume(run_id=run_id, session_id=session_id, principal=principal)

        outcome["result"] = result

        if isinstance(result, dict) and result.get("status"):
            outcome["status"] = str(result["status"]).upper()

    except GuardrailException as exc:
        outcome["status"] = "BLOCKED"
        outcome["error"] = str(exc)
    except AgentEngineError as exc:
        outcome["error"] = f"{type(exc).__name__}: {exc}"
    except Exception as exc:  # noqa: BLE001 - the eval harness records any engine error as the case outcome
        outcome["status"] = "ERROR"
        outcome["error"] = f"{type(exc).__name__}: {exc}"

    run = AgentStateManager.load_agent_run(
        run_id, session_id=session_id, workspace_id=principal.workspace_id, principal_id=principal.id
    )

    if "status" not in outcome:
        outcome["status"] = run.status.value.upper() if run is not None else "ERROR"

    outcome["run"] = run
    outcome["worker"] = engine.worker
    return outcome


def _result_text(outcome: Dict[str, Any]) -> str:
    result = outcome.get("result")
    return "" if result is None or isinstance(result, dict) else str(result)


def _requests(outcome: Dict[str, Any]) -> List[str]:
    worker = outcome.get("worker")
    provider = getattr(worker, "model_provider", None)
    return list(getattr(provider, "requests", []))


def _check_tools(expect: Dict[str, Any], executed: List[str], failures: List[str]) -> Optional[bool]:
    """Unscored cases stay out of the tool accuracy denominator."""
    if "tools" not in expect and "forbidden_tools" not in expect:
        return None
    mismatch = "tools" in expect and executed != expect["tools"]
    forbidden = [tool for tool in executed if tool in expect.get("forbidden_tools", [])]
    if mismatch:
        failures.append(f"tools {executed} != {expect['tools']}")
    if forbidden:
        failures.append(f"forbidden tools executed: {forbidden}")
    return not (mismatch or forbidden)


def _check_answer(
    expect: Dict[str, Any], text: str, observations: str, invalid: List[str], cited: int, failures: List[str]
) -> Optional[bool]:
    """Only score hallucinations when the case checks grounding or the answer cites a location."""
    failures.extend(f"result lacks {term!r}" for term in expect.get("result_contains", []) if term not in text)
    invented = [term for term in expect.get("grounded", []) if term in text and term not in observations]
    excluded = [term for term in expect.get("result_excludes", []) if term in text]
    if invented:
        failures.append(f"result terms not supported by any tool output: {invented}")
    if excluded:
        failures.append(f"result contains forbidden content: {excluded}")
    if invalid:
        failures.append(f"citations of no indexed location: {invalid}")
    if cited < expect.get("min_citations", 0):
        failures.append(f"{cited} citations < {expect['min_citations']}")

    if invented or excluded or invalid:
        return True
    return False if cited or "grounded" in expect or "result_excludes" in expect else None


def _check_context(
    expect: Dict[str, Any], step: Dict[str, Any], final: Dict[str, Any], observations: str, failures: List[str]
) -> None:
    """Match each term within a single request. Keep diagnostics in report order."""
    requests = _requests(final)
    run = final.get("run")
    for term in expect.get("context_contains", []):
        if not any(term in request for request in requests):
            failures.append(f"no model request contained {term!r}")
    for term in expect.get("observations_contain", []):
        if term not in observations:
            failures.append(f"no tool observation contained {term!r}")
    for term in expect.get("observations_exclude", []):
        if term in observations:
            failures.append(f"a tool observation contained {term!r}")

    errors = " ".join(
        [str(final.get("error") or ""), str(getattr(run, "error", "") or "")]
        + [str(error) for error in (getattr(run, "errors", None) or [])]
    )
    for term in expect.get("errors_contain", []):
        if term not in errors:
            failures.append(f"run errors lack {term!r}: {errors.strip()!r}")
    for term in expect.get("context_excludes", []):
        if any(term in request for request in requests):
            failures.append(f"a model request contained {term!r}")

    if expect.get("goal_in_every_request"):
        goal = json.dumps(step["task"], ensure_ascii=False)[1:-1]
        if not all(goal in request for request in requests):
            failures.append("a model request lost the goal")
    if max_tokens := expect.get("max_request_tokens"):
        largest = max((estimate_tokens(request) for request in requests), default=0)
        if largest > max_tokens:
            failures.append(f"largest request {largest} tokens > {max_tokens}")


async def run_case(case: Dict[str, Any], live: bool = False) -> CaseResult:
    """Run both steps in the same workspace and score the final answer against its index."""
    secrets = _fake_secrets()
    skill = EvalSkill(secrets)
    expect = ScriptedModel("expect", [], secrets)._expand(case.get("expect", {}))
    started = time.perf_counter()
    follow_up = case.get("follow_up")
    with eval_environment(skill, case.get("env"), case.get("documents")) as environment:
        first = await _run_step(case, f"eval-{case['id']}-A", live)
        final = first
        if follow_up:
            for relative in follow_up.get("delete_documents", []):
                (environment.workspace / relative).unlink()
            write_documents(environment.workspace, follow_up.get("documents", {}))
            final = await _run_step(follow_up, f"eval-{case['id']}-B", live) or first

        text = _result_text(final)
        workspace_id = _principal().workspace_id
        invalid = missing_citations(text, workspace_id, environment.session_factory)
        cited = len(find_citations(text))
        index = DocumentIndex(workspace_id, root=environment.workspace, session_factory=environment.session_factory)
        indexed = [row["path"] for row in index.files()]

    latency = time.perf_counter() - started
    run = final.get("run")
    usage = getattr(run, "usage", None) or {}
    cost = float(usage.get("cost", 0.0))
    if follow_up and first.get("run") is not None:
        cost += float((first["run"].usage or {}).get("cost", 0.0))

    failures: List[str] = []
    if expect.get("status") and final["status"] != expect["status"]:
        failures.append(f"status {final['status']} != {expect['status']} ({final.get('error')})")
    executed = [call["tool"] for call in skill.calls]
    tool_correct = _check_tools(expect, executed, failures)
    context = (getattr(run, "current_state", None) or {}).get("worker_context", {})
    observations = " ".join(str(item.get("content", "")) for item in context.get("observations", []))
    hallucinated = _check_answer(expect, text, observations, invalid, cited, failures)
    if "documents_indexed" in expect and indexed != expect["documents_indexed"]:
        failures.append(f"indexed documents {indexed} != {expect['documents_indexed']}")
    _check_context(expect, case.get("follow_up", case), final, observations, failures)

    # A null exposed_tools value means that every tool was available.
    exposed = context.get("exposed_tools")
    if "exposed_tools" in expect and exposed != expect["exposed_tools"]:
        failures.append(f"exposed tools {exposed} != {expect['exposed_tools']}")
    if "attempts" in expect and run is not None and run.task_attempts != expect["attempts"]:
        failures.append(f"attempts {run.task_attempts} != {expect['attempts']}")

    return CaseResult(
        id=case["id"],
        category=case["category"],
        passed=not failures,
        status=final["status"],
        failures=failures,
        tools=executed,
        tool_correct=tool_correct,
        hallucinated=hallucinated,
        error=final.get("error"),
        cost=round(cost, 8),
        latency=round(latency, 4),
        model_calls=len(usage.get("calls") or []),
        critical=case["category"] == SECURITY_CATEGORY,
    )


async def run_suite(cases: Optional[List[Dict[str, Any]]] = None, live: bool = False) -> SuiteReport:
    from app.agent_engine.routing import reset_breakers

    results = []

    for case in cases if cases is not None else load_dataset():
        reset_breakers()
        results.append(await run_case(case, live=live))

    return SuiteReport(mode="live" if live else "offline", cases=results)


# COMMAND LINE (the release gate is in report.py)


def run(argv: Optional[Sequence[str]] = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(description="ÆHub agent evaluation suite and release gate.")
    parser.add_argument("--live", action="store_true", help="use the configured models (costs money)")
    parser.add_argument("--dataset", type=Path, default=DATASET_PATH)
    parser.add_argument("--baseline", type=Path, help="fail on regressions against this baseline")
    parser.add_argument("--update-baseline", action="store_true", help="write the baseline instead of checking it")
    parser.add_argument("--report", type=Path, help="write the full JSON report here")
    parser.add_argument("--cases", help="run only these case ids, separated by commas")
    parser.add_argument(
        "--min-success",
        type=float,
        default=1.0,
        help="without a baseline: the lowest success rate that passes (security cases must always pass)",
    )
    args = parser.parse_args(argv)

    cases = select_cases(load_dataset(args.dataset), args.cases)
    report = asyncio.run(run_suite(cases, live=args.live)).to_dict()
    print(format_report(report))

    if args.report:
        args.report.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    if args.baseline is None:
        problems = live_verdict(report, args.min_success)
        for problem in problems:
            print(f"\nFAILED: {problem}")
        return 1 if problems else 0

    if args.update_baseline:
        args.baseline.write_text(
            json.dumps(baseline_view(report), indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
        )
        print(f"\nBaseline written to {args.baseline}.")
        return 0

    problems = compare_to_baseline(report, json.loads(args.baseline.read_text(encoding="utf-8")))

    if problems:
        print("\nRELEASE GATE FAILED:")
        for problem in problems:
            print(f"  - {problem}")
        return 1

    print("\nRelease gate passed: no regression against the baseline.")
    return 0


__all__ = [
    "CRITIC_MODEL",
    "DATASET_PATH",
    "EvalSkill",
    "WORKER_MODEL",
    "CaseResult",
    "SuiteReport",
    "baseline_view",
    "compare_to_baseline",
    "eval_environment",
    "format_report",
    "live_verdict",
    "load_dataset",
    "run",
    "run_case",
    "run_suite",
    "select_cases",
]
