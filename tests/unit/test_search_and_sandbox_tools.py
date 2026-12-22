"""
@file tests/unit/test_search_and_sandbox_tools.py
@description The web search and sandbox tools' answers (Z10): results,
nothing found, an empty query, a failing search; code that runs and code
that fails, with its output for the model.
"""

from __future__ import annotations

import json

import pytest

from app.skills import sandbox_skill, web_search
from app.workers.sandbox import SandboxResult


class _Search:
    def __init__(self, results=None, error=None):
        self.results, self.error = results, error

    def text(self, query, max_results):
        assert max_results == 3
        if self.error:
            raise self.error
        return self.results


def test_the_results_go_to_the_model_as_json(monkeypatch):
    found = [{"title": "Rome", "href": "https://example.org", "body": "Capital of Italy"}]
    monkeypatch.setattr(web_search, "DDGS", lambda: _Search(found))
    assert json.loads(web_search.perform_web_search("capital of Italy")) == found


def test_no_result_an_empty_query_and_a_failing_search(monkeypatch):
    monkeypatch.setattr(web_search, "DDGS", lambda: _Search([]))
    assert web_search.perform_web_search("zzz") == "No web results found."

    with pytest.raises(ValueError, match="say what to search for"):
        web_search.perform_web_search("   ")

    monkeypatch.setattr(web_search, "DDGS", lambda: _Search(error=RuntimeError("rate limited")))
    assert web_search.perform_web_search("news") == "Web search error: rate limited"


def _result(exit_code, stdout="", stderr=""):
    return SandboxResult(stdout=stdout, stderr=stderr, exit_code=exit_code)


@pytest.mark.parametrize(
    "tool, method, failed",
    [
        (sandbox_skill.execute_python_code, "execute_python", "Execution failed"),
        (sandbox_skill.execute_shell_script, "execute_shell", "Command failed"),
    ],
)
async def test_the_sandbox_answers_with_the_output_or_the_failure(monkeypatch, tool, method, failed):
    outcomes = [_result(0, stdout="42\n"), _result(1, stdout="partial", stderr="NameError: x")]

    async def run(code):
        return outcomes.pop(0)

    monkeypatch.setattr(sandbox_skill.sandbox_manager, method, run)

    assert await tool("print(42)") == "Output:\n42\n"
    answer = await tool("print(x)")
    assert answer.startswith(f"{failed} (exit code 1):")
    assert "partial" in answer and "NameError: x" in answer


def test_the_skills_offer_their_tools():
    assert web_search.WebSearchSkill().tools == [web_search.perform_web_search]
    assert sandbox_skill.SandboxSkill().tools == [sandbox_skill.execute_python_code, sandbox_skill.execute_shell_script]
