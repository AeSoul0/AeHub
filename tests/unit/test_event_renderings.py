"""
@file tests/unit/test_event_renderings.py
@description Z3: every event the backend publishes is shown somewhere, in
the Nucleo or on the RUN pages, or has a written reason not to be.

The test reads the backend's source for the events it publishes (the type
given to event_bus.publish, EventDispatcher.dispatch, the runtime's _notify
and the helpers around them), and the frontend's source for the events it
handles (a `case "x.y":` or a comparison with "x.y"). An event without a
handler fails here, and so does a handler for an event the backend no
longer publishes.

Today every event has its rendering, so NOT_SHOWN is empty.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path
from typing import Dict, Set

REPO = Path(__file__).resolve().parents[2]
BACKEND = REPO / "backend" / "app"
FRONTEND = REPO / "frontend" / "src"

_EVENT = re.compile(r"[a-z_]+\.[a-z_]+")
_PUBLISHER = re.compile(r"publish|dispatch|_notify")
_HANDLED = re.compile(r"""(?:case\s+|===\s*|!==\s*)"([a-z_]+\.[a-z_]+)"|"([a-z_]+\.[a-z_]+)"\s*(?:===|!==)""")

# Events the backend publishes that are not shown, and why.
NOT_SHOWN: Dict[str, str] = {}


def _names(node: ast.AST) -> Set[str]:
    """The event types a call argument can be: a string, or either branch of an if."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str) and _EVENT.fullmatch(node.value):
        return {node.value}
    if isinstance(node, ast.IfExp):
        return _names(node.body) | _names(node.orelse)
    return set()


def published() -> Set[str]:
    """Every event type the backend publishes."""
    events: Set[str] = set()
    for path in BACKEND.rglob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and _PUBLISHER.search(ast.unparse(node.func).rsplit(".", 1)[-1]):
                for argument in [*node.args, *(keyword.value for keyword in node.keywords)]:
                    events |= _names(argument)
            # The live events of the engine travel inside one envelope
            # (LIVE_EVENT_TYPE); the stream sends its own first event.
            if isinstance(node, ast.Assign) and any(
                isinstance(target, ast.Name) and target.id.endswith("_EVENT_TYPE") for target in node.targets
            ):
                events |= _names(node.value)
    return events


def handled() -> Set[str]:
    """Every event type the frontend handles."""
    events: Set[str] = set()
    for path in FRONTEND.rglob("*"):
        if path.suffix in (".ts", ".tsx"):
            for match in _HANDLED.finditer(path.read_text(encoding="utf-8")):
                events.add(match.group(1) or match.group(2))
    return events


def test_the_scans_find_the_events():
    assert {
        "run.started",
        "answer.final",
        "checker.accepted",
        "budget.exceeded",
        "engine.event",
        "stream.open",
    } <= published()
    assert {"run.started", "answer.final", "engine.event"} <= handled()


def test_every_event_is_shown_or_has_a_reason():
    missing = published() - handled() - set(NOT_SHOWN)
    assert not missing, (
        "Events the backend publishes and the frontend never shows: give each a rendering "
        f"in the Nucleo or on the RUN pages, or a reason in NOT_SHOWN: {sorted(missing)}"
    )


def test_every_handled_event_is_still_published():
    families = {event.split(".")[0] for event in published()}
    stale = {event for event in handled() if event.split(".")[0] in families} - published()
    assert not stale, f"The frontend handles events the backend no longer publishes: {sorted(stale)}"


def test_the_reasons_are_for_events_that_exist():
    for event in NOT_SHOWN:
        assert event in published(), f"{event} is not published any more"
        assert event not in handled(), f"{event} is shown now: remove its reason"
