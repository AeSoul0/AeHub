"""
@file tests/security/test_sandbox_service.py
@description Z5 (ADR-062): the sandbox as a separate service for ÆHub in Docker.

The service runs here on a free port with a stand-in manager (no Docker), and
the backend's client talks to it as it does in Compose. The Compose file is
checked too: only the sandbox holds the Docker socket, on a network with no
way out that only the backend shares.
"""

from __future__ import annotations

import json
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest
import yaml

from app.workers import sandbox_service
from app.workers.sandbox import EphemeralSandboxManager, SandboxResult

ROOT = Path(__file__).resolve().parents[2]
TOKEN = "t" * 43


class FakeManager:
    image = "python:3.11-slim"

    def __init__(self) -> None:
        self.calls = []

    async def execute_python(self, code, timeout=30):
        self.calls.append(("python", code, timeout))
        return SandboxResult(stdout="ran " + code, stderr="", exit_code=0)

    async def execute_shell(self, command, timeout=30):
        self.calls.append(("shell", command, timeout))
        return SandboxResult(stdout="", stderr="no", exit_code=2)


@pytest.fixture
def service(monkeypatch):
    monkeypatch.setenv("AEHUB_SANDBOX_TOKEN", TOKEN)
    # The service's own token, apart from the client's environment below.
    monkeypatch.setattr(sandbox_service, "token", lambda: TOKEN)
    manager = FakeManager()
    server = ThreadingHTTPServer(("127.0.0.1", 0), sandbox_service.make_handler(manager))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_address[1]}", manager
    server.shutdown()
    server.server_close()


def _post(url, body, token=TOKEN):
    data = body if isinstance(body, bytes) else json.dumps(body).encode()
    request = urllib.request.Request(
        url + "/run", data=data, method="POST", headers={"Content-Type": "application/json"}
    )
    if token is not None:
        request.add_header("Authorization", f"Bearer {token}")
    try:
        with urllib.request.urlopen(request, timeout=10) as answer:  # nosec B310 - local test server
            return answer.status, json.loads(answer.read())
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read())


def test_a_run_needs_the_token(service, monkeypatch):
    url, manager = service
    assert _post(url, {"kind": "python", "code": "1"}, token=None)[0] == 401
    assert _post(url, {"kind": "python", "code": "1"}, token="wrong")[0] == 401
    monkeypatch.setattr(sandbox_service, "token", lambda: "")
    assert _post(url, {"kind": "python", "code": "1"}, token="")[0] == 401, "no token: everything refused"
    assert manager.calls == []


def test_a_request_chooses_only_kind_code_and_timeout(service):
    url, manager = service
    for body in (
        {"kind": "python", "code": "1", "image": "alpine"},
        {"kind": "python", "code": "1", "flags": ["--privileged"]},
        {"kind": "docker", "code": "1"},
        {"kind": "python", "code": ""},
        {"kind": "python", "code": "1", "timeout": 10_000},
        {"kind": "python", "code": "1", "timeout": True},
        [1, 2],
    ):
        assert _post(url, body)[0] == 422, body
    assert _post(url, b"x" * (sandbox_service.MAX_BODY + 1))[0] == 413
    assert manager.calls == []

    status, result = _post(url, {"kind": "python", "code": "print(1)", "timeout": 5})
    assert status == 200 and result["stdout"] == "ran print(1)"
    assert manager.calls == [("python", "print(1)", 5)]


@pytest.mark.anyio
async def test_the_backend_uses_the_service_when_it_is_configured(service, monkeypatch):
    url, manager = service
    monkeypatch.setenv("AEHUB_SANDBOX_URL", url)

    async def no_docker(*args, **kwargs):
        raise AssertionError("with the service, the backend never calls Docker")

    client = EphemeralSandboxManager()
    monkeypatch.setattr(client, "_execute", no_docker)

    result = await client.execute_python("print(2)", timeout=7)
    assert (result.stdout, result.exit_code) == ("ran print(2)", 0)
    shell = await client.execute_shell("ls", timeout=3)
    assert (shell.stderr, shell.exit_code) == ("no", 2)
    assert manager.calls == [("python", "print(2)", 7), ("shell", "ls", 3)]

    monkeypatch.setenv("AEHUB_SANDBOX_TOKEN", "wrong")
    refused = await client.execute_python("print(3)", timeout=7)
    assert refused.exit_code == 1 and "401" in refused.stderr


@pytest.mark.anyio
async def test_a_service_that_does_not_answer_is_an_error_not_a_crash(monkeypatch):
    monkeypatch.setenv("AEHUB_SANDBOX_URL", "http://127.0.0.1:9")
    result = await EphemeralSandboxManager().execute_python("1", timeout=1)
    assert result.exit_code == 1 and "did not answer" in result.stderr


def test_only_the_sandbox_holds_the_docker_socket_on_a_closed_network():
    compose = yaml.safe_load((ROOT / "docker-compose.yaml").read_text(encoding="utf-8"))
    services = compose["services"]

    for name, service in services.items():
        mounts = " ".join(str(volume) for volume in service.get("volumes", []))
        assert ("docker.sock" in mounts) == (name == "sandbox"), name

    assert services["sandbox"]["networks"] == ["aehub-sandbox"]
    assert "ports" not in services["sandbox"]
    assert compose["networks"]["aehub-sandbox"]["internal"] is True
    sharing = [name for name, service in services.items() if "aehub-sandbox" in service.get("networks", [])]
    assert sorted(sharing) == ["backend", "sandbox"]
    backend_env = " ".join(services["backend"]["environment"])
    assert "AEHUB_SANDBOX_URL=${AEHUB_SANDBOX_URL:-}" in backend_env
    assert "AEHUB_SANDBOX_TOKEN" in backend_env
    assert services["sandbox"]["profiles"] == ["sandbox"]
    assert services["sandbox"]["volumes"][0]["bind"]["create_host_path"] is False
