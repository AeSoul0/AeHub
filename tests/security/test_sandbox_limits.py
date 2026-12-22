"""
@file tests/security/test_sandbox_limits.py
@description Z5 (ADR-061): the sandbox caps output while it runs, never runs
as root, and removes its container after a timeout or an overflow.

`_run_process` is driven with a local Python process (no Docker needed), so
these tests run everywhere; the container flags are checked on the command.
"""

from __future__ import annotations

import asyncio
import sys
import time

import pytest

from app.workers import sandbox as sandbox_module
from app.workers.sandbox import EphemeralSandboxManager

FLOOD = "import sys\nwhile True: sys.stdout.write('x' * 65536)"


@pytest.fixture
def removed(monkeypatch):
    names = []

    async def remove(name):
        names.append(name)

    monkeypatch.setattr(EphemeralSandboxManager, "_remove_container", staticmethod(remove))
    return names


@pytest.mark.anyio
async def test_a_flood_of_output_is_stopped_at_the_limit(removed):
    manager = EphemeralSandboxManager(max_output_bytes=256 * 1024)
    started = time.monotonic()
    outcome = await manager._run_process([sys.executable, "-c", FLOOD], timeout=20, container="c1")

    assert outcome.overflowed
    assert len(outcome.stdout) == 256 * 1024
    assert time.monotonic() - started < 10, "stopped at the limit, not at the timeout"
    assert removed == ["c1"]

    result = manager._result(outcome)
    assert result.exit_code == 137
    assert "Output stopped" in result.stderr


@pytest.mark.anyio
async def test_stderr_is_capped_too(removed):
    manager = EphemeralSandboxManager(max_output_bytes=64 * 1024)
    code = "import sys\nwhile True: sys.stderr.write('e' * 65536)"
    outcome = await manager._run_process([sys.executable, "-c", code], timeout=20, container="c2")
    assert outcome.overflowed and len(outcome.stderr) == 64 * 1024


@pytest.mark.anyio
async def test_a_timeout_kills_the_process_and_removes_the_container(removed):
    manager = EphemeralSandboxManager()
    outcome = await manager._run_process(
        [sys.executable, "-c", "import time; time.sleep(30)"], timeout=1, container="c3"
    )
    assert outcome.timed_out
    assert removed == ["c3"]
    assert manager._result(outcome).exit_code == 124


@pytest.mark.anyio
async def test_a_normal_run_keeps_its_output_and_exit_code(removed):
    manager = EphemeralSandboxManager()
    code = "import sys; print('ciao'); sys.stderr.write('warn'); sys.exit(3)"
    outcome = await manager._run_process([sys.executable, "-c", code], timeout=20, container="c4")
    result = manager._result(outcome)
    assert (result.stdout.strip(), result.stderr, result.exit_code) == ("ciao", "warn", 3)
    assert removed == [], "docker run --rm removes a container that ended on its own"


def test_the_container_runs_as_nobody_without_network_or_capabilities():
    cmd = EphemeralSandboxManager()._docker_command("aehub-sandbox-x", ["sh", "-c", "id"])
    joined = " ".join(cmd)
    assert f"--user {sandbox_module.SANDBOX_USER}" in joined and sandbox_module.SANDBOX_USER.startswith("65534")
    assert "--name aehub-sandbox-x" in joined
    assert f"--label {sandbox_module.SANDBOX_LABEL}" in joined
    assert "--network none" in joined
    for flag in ("--read-only", "--cap-drop=ALL", "no-new-privileges", "--rm"):
        assert flag in cmd
    assert cmd[-3:] == ["sh", "-c", "id"]
    # Docker's seccomp filter stays on (ADR-065).
    assert "unconfined" not in joined and "--privileged" not in joined


def test_containers_left_by_a_crash_are_removed_and_only_those(monkeypatch):
    """ADR-088: the service removes, at its start, only the containers with the sandbox label."""
    calls = []

    def fake_run(args, **kwargs):
        calls.append(list(args))
        if args[:2] == ["docker", "ps"]:
            # Docker's own answer, plus a line that is not an id: never passed on.
            return type("Done", (), {"returncode": 0, "stdout": "0123456789ab\nfedcba987654\n--privileged\n"})()
        return type("Done", (), {"returncode": 0, "stdout": ""})()

    monkeypatch.setattr(sandbox_module.subprocess, "run", fake_run)

    assert EphemeralSandboxManager.remove_leftovers() == 2
    assert calls[0] == ["docker", "ps", "-aq", "--filter", f"label={sandbox_module.SANDBOX_LABEL}"]
    assert calls[1] == ["docker", "rm", "-f", "0123456789ab", "fedcba987654"]

    # Nothing left, or no Docker at all: nothing is removed and nothing fails.
    calls.clear()
    monkeypatch.setattr(
        sandbox_module.subprocess, "run", lambda args, **kw: type("Done", (), {"returncode": 0, "stdout": ""})()
    )
    assert EphemeralSandboxManager.remove_leftovers() == 0

    def no_docker(args, **kwargs):
        raise FileNotFoundError("docker")

    monkeypatch.setattr(sandbox_module.subprocess, "run", no_docker)
    assert EphemeralSandboxManager.remove_leftovers() == 0


def test_the_service_cleans_up_before_serving(monkeypatch):
    from app.workers import sandbox_service

    order = []
    monkeypatch.setattr(EphemeralSandboxManager, "remove_leftovers", staticmethod(lambda: order.append("cleanup") or 0))
    monkeypatch.setattr(sandbox_service, "pull_image", lambda image: None)

    class Server:
        def __init__(self, *args):
            order.append("bind")

        def serve_forever(self):
            order.append("serve")

    monkeypatch.setattr(sandbox_service, "ThreadingHTTPServer", Server)
    sandbox_service.main()
    assert order == ["cleanup", "bind", "serve"]


@pytest.mark.anyio
async def test_a_docker_rm_that_does_not_answer_is_killed_not_left_behind(monkeypatch):
    """CI-003: a slow `docker rm -f` left its process running; Python warned later, in another test."""
    sandbox = sandbox_module
    started = []
    real_exec = asyncio.create_subprocess_exec

    async def hanging_docker(*command, **options):
        process = await real_exec(sys.executable, "-c", "import time; time.sleep(30)", **options)
        started.append(process)
        return process

    monkeypatch.setattr(sandbox.asyncio, "create_subprocess_exec", hanging_docker)
    monkeypatch.setattr(sandbox, "REMOVE_TIMEOUT_SECONDS", 0.5)

    began = time.monotonic()
    await EphemeralSandboxManager._remove_container("c5")

    assert len(started) == 1
    assert started[0].returncode is not None, "the stuck docker rm was killed and collected"
    assert time.monotonic() - began < 10
