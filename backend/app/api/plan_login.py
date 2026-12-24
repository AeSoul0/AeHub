"""
@file backend/app/api/plan_login.py
@description Provider-owned browser sign-in, terminal fallback and status handling for owner-managed CLI plans.

Only the owner can start a local login. Remote clients receive the command
to run on the provider's host. Credentials stay with the official program.
"""

from __future__ import annotations

import asyncio
import logging
import os
import shutil
import subprocess
import sys
from typing import Any, Dict, List, Optional, Protocol

from fastapi import HTTPException, Request

from app.api.callback_url import LOOPBACK_HOSTS as LOOPBACK_HOSTS
from app.api.guards import require_admin
from app.api.shapes import Shape
from app.core.security import Principal
from app.llm_config import plan_switch, provider_limits, vibe, vibe_auth
from app.llm_config.cli import stop_process

# Linux terminals, in order, with the flag that runs a program in them.
LINUX_TERMINALS = (
    ("x-terminal-emulator", "-e"),
    ("gnome-terminal", "--"),
    ("konsole", "-e"),
    ("xfce4-terminal", "-x"),
    ("kitty", ""),
    ("alacritty", "-e"),
    ("xterm", "-e"),
)


def terminal_command(arguments: List[str]) -> Optional[List[str]]:
    """
    The command that opens a terminal running `arguments` on this system, or
    None when no terminal is known. The arguments stay a list: nothing is
    passed through a shell.
    """
    if sys.platform == "darwin":
        line = " ".join(f"'{argument}'" for argument in arguments)
        return [
            "osascript",
            "-e",
            f'tell application "Terminal" to do script "{line}"',
            "-e",
            'tell application "Terminal" to activate',
        ]
    if os.name == "nt":
        return ["cmd.exe", "/c", "start", "Vibe", "cmd.exe", "/k", *arguments]
    for name, flag in LINUX_TERMINALS:
        found = shutil.which(name)
        if found:
            return [found, *([flag] if flag else []), *arguments]
    return None


# Concrete subclasses keep the provider-specific names in the OpenAPI contract.
class PlanLogin(Shape):
    opened: bool
    command: str


class PlanLimit(Shape):
    kind: str
    code: str
    at: float


class PlanStatus[Check: Shape, Window, Limit: PlanLimit](Shape):
    check: Check
    # Disconnected in ÆHub only: the program may still be signed in.
    disconnected: bool
    windows: List[Window]
    windows_at: Optional[float]
    limit: Optional[Limit]
    usage_page: str
    install_page: str
    login_command: str


class PlanDisconnected(Shape):
    disconnected: bool


class CliPlan(Protocol):
    PROVIDER: str

    def cli_path(self) -> Optional[str]: ...
    def login_command(self) -> str: ...
    def environment(self) -> Dict[str, str]: ...
    def forget_status(self) -> None: ...
    def status(self) -> Dict[str, Any]: ...
    async def check(self, refresh: bool = False) -> Dict[str, Any]: ...


async def plan_status(plan: CliPlan, refresh: bool) -> Dict[str, Any]:
    check = await plan.check(refresh=refresh)
    return {
        **plan.status(),
        "check": check,
        "disconnected": plan_switch.disconnected(plan.PROVIDER),
        "login_command": plan.login_command(),
    }


def _plan_in_use(check: Dict[str, Any]) -> bool:
    return bool(check.get("plan", check.get("signed_in")))


async def disconnect(principal: Principal, plan: CliPlan, *, forbidden: str, logger: logging.Logger) -> Dict[str, Any]:
    """
    Stop using the plan in ÆHub, as Disconnect does for the ChatGPT plan.
    The program keeps its own sign-in: the owner may use it elsewhere.
    """
    from app.api.connection_audit import audit_connection

    require_admin(principal, forbidden)
    changed = await asyncio.to_thread(plan_switch.set_disconnected, plan.PROVIDER, True, principal.id)
    provider_limits.invalidate()
    if changed:
        logger.info("%s disconnected in ÆHub", plan.PROVIDER)
        await asyncio.to_thread(
            audit_connection, principal.id, principal.workspace_id, f"{plan.PROVIDER}.disconnect", {}
        )
    return {"disconnected": True}


_pending: dict[str, asyncio.Task[bool]] = {}


async def _browser(plan: CliPlan, path: str, args: list[str], logger: logging.Logger) -> bool:
    """Let the provider own the browser, callback, and storage. Never capture sign-in output."""
    try:
        if plan is vibe:
            companion = vibe_auth.companion(path)
            return companion is not None and await vibe_auth.account(companion, login=True) is True
        process = await asyncio.create_subprocess_exec(
            path,
            *args,
            env=plan.environment(),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        try:
            return await asyncio.wait_for(process.wait(), 300) == 0
        finally:
            if process.returncode is None:
                await stop_process(process)
    except (OSError, TimeoutError) as exc:
        logger.warning("Provider sign-in stopped (%s)", type(exc).__name__)
        return False
    finally:
        plan.forget_status()
        provider_limits.invalidate()
        _pending.pop(path, None)


async def sign_in(
    request: Request,
    principal: Principal,
    plan: CliPlan,
    *,
    arguments: str,
    label: str,
    forbidden: str,
    missing: str,
    logger: logging.Logger,
) -> Dict[str, Any]:
    require_admin(principal, forbidden)
    path = plan.cli_path()
    if path is None:
        raise HTTPException(status_code=404, detail=missing)
    command = plan.login_command()
    if plan_switch.disconnected(plan.PROVIDER):
        # Continue after Disconnect: use the plan again. If the program is
        # still signed in, there is nothing to open.
        await asyncio.to_thread(plan_switch.set_disconnected, plan.PROVIDER, False, principal.id)
        provider_limits.invalidate()
        if _plan_in_use(await plan.check(refresh=True)):
            return {"opened": False, "command": ""}
    fallback = {"opened": False, "command": command}
    if (request.url.hostname or "").lower() not in LOOPBACK_HOSTS:
        return fallback
    args = arguments.split(" ") if arguments else []
    if plan is not vibe or vibe_auth.companion(path):
        task = _pending.get(path)
        if task is None:
            plan.forget_status()
            task = _pending[path] = asyncio.create_task(_browser(plan, path, args, logger))
        # Catch immediate launch failures without waiting for a browser callback.
        done, _ = await asyncio.wait({task}, timeout=0.25)
        if not done or task.result():
            return {"opened": True, "command": command}
        return fallback
    # Vibe versions without ACP offer browser sign-in inside their setup wizard.
    terminal = terminal_command([path, *args])
    if terminal is None:
        return fallback
    try:
        subprocess.Popen(  # noqa: S603 - fixed provider arguments, no shell
            terminal,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            env=plan.environment(),
            start_new_session=os.name != "nt",
        )
    except OSError as exc:
        logger.warning("No terminal opened for %s's sign-in: %s", label, type(exc).__name__)
        return fallback
    plan.forget_status()
    return {"opened": True, "command": command}
