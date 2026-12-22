"""
@file tests/agent_engine/test_plan_browser.py
@description Browser sign-in uses local provider processes only, without collecting credentials.
"""

import asyncio
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi import HTTPException, Request

from app.api import claude_code, gemini_plan, vibe
from app.domain.models.identity import RoleEnum
from app.llm_config import vibe_auth


def request(host="localhost"):
    return Request({"type": "http", "path": "/", "headers": [(b"host", host.encode())]})


OWNER = SimpleNamespace(role=RoleEnum.ADMIN)


@pytest.mark.parametrize(
    ("login", "plan", "args"),
    [
        (claude_code.claude_code_login, claude_code.claude_code, ("auth", "login", "--claudeai")),
        (gemini_plan.gemini_plan_login, gemini_plan.gemini_plan, ("login",)),
    ],
)
async def test_browser_is_local_to_the_owner(monkeypatch, login, plan, args):
    path = "/program files/provider"
    monkeypatch.setattr(plan, "cli_path", lambda: path)
    launch = AsyncMock(return_value=SimpleNamespace(wait=AsyncMock(return_value=0), returncode=0))
    monkeypatch.setattr(asyncio, "create_subprocess_exec", launch)

    with pytest.raises(HTTPException) as error:
        await login(request(), SimpleNamespace(role=RoleEnum.USER))
    assert error.value.status_code == 403
    assert (await login(request("remote.example"), OWNER))["opened"] is False
    launch.assert_not_called()

    assert (await login(request(), OWNER)) == {"opened": True, "command": plan.login_command()}
    assert launch.await_args.args == (path, *args)
    assert launch.await_args.kwargs["stdout"] == launch.await_args.kwargs["stderr"] == subprocess.DEVNULL
    launch.side_effect = OSError("no browser")
    assert (await login(request(), OWNER))["opened"] is False


async def test_vibe_delegates_the_browser_to_its_companion(monkeypatch, tmp_path):
    program = tmp_path / "vibe"
    monkeypatch.setattr(vibe.vibe, "cli_path", lambda: str(program))
    monkeypatch.setattr(vibe_auth, "companion", lambda _: Path(sys.executable))
    # A real pipe peer. It rejects delegated login and never returns a credential.
    script = """
import json, sys
for line in sys.stdin:
    call = json.loads(line)
    method = call["method"]
    if method == "initialize":
        result = {"authMethods": [{"id": "browser-auth"}]}
    elif method == "_auth/status":
        result = {"authenticated": False}
    else:
        assert method == "authenticate" and call["params"] == {"methodId": "browser-auth"}
        result = {}
    print(json.dumps({"jsonrpc": "2.0", "id": call["id"], "result": result}), flush=True)
"""
    start = subprocess.Popen
    monkeypatch.setattr(subprocess, "Popen", lambda cmd, **kwargs: start([*cmd, "-c", script], **kwargs))
    assert await vibe_auth.account(Path(sys.executable)) is False
    assert await vibe_auth.account(Path(sys.executable), login=True) is True
    monkeypatch.setattr(vibe_auth, "account", AsyncMock(return_value=True))
    assert (await vibe.vibe_login(request(), OWNER))["opened"] is True
    vibe_auth.account.assert_awaited_once_with(Path(sys.executable), login=True)


@pytest.mark.parametrize("provider", ["claude_code", "vibe", "gemini_plan"])
def test_account_limits_never_invent_usage(provider):
    from app.llm_config.provider_limits import _cli_limit

    plan = {
        "usage_page": "https://example.org",
        "check": {"installed": True, "signed_in": True},
        "windows": [],
        "windows_at": None,
        "limit": None,
    }

    def read():
        return _cli_limit(provider, plan, provider, "unknown", "signed_out", "limited")

    assert (read().state, read().windows) == ("unavailable", [])
    plan["check"]["signed_in"] = False
    assert read().state == "signed_out"
    plan["check"]["signed_in"] = True
    plan["limit"] = {"kind": "limit", "at": 123}
    assert (read().state, read().at) == ("limited", 123)
