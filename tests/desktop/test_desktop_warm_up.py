"""
@file tests/desktop/test_desktop_warm_up.py
@description The model libraries load in the background after the start
(ADR-119), on the system the app runs on.

Where that goes wrong:

- the app's start waits for them, or the first question still does;
- a provider with no key, or an invalid routing, stops the others or the app;
- libraries of providers the owner does not use are loaded too;
- the warm-up sends something to a model, which would cost money;
- the window closed while they load leaves the engine running.

The last two need PostgreSQL with pgvector, like the experience suite.
"""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from desktop_harness import (  # noqa: E402 - the folder is put on the path above
    AVAILABLE,
    BACKEND,
    EXPORT,
    Engine,
    FakeModelServer,
    require_or_skip_reason,
    running_engine,
    wait_for,
)

from app.agent_engine import warm_up  # noqa: E402

ROLES = {
    "architect": ["anthropic:claude-x", "openai:gpt-x"],
    "research": ["openai:gpt-y"],
    "fast_worker": ["openai:gpt-y"],
    "triage": ["openai:gpt-small"],
    "critic": ["groq:judge"],
}


@pytest.fixture
def roles(monkeypatch):
    monkeypatch.setenv("AEHUB_MODEL_ROLES", json.dumps(ROLES))


def test_one_model_for_each_configured_provider_the_chat_one_first(roles):
    assert [target.label for target in warm_up._targets()] == ["openai:gpt-small", "anthropic:claude-x", "groq:judge"]


def test_a_provider_without_a_key_does_not_stop_the_others(roles, monkeypatch):
    def prepare(adapter):
        if adapter.provider == "openai":
            raise RuntimeError("An API key is required")

    monkeypatch.setattr(warm_up, "_prepared_model", prepare)
    assert warm_up.load_model_libraries() == ["anthropic", "groq"]


def test_an_invalid_routing_does_not_stop_the_app(monkeypatch):
    monkeypatch.setenv("AEHUB_MODEL_ROLES", "{not json")
    asyncio.run(warm_up.warm_up(delay=0))


def test_it_runs_off_the_event_loop_and_a_close_before_it_starts_cancels_it(monkeypatch):
    threads = []
    monkeypatch.setattr(warm_up, "load_model_libraries", lambda: threads.append(threading.current_thread()) or [])
    asyncio.run(warm_up.warm_up(delay=0))
    assert len(threads) == 1 and threads[0] is not threading.main_thread()

    async def closed_at_once():
        task = asyncio.create_task(warm_up.warm_up(delay=60))
        await asyncio.sleep(0)
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        return task.cancelled()

    assert asyncio.run(closed_at_once()) and len(threads) == 1


def test_a_fresh_start_loads_only_the_configured_libraries_and_only_in_the_warm_up():
    """In a new process, as the app is: nothing at import, then OpenAI's library and not the others'."""
    code = (
        "import json, sys, main\n"
        "from app.agent_engine.warm_up import load_model_libraries\n"
        "names = ('pydantic_ai', 'openai', 'anthropic', 'groq')\n"
        "before = [name for name in names if name in sys.modules]\n"
        "ready = load_model_libraries()\n"
        "print('RESULT' + json.dumps([before, ready, [name for name in names if name in sys.modules]]))\n"
    )
    env = {
        **os.environ,
        "PYTHONPATH": str(BACKEND),
        "PYTHONIOENCODING": "utf-8",
        "POSTGRES_URL": "postgresql://nobody:x@127.0.0.1:1/none",
        "REDIS_URL": "memory://",
        "AEHUB_SECRET_KEY": "test",
        "AEHUB_MODEL_ROLES": json.dumps({role: ["local:a" if role != "critic" else "local:b"] for role in ROLES}),
    }
    done = subprocess.run(
        [sys.executable, "-c", code],
        env=env,
        cwd=BACKEND,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=180,
    )
    assert done.returncode == 0, done.stderr[-2000:]
    line = next(line for line in done.stdout.splitlines() if line.startswith("RESULT"))
    assert json.loads(line[len("RESULT") :]) == [[], ["local"], ["pydantic_ai", "openai"]]


@pytest.mark.skipif(not AVAILABLE, reason=require_or_skip_reason())
def test_the_real_engine_warms_up_without_asking_a_model_and_closes_while_it_does(tmp_path):
    with FakeModelServer() as model:
        engine = Engine(tmp_path, model, EXPORT)
        with running_engine(engine):
            wait_for(lambda: "Model libraries ready" in engine.log_tail() or None, 90, "the warm-up")
            assert model.requests == []

        # Opened again and closed while the libraries load.
        engine.start()
        process = engine.process
        time.sleep(warm_up.WARM_UP_DELAY_SECONDS + 0.3)
        engine.close()
        assert process is not None and process.poll() == 0, engine.log_tail()
