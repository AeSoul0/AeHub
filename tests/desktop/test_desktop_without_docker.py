"""
@file tests/desktop/test_desktop_without_docker.py
@description The desktop app on a PC without Docker (ADR-094), on the system
the tests run on (Windows, Linux, macOS):

- no Docker program: the sandbox tools are not offered to the model, a call
  that still arrives starts nothing and says what to do, and nothing runs on
  the host instead;
- Docker installed but its engine stopped: the tools stay, a call answers at
  once that Docker must be started, and the engine is asked again after
  DOCKER_PROBE_TTL_SECONDS, not on every call;
- the real probe against a fake `docker` on the PATH of this system: an
  engine that answers, one that fails, one that never answers (timeout);
- the Tools page reports the state, and the tools follow Docker being
  installed or removed while ÆHub runs, without a restart;
- with the Compose sandbox service, Docker on this computer is not asked.
"""

from __future__ import annotations

import asyncio
import os
import stat
import sys
import time
from pathlib import Path
from unittest.mock import patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api import tools as tools_api
from app.core.security import Principal, RoleEnum
from app.skills import sandbox_skill
from app.skills.registry import SkillRegistry
from app.workers import sandbox

# The real functions: tests/conftest.py pins both to "Docker answers".
REAL_DOCKER_CLI = sandbox.docker_cli
REAL_PROBE = sandbox._probe_daemon

ADMIN = Principal(id="owner", role=RoleEnum.ADMIN, workspace_id="ws")


def _no_docker(monkeypatch) -> None:
    monkeypatch.setattr(sandbox, "docker_cli", lambda: None)
    monkeypatch.setattr(sandbox, "_probe_daemon", lambda: pytest.fail("Docker was asked without a docker program"))


def _docker_stopped(monkeypatch) -> list:
    asked: list = []

    def probe() -> bool:
        asked.append(time.monotonic())
        return False

    monkeypatch.setattr(sandbox, "docker_cli", lambda: "docker")
    monkeypatch.setattr(sandbox, "_probe_daemon", probe)
    return asked


@pytest.fixture
def nothing_starts(monkeypatch):
    """Fail the test if any process is started: no docker run, no host shell."""

    async def refuse(*args, **kwargs):
        raise AssertionError(f"a process was started: {args[:3]}")

    monkeypatch.setattr(asyncio, "create_subprocess_exec", refuse)
    monkeypatch.setattr(asyncio, "create_subprocess_shell", refuse)


# NO DOCKER PROGRAM


def test_without_docker_the_model_is_not_offered_the_sandbox(monkeypatch):
    monkeypatch.delenv("AEHUB_SANDBOX_URL", raising=False)
    monkeypatch.delenv("AEHUB_IN_CONTAINER", raising=False)
    _no_docker(monkeypatch)

    skill = sandbox_skill.SandboxSkill()
    assert skill.tools == []
    assert skill.get_tool_metadata() == {}

    registry = SkillRegistry()
    registry.register_skill(skill)
    assert registry.get_skill_tool_names("sandbox") == []
    assert sandbox.sandbox_state() == sandbox.NOT_INSTALLED


@pytest.mark.parametrize("method", ["execute_python", "execute_shell"])
async def test_without_docker_a_call_starts_nothing_and_says_what_to_do(monkeypatch, nothing_starts, method):
    monkeypatch.delenv("AEHUB_SANDBOX_URL", raising=False)
    _no_docker(monkeypatch)

    result = await getattr(sandbox.sandbox_manager, method)("print(1)" if method == "execute_python" else "echo 1")

    assert result.exit_code == 127 and result.stdout == ""
    assert "Docker is not installed" in result.stderr
    assert "never runs code outside the sandbox" in result.stderr


async def test_the_tool_answer_reaches_the_model_as_a_failure(monkeypatch, nothing_starts):
    monkeypatch.delenv("AEHUB_SANDBOX_URL", raising=False)
    _no_docker(monkeypatch)

    answer = await sandbox_skill.execute_shell_script("rm -rf /")

    assert answer.startswith("Command failed (exit code 127):")
    assert "Install Docker Desktop" in answer


# DOCKER INSTALLED, ENGINE STOPPED


async def test_docker_stopped_keeps_the_tools_and_answers_at_once(monkeypatch, nothing_starts):
    monkeypatch.delenv("AEHUB_SANDBOX_URL", raising=False)
    monkeypatch.delenv("AEHUB_IN_CONTAINER", raising=False)
    asked = _docker_stopped(monkeypatch)
    sandbox.forget_docker_probe()

    # Docker Desktop may start at any moment: the tools stay offered.
    assert [tool.__name__ for tool in sandbox_skill.SandboxSkill().tools] == [
        "execute_python_code",
        "execute_shell_script",
    ]

    first = await sandbox.sandbox_manager.execute_python("print(1)")
    second = await sandbox.sandbox_manager.execute_shell("echo 1")

    for result in (first, second):
        assert result.exit_code == 127
        assert "installed but not running" in result.stderr
        assert "Start Docker Desktop" in result.stderr
    # Two calls, one question to Docker: its answer is kept.
    assert len(asked) == 1


def test_the_engine_is_asked_again_once_its_answer_is_old(monkeypatch):
    monkeypatch.delenv("AEHUB_SANDBOX_URL", raising=False)
    asked = _docker_stopped(monkeypatch)
    sandbox.forget_docker_probe()
    clock = [1000.0]
    monkeypatch.setattr(sandbox.time, "monotonic", lambda: clock[0])

    assert sandbox.sandbox_state() == sandbox.NOT_RUNNING
    clock[0] += sandbox.DOCKER_PROBE_TTL_SECONDS - 1
    assert sandbox.sandbox_state() == sandbox.NOT_RUNNING
    assert len(asked) == 1

    # Docker Desktop started meanwhile.
    monkeypatch.setattr(sandbox, "_probe_daemon", lambda: True)
    clock[0] += 2
    assert sandbox.sandbox_state() == sandbox.READY
    # `fresh` asks at once, whatever the age.
    monkeypatch.setattr(sandbox, "_probe_daemon", lambda: False)
    assert sandbox.sandbox_state(fresh=True) == sandbox.NOT_RUNNING


async def test_with_docker_ready_the_run_goes_to_docker(monkeypatch):
    monkeypatch.delenv("AEHUB_SANDBOX_URL", raising=False)
    sandbox.forget_docker_probe()
    seen = {}

    async def run_process(command, timeout, container=None):
        seen["command"] = command
        return sandbox._Outcome(stdout=b"1\n", exit_code=0)

    monkeypatch.setattr(sandbox.sandbox_manager, "_run_process", run_process)

    result = await sandbox.sandbox_manager.execute_python("print(1)")

    assert result.exit_code == 0 and result.stdout == "1\n"
    assert seen["command"][:2] == ["docker", "run"]
    assert "--network" in seen["command"] and "none" in seen["command"]


def test_the_sandbox_service_never_asks_this_computers_docker(monkeypatch):
    monkeypatch.setenv("AEHUB_SANDBOX_URL", "http://sandbox:8090")
    _no_docker(monkeypatch)

    assert sandbox.sandbox_state() == sandbox.SERVICE
    assert len(sandbox_skill.SandboxSkill().tools) == 2


# THE REAL PROBE, AGAINST A FAKE DOCKER ON THIS SYSTEM'S PATH


def _fake_docker(folder: Path, behaviour: str) -> None:
    """
    A `docker` program for this system: `docker.cmd` on Windows (found
    through PATHEXT, as docker.exe is), a shell script elsewhere.
    """
    if sys.platform == "win32":
        body = {
            "running": "@echo 27.3.1\r\n@exit /b 0\r\n",
            "stopped": "@echo error during connect: the docker engine is not running 1>&2\r\n@exit /b 1\r\n",
            "silent": "@exit /b 0\r\n",
        }[behaviour]
        (folder / "docker.cmd").write_text(body, encoding="ascii")
        return
    body = {
        "running": "#!/bin/sh\necho 27.3.1\n",
        "stopped": "#!/bin/sh\necho 'Cannot connect to the Docker daemon' >&2\nexit 1\n",
        "silent": "#!/bin/sh\nexit 0\n",
        # exec: the sleep is the process the probe waits for, so its kill ends it.
        "hangs": "#!/bin/sh\nexec sleep 30\n",
    }[behaviour]
    script = folder / "docker"
    script.write_text(body, encoding="ascii")
    script.chmod(script.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


@pytest.mark.parametrize(
    "behaviour, expected",
    [
        ("running", sandbox.READY),
        ("stopped", sandbox.NOT_RUNNING),
        # A docker that exits 0 but names no server is not an engine.
        ("silent", sandbox.NOT_RUNNING),
    ],
)
def test_the_real_probe_on_this_system(monkeypatch, tmp_path, behaviour, expected):
    monkeypatch.delenv("AEHUB_SANDBOX_URL", raising=False)
    _fake_docker(tmp_path, behaviour)
    monkeypatch.setenv("PATH", str(tmp_path))
    monkeypatch.setattr(sandbox, "docker_cli", REAL_DOCKER_CLI)
    monkeypatch.setattr(sandbox, "_probe_daemon", REAL_PROBE)
    sandbox.forget_docker_probe()

    assert sandbox.docker_cli() is not None
    assert sandbox.sandbox_state() == expected


@pytest.mark.skipif(
    sys.platform == "win32",
    reason="a .cmd that waits runs a child of cmd.exe, which a timeout does not end; docker.exe has none",
)
def test_an_engine_that_never_answers_is_not_running_after_the_timeout(monkeypatch, tmp_path):
    monkeypatch.delenv("AEHUB_SANDBOX_URL", raising=False)
    _fake_docker(tmp_path, "hangs")
    monkeypatch.setenv("PATH", str(tmp_path) + os.pathsep + os.environ.get("PATH", ""))
    monkeypatch.setattr(sandbox, "docker_cli", REAL_DOCKER_CLI)
    monkeypatch.setattr(sandbox, "_probe_daemon", REAL_PROBE)
    monkeypatch.setattr(sandbox, "DOCKER_PROBE_TIMEOUT_SECONDS", 0.5)
    sandbox.forget_docker_probe()

    started = time.monotonic()
    assert sandbox.sandbox_state() == sandbox.NOT_RUNNING
    assert time.monotonic() - started < 10


def test_an_empty_path_has_no_docker(monkeypatch, tmp_path):
    monkeypatch.delenv("AEHUB_SANDBOX_URL", raising=False)
    monkeypatch.setenv("PATH", str(tmp_path))
    monkeypatch.setattr(sandbox, "docker_cli", REAL_DOCKER_CLI)

    assert sandbox.sandbox_state() == sandbox.NOT_INSTALLED


# THE TOOLS PAGE


def _view(registry: SkillRegistry) -> dict:
    app = FastAPI()
    app.include_router(tools_api.router)
    app.dependency_overrides[tools_api.resolve_principal] = lambda: ADMIN
    with patch("app.skills.registry.skill_registry", registry):
        return TestClient(app).get("/api/tools").json()


def _sandbox_tools(view: dict) -> list:
    skill = next((skill for skill in view["skills"] if skill["name"] == "sandbox"), {"tools": []})
    return sorted(tool["name"] for tool in skill["tools"])


def test_the_tools_page_says_why_and_the_tools_follow_docker(monkeypatch):
    monkeypatch.delenv("AEHUB_SANDBOX_URL", raising=False)
    monkeypatch.delenv("AEHUB_IN_CONTAINER", raising=False)
    _no_docker(monkeypatch)
    registry = SkillRegistry()
    registry.register_skill(sandbox_skill.SandboxSkill())

    view = _view(registry)
    assert view["sandbox"]["state"] == "not_installed" and view["sandbox"]["docker"] is False
    assert _sandbox_tools(view) == []

    # Docker Desktop installed and started while ÆHub runs: no restart.
    monkeypatch.setattr(sandbox, "docker_cli", lambda: "docker")
    monkeypatch.setattr(sandbox, "_probe_daemon", lambda: True)
    view = _view(registry)
    assert view["sandbox"]["state"] == "ready" and view["sandbox"]["docker"] is True
    assert _sandbox_tools(view) == ["execute_python_code", "execute_shell_script"]
    assert registry.get_tool("execute_shell_script") is not None

    # Docker stopped: the page says so, the tools stay.
    monkeypatch.setattr(sandbox, "_probe_daemon", lambda: False)
    view = _view(registry)
    assert view["sandbox"]["state"] == "not_running"
    assert _sandbox_tools(view) == ["execute_python_code", "execute_shell_script"]

    # Docker removed: they are withdrawn again.
    _no_docker(monkeypatch)
    view = _view(registry)
    assert view["sandbox"]["state"] == "not_installed"
    assert _sandbox_tools(view) == []
    assert registry.get_tool("execute_shell_script") is None
