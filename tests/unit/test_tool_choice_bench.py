"""
@file tests/unit/test_tool_choice_bench.py
@description Z8 (ADR-073): the tool choice benchmark. Every tool of ÆHub,
those that need a setup included, has requests in Italian and English and
is picked for them; a tool without requests, a request for a tool that does
not exist, a drop and a request that matches nothing fail the gate.
"""

from __future__ import annotations

import json
from pathlib import Path

from app.evaluation import tool_choice

ROOT = Path(__file__).resolve().parents[2]


def test_every_tool_is_picked_for_its_requests():
    report = tool_choice.run_bench()
    baseline = json.loads((ROOT / "evals" / "tool_choice_baseline.json").read_text(encoding="utf-8"))

    assert tool_choice.compare(report, baseline) == []
    # The tools that exist only once set up are in the benchmark too.
    assert {"open_app", "home_set_light", "home_unlock", "browse_and_extract"} <= {r["tool"] for r in report["results"]}
    requests = json.loads(tool_choice.REQUESTS_PATH.read_text(encoding="utf-8"))
    assert all(len(phrases) >= 4 for phrases in requests.values())


def test_the_gate_catches_missing_and_unknown_tools_and_drops():
    report = {
        "missing_tools": ["new_tool"],
        "unknown_tools": ["gone_tool"],
        "metrics": {"accuracy": 0.9},
        "results": [{"tool": "a", "request": "do a", "picked": False}],
    }
    baseline = {"metrics": {"accuracy": 1.0}, "picked": [{"tool": "a", "request": "do a"}]}

    problems = tool_choice.compare(report, baseline)

    assert any("new_tool" in problem for problem in problems)
    assert any("gone_tool" in problem for problem in problems)
    assert any(problem.startswith("accuracy regressed") for problem in problems)
    assert any(problem.startswith("accuracy below the floor") for problem in problems)
    assert any("do a" in problem for problem in problems)


def test_a_request_that_matches_nothing_is_a_miss():
    registry = tool_choice.product_registry()
    report = tool_choice.run_bench({"set_timer": ["xyzzy plugh"]}, registry=registry)

    [result] = report["results"]
    assert result["fallback"] is True and result["picked"] is False
    assert report["metrics"]["accuracy"] == 0.0
