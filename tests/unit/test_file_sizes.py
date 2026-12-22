"""
@file tests/unit/test_file_sizes.py
@description Z2: the check that keeps every frontend file within 400 lines
and every backend module within 800 (scripts/check_file_sizes.py) passes on
the repository, finds a file that is too long, and keeps the lists of
files still to split only shrinking.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from script_loader import ROOT, load_script

SCRIPT = ROOT / "scripts" / "check_file_sizes.py"


@pytest.fixture
def check():
    return load_script(SCRIPT)


def _write(root: Path, relative: str, lines: int) -> None:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("x\n" * lines, encoding="utf-8")


def _sandbox(check, tmp_path, monkeypatch, larger):
    monkeypatch.setattr(check, "ROOT", tmp_path)
    monkeypatch.setattr(check, "SOURCES", tmp_path / "frontend" / "src")
    monkeypatch.setattr(check, "LARGER", larger)


def test_the_repository_passes(check):
    assert check.problems() == []


def test_a_new_file_over_the_limit_fails(check, tmp_path, monkeypatch):
    _sandbox(check, tmp_path, monkeypatch, {})
    _write(tmp_path, "frontend/src/components/Big.tsx", 401)
    _write(tmp_path, "frontend/src/components/Small.tsx", 400)
    _write(tmp_path, "frontend/src/notes.md", 900)
    [problem] = check.problems()
    assert problem.startswith("frontend/src/components/Big.tsx: 401 lines")


def test_a_listed_file_may_shrink_but_not_grow(check, tmp_path, monkeypatch):
    _sandbox(check, tmp_path, monkeypatch, {"frontend/src/page.tsx": 500})
    _write(tmp_path, "frontend/src/page.tsx", 480)
    assert check.problems() == []
    _write(tmp_path, "frontend/src/page.tsx", 501)
    [problem] = check.problems()
    assert "may not grow past 500" in problem


def test_a_split_or_removed_file_leaves_the_list(check, tmp_path, monkeypatch):
    _sandbox(check, tmp_path, monkeypatch, {"frontend/src/page.tsx": 500, "frontend/src/gone.css": 450})
    _write(tmp_path, "frontend/src/page.tsx", 390)
    problems = check.problems()
    assert any("page.tsx: 390 lines, now within 400: remove it" in line for line in problems)
    assert any("gone.css: listed in LARGER but missing" in line for line in problems)


def _backend_sandbox(check, tmp_path, monkeypatch, larger):
    monkeypatch.setattr(check, "ROOT", tmp_path)
    monkeypatch.setattr(check, "BACKEND_SOURCES", tmp_path / "backend")
    monkeypatch.setattr(check, "BACKEND_LARGER", larger)


def test_the_backend_of_the_repository_passes(check):
    assert check.backend_problems() == []


def test_the_split_engine_modules_stay_split(check):
    """orchestrator.py, runtime.py and security.py were split: they may not grow back."""
    for relative in (
        "backend/app/agents/orchestrator.py",
        "backend/app/agent_engine/runtime.py",
        "backend/app/core/security.py",
        "backend/app/core/principal.py",
        "backend/app/core/identity_service.py",
        "backend/app/core/policy_engine.py",
    ):
        assert relative not in check.BACKEND_LARGER
        assert check.line_count(check.ROOT / relative) <= check.BACKEND_LIMIT


def test_mcp_bridge_may_only_shrink_from_its_current_length(check):
    """The cap follows the file down (887 after the MCP consolidation), never up."""
    assert set(check.BACKEND_LARGER) <= {"backend/app/skills/mcp_bridge.py"}
    assert all(allowed <= 887 for allowed in check.BACKEND_LARGER.values())


def test_a_backend_module_over_the_limit_fails(check, tmp_path, monkeypatch):
    _backend_sandbox(check, tmp_path, monkeypatch, {})
    _write(tmp_path, "backend/app/agents/big.py", 801)
    _write(tmp_path, "backend/app/agents/small.py", 800)
    _write(tmp_path, "backend/app/agents/__pycache__/big.cpython-312.py", 900)
    _write(tmp_path, "backend/app/evaluation/dataset.json", 2000)
    [problem] = check.backend_problems()
    assert problem.startswith("backend/app/agents/big.py: 801 lines, more than 800")


def test_a_listed_backend_module_may_shrink_but_not_grow(check, tmp_path, monkeypatch):
    _backend_sandbox(check, tmp_path, monkeypatch, {"backend/app/skills/mcp_bridge.py": 914, "backend/gone.py": 900})
    _write(tmp_path, "backend/app/skills/mcp_bridge.py", 915)
    problems = check.backend_problems()
    assert any("may not grow past 914" in line for line in problems)
    assert any("gone.py: listed in BACKEND_LARGER but missing" in line for line in problems)
    _write(tmp_path, "backend/app/skills/mcp_bridge.py", 700)
    assert any("now within 800: remove it from BACKEND_LARGER" in line for line in check.backend_problems())
