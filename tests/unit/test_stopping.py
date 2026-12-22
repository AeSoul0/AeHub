"""
@file tests/unit/test_stopping.py
@description Z4: a run stopped while a tool works in a thread stops that
tool too, at its next check, instead of leaving it going in the background.
"""

from __future__ import annotations

import asyncio
import threading

import pytest

from app.agent_engine.control import CancellationToken, RunCancelledError, run_interruptible
from app.agent_engine.runtime import AgentRuntime
from app.core.stopping import STOP_GRACE_SECONDS, ToolStopped, check_stop, run_stoppable, stop_requested
from app.skills import files_skill


class Worker:
    """
    A thread tool that works in small units and checks the stop between them.
    """

    def __init__(self) -> None:
        self.started = threading.Event()
        self.units = 0
        self.ended_by: str = ""

    def __call__(self) -> str:
        self.started.set()
        try:
            for _ in range(1000):
                check_stop()
                self.units += 1
                threading.Event().wait(0.01)
        except ToolStopped:
            self.ended_by = "stop"
            raise
        self.ended_by = "end"
        return "done"


def test_outside_a_stoppable_tool_nothing_is_stopped():
    assert stop_requested() is False
    check_stop()


async def test_a_thread_tool_ends_by_itself_when_nobody_stops_it():
    calls = []

    def quick(value: int) -> int:
        calls.append(stop_requested())
        return value * 2

    assert await run_stoppable(quick, 21) == 42
    assert calls == [False]


async def test_cancelling_the_caller_stops_the_thread_at_its_next_check():
    worker = Worker()
    task = asyncio.ensure_future(run_stoppable(worker))
    await asyncio.to_thread(worker.started.wait, 5)

    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await asyncio.wait_for(task, timeout=STOP_GRACE_SECONDS + 1)

    # The thread is over when the cancellation goes on, not still counting.
    assert worker.ended_by == "stop"
    units = worker.units
    await asyncio.sleep(0.05)
    assert worker.units == units < 1000


async def test_a_stopped_run_stops_its_thread_tool():
    worker = Worker()
    token = CancellationToken()
    step = asyncio.ensure_future(
        run_interruptible(AgentRuntime._execute_registered_tool(worker, {}, session_id="s1", workspace_id="w1"), token)
    )
    await asyncio.to_thread(worker.started.wait, 5)

    token.cancel("Stopped from the Nucleo.")

    with pytest.raises(RunCancelledError):
        await step
    assert worker.ended_by == "stop"


async def test_a_stopped_file_search_ends_between_folders(tmp_path, monkeypatch):
    for number in range(30):
        folder = tmp_path / f"folder{number:02d}"
        folder.mkdir()
        (folder / "note.txt").write_text("nothing here", encoding="utf-8")
    monkeypatch.setenv("AEHUB_ALLOWED_DIRS", str(tmp_path))

    seen = []
    reached = threading.Event()
    go_on = threading.Event()
    walk = files_skill.os.walk

    def slow_walk(root, *args, **kwargs):
        for entry in walk(root, *args, **kwargs):
            seen.append(entry[0])
            if len(seen) == 3:
                reached.set()
                go_on.wait(5)
            yield entry

    monkeypatch.setattr(files_skill.os, "walk", slow_walk)

    task = asyncio.ensure_future(files_skill.find_files("note", str(tmp_path)))
    await asyncio.to_thread(reached.wait, 5)
    threading.Timer(0.1, go_on.set).start()
    task.cancel()

    with pytest.raises(asyncio.CancelledError):
        await task
    # The folder it was on is the last one: none after the stop is read.
    assert len(seen) == 3
