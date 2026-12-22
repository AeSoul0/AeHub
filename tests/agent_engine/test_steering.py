"""
@file tests/agent_engine/test_steering.py
@description Steering a live command (roadmap point 5): the inbox of a
running command, the notes its run reads at the start of a turn, the notes
it never read going back to the Nucleo, and where they sit in the model
input.
"""

from __future__ import annotations

from typing import Any, Dict, List, Tuple

import pytest

from app.agent_engine.model_input import build_input
from app.agent_engine.reply import steering


@pytest.fixture
def published(monkeypatch) -> List[Tuple[str, str, Dict[str, Any]]]:
    sent: List[Tuple[str, str, Dict[str, Any]]] = []

    class Bus:
        async def publish(self, session_id: str, event_type: str, data: Dict[str, Any], **_: Any) -> None:
            sent.append((session_id, event_type, data))

    monkeypatch.setattr("app.core.event_bus.event_bus", Bus())
    return sent


def test_no_running_command_no_note():
    assert steering.steer("owner", "c1", "n1", "shorter") == steering.NOT_RUNNING


async def test_a_note_is_read_at_the_next_turn_and_said_read(published):
    async with steering.steering("owner", "c1", "s1", "w1") as inbox:
        assert inbox is not None
        # Another principal cannot write into it.
        assert steering.steer("someone-else", "c1", "n0", "hi") == steering.NOT_RUNNING
        assert steering.steer("owner", "c1", "n1", "Shorter, please") == steering.ACCEPTED
        assert steering.has_unread("run-1") is False, "no run owns the inbox yet"

        context: Dict[str, Any] = {}
        assert await steering.read_steers("run-1", context) is True
        assert context["steer_notes"] == ["Shorter, please"]
        assert await steering.read_steers("run-1", context) is False, "read once"

        # A subagent's run never reads its parent's notes.
        steering.steer("owner", "c1", "n2", "In English")
        assert await steering.read_steers("sub-run", {}) is False
        assert steering.has_unread("run-1") is True
    assert (
        "s1",
        "answer.steered",
        {"command_id": "c1", "notes": [{"id": "n1", "text": "Shorter, please"}]},
    ) in published
    # The note the run did not read goes back to the Nucleo, to be sent next.
    assert published[-1] == (
        "s1",
        "answer.steer_unread",
        {"command_id": "c1", "notes": [{"id": "n2", "text": "In English"}]},
    )
    assert steering.steer("owner", "c1", "n3", "late") == steering.NOT_RUNNING, "the inbox closed"


async def test_an_inbox_takes_a_bounded_number_of_notes(published):
    async with steering.steering("owner", "c2", "s1", "w1"):
        for index in range(steering.MAX_NOTES):
            assert steering.steer("owner", "c2", f"n{index}", "x") == steering.ACCEPTED
        assert steering.steer("owner", "c2", "over", "x") == steering.FULL


async def test_a_command_without_an_id_has_no_inbox():
    async with steering.steering("", "", "s1", "w1") as inbox:
        assert inbox is None
    assert await steering.read_steers("run", {}) is False


def test_the_notes_are_the_last_thing_the_model_reads():
    messages = build_input(
        {
            "task": {"description": "Summarise the report."},
            "observations": [],
            "steer_notes": ["Shorter, please", "In English"],
        }
    )
    last = messages[-1]
    assert last["role"] == "user"
    assert "1. Shorter, please\n2. In English" in last["content"]
    assert "the latest one wins" in last["content"]
    assert not any("While you were working" in str(item.get("content")) for item in messages[:-1])
