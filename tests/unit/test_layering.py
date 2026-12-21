"""
@file tests/unit/test_layering.py
@description ADR-081: the layers of the backend stay as they are.

- The core never imports the agent engine, not even inside a function: the
  settings, the security and the public errors use app.contracts and
  app.llm_config, and the engine registers what the core must call.
- app.contracts and app.llm_config import nothing of the engine, of the
  agents or of the API.
- No module of app/ imports itself back through others, counting the
  imports inside functions too (Tarjan's strongly connected components).
"""

from __future__ import annotations

import ast
import sys
from pathlib import Path
from typing import Dict, Iterator, List, Set, Tuple

APP = Path(__file__).resolve().parents[2] / "backend" / "app"


def _modules() -> Dict[str, Path]:
    modules: Dict[str, Path] = {}
    for path in APP.rglob("*.py"):
        name = ".".join(("app",) + path.relative_to(APP).with_suffix("").parts)
        modules[name.removesuffix(".__init__")] = path
    return modules


MODULES = _modules()


def _imports(path: Path) -> Iterator[Tuple[str, int]]:
    """(module, line) of every import of app, top-level or inside a function."""
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            for alias in node.names:
                yield alias.name, node.lineno
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            # "from pkg import sub" imports the submodule, not the package.
            subs = [f"{node.module}.{alias.name}" for alias in node.names if f"{node.module}.{alias.name}" in MODULES]
            for name in subs:
                yield name, node.lineno
            if len(subs) < len(node.names):
                yield node.module, node.lineno


def _graph() -> Dict[str, Set[str]]:
    return {
        name: {target for target, _ in _imports(path) if target in MODULES and target != name}
        for name, path in MODULES.items()
    }


def _cycles(graph: Dict[str, Set[str]]) -> List[List[str]]:
    index: Dict[str, int] = {}
    low: Dict[str, int] = {}
    stack: List[str] = []
    on_stack: Set[str] = set()
    found: List[List[str]] = []
    counter = [0]

    def visit(node: str) -> None:
        index[node] = low[node] = counter[0]
        counter[0] += 1
        stack.append(node)
        on_stack.add(node)
        for target in graph[node]:
            if target not in index:
                visit(target)
                low[node] = min(low[node], low[target])
            elif target in on_stack:
                low[node] = min(low[node], index[target])
        if low[node] == index[node]:
            group = []
            while True:
                member = stack.pop()
                on_stack.discard(member)
                group.append(member)
                if member == node:
                    break
            if len(group) > 1:
                found.append(sorted(group))

    limit = sys.getrecursionlimit()
    sys.setrecursionlimit(max(limit, 10_000))
    try:
        for node in graph:
            if node not in index:
                visit(node)
    finally:
        sys.setrecursionlimit(limit)
    return found


def _offending(prefix: str, forbidden: Tuple[str, ...]) -> List[str]:
    return [
        f"{name}:{line} imports {target}"
        for name, path in MODULES.items()
        if name == prefix or name.startswith(prefix + ".")
        for target, line in _imports(path)
        if any(target == layer or target.startswith(layer + ".") for layer in forbidden)
    ]


def test_the_core_never_imports_the_engine():
    assert _offending("app.core", ("app.agent_engine", "app.agents", "app.skills")) == []


def test_the_shared_layers_import_nothing_above_them():
    above = ("app.agent_engine", "app.agents", "app.api", "app.skills", "app.runtime")
    assert (
        _offending(
            "app.contracts",
            above
            + (
                "app.core.security",
                "app.core.principal",
                "app.core.identity_service",
                "app.core.policy_engine",
                "app.core.settings_service",
            ),
        )
        == []
    )
    assert _offending("app.llm_config", above) == []


def test_no_import_cycles_not_even_inside_functions():
    assert _cycles(_graph()) == []


def test_the_check_sees_a_cycle_and_a_submodule():
    graph = {"a": {"b"}, "b": {"c"}, "c": {"a"}, "d": {"a"}}
    assert _cycles(graph) == [["a", "b", "c"]]
    # The detector itself reads the real tree.
    assert "app.agent_engine.runtime" in MODULES and len(MODULES) > 150
