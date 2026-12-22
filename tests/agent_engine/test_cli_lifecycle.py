"""
@file tests/agent_engine/test_cli_lifecycle.py
@description Shared CLI probes and turns must not outlive their caller or publish stale status.
"""

import asyncio
import os
import sys
from unittest.mock import AsyncMock

import pytest

from app.agent_engine.adapters.cli_turn import model_for, run_process
from app.llm_config import cli


@pytest.mark.parametrize("operation", ["probe", "turn"])
async def test_cancellation_reaps_the_child(monkeypatch, tmp_path, operation):
    launch = asyncio.create_subprocess_exec
    started = asyncio.get_running_loop().create_future()

    async def record(*args, **kwargs):
        process = await launch(*args, **kwargs)
        started.set_result(process)
        return process

    monkeypatch.setattr(asyncio, "create_subprocess_exec", record)
    args = [sys.executable, "-c", "import time; time.sleep(20)"]
    env = dict(os.environ)
    if operation == "probe":
        request = cli.probe(*args, env=env, timeout=10)
    else:
        # A child which never reads the prompt leaves stdin.drain() blocked.
        request = run_process(args, tmp_path, env, 10, lambda: b"x" * 4_000_000, asyncio.StreamReader.read)
    task = asyncio.create_task(request)
    child = await asyncio.wait_for(started, 5)
    try:
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert child.returncode is not None
    finally:
        if child.returncode is None:
            child.kill()
            await child.wait()


async def test_invalid_payload_never_launches_the_cli(monkeypatch, tmp_path):
    launch = AsyncMock(side_effect=AssertionError("unexpected child"))
    monkeypatch.setattr(asyncio, "create_subprocess_exec", launch)

    def invalid():
        raise ValueError("invalid transcript")

    with pytest.raises(ValueError, match="invalid transcript"):
        await run_process(["cli"], tmp_path, {}, 10, invalid, asyncio.StreamReader.read)
    launch.assert_not_called()


@pytest.mark.parametrize("action", ["forget", "signed_out", "refresh"])
async def test_late_check_cannot_restore_an_old_account(monkeypatch, action):
    state = cli.PlanState()
    monkeypatch.setattr(cli, "check_version", AsyncMock(return_value=(True, "1")))
    started, release = asyncio.Event(), asyncio.Event()

    async def old(path, status):
        started.set()
        await release.wait()
        status["signed_in"] = True
        return {"old": True}

    async def fresh(path, status):
        status["signed_in"] = False
        return {"fresh": True}

    def check(reader):
        return state.check(True, lambda: "cli", dict, reader)

    pending = asyncio.create_task(check(old))
    await started.wait()
    if action == "refresh":
        latest = await check(fresh)
    elif action == "signed_out":
        state.note_failure("signed_out", "expired")
    else:
        state.forget_status()
    release.set()
    result = await pending
    if action == "refresh":
        assert state.cached_status() == latest == result
        assert state.usage == {"fresh": True}
    else:
        assert state.cached_status() is None
        assert result["signed_in"] is False
        assert not state.usage
        if action == "signed_out":
            assert state.limit["code"] == "expired"


async def test_invalidated_limits_are_not_republished(monkeypatch):
    from app.llm_config import claude_code, gemini_plan, provider_limits, vibe

    for plan in (claude_code, gemini_plan, vibe):
        monkeypatch.setattr(plan, "check", AsyncMock())
    monkeypatch.setattr(provider_limits, "ORDER", ["openrouter"])
    monkeypatch.setattr(provider_limits, "_cache", None)

    async def read(client):
        provider_limits.invalidate()

    query = AsyncMock(side_effect=read)
    monkeypatch.setattr(provider_limits, "_openrouter", query)
    await provider_limits.limits()
    await provider_limits.limits()
    assert query.await_count == 2


async def test_failed_write_interrupts_output_read(monkeypatch, tmp_path):
    launch = asyncio.create_subprocess_exec

    async def broken_pipe(*args, **kwargs):
        process = await launch(*args, **kwargs)
        monkeypatch.setattr(process.stdin, "drain", AsyncMock(side_effect=BrokenPipeError))
        return process

    monkeypatch.setattr(asyncio, "create_subprocess_exec", broken_pipe)
    args = [sys.executable, "-c", "import time; time.sleep(20)"]
    with pytest.raises(BrokenPipeError):
        await run_process(args, tmp_path, dict(os.environ), 1, lambda: b"test", asyncio.StreamReader.read)


async def test_closing_the_stream_waits_for_turn_cleanup():
    stopped = asyncio.Event()

    async def run(messages, info, on_text):
        try:
            await on_text("started")
            await asyncio.Event().wait()
        finally:
            await asyncio.sleep(0)
            stopped.set()

    model = model_for("test", run, lambda turn: None)
    stream = model.stream_function([], None)
    assert await anext(stream) == "started"
    await stream.aclose()
    assert stopped.is_set()
