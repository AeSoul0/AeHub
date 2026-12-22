"""
@file backend/app/llm_config/cli.py
@description CLI discovery, status probes and per-provider cache for local model plans.
"""

from __future__ import annotations

import asyncio
import os
import shutil
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, Dict, List, Optional

STATUS_SECONDS = 15.0
STATUS_CACHE_SECONDS = 30.0


def find_program(setting: str, program: str, install_dirs: Callable[[], List[str]]) -> Optional[str]:
    """An explicit environment override is authoritative, even if it is missing."""
    configured = (os.environ.get(setting) or "").strip()
    if configured:
        return configured if os.path.isfile(configured) else None
    found = shutil.which(program)
    if found:
        return found
    names = (f"{program}.exe", f"{program}.cmd") if os.name == "nt" else (program,)
    for folder in install_dirs():
        for name in names:
            candidate = os.path.join(folder, name)
            if os.path.isfile(candidate) and (os.name == "nt" or os.access(candidate, os.X_OK)):
                return candidate
    return None


async def stop_process(process: asyncio.subprocess.Process) -> None:
    """Stop a CLI and drain abandoned pipes so a full buffer cannot block wait()."""
    if process.returncode is None:
        try:
            process.kill()
        except ProcessLookupError:
            pass
    await process.communicate()


async def probe(
    path: str, *args: str, env: Dict[str, str], timeout: float, capture_errors: bool = False
) -> tuple[int, str, str]:
    process = await asyncio.create_subprocess_exec(
        path,
        *args,
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE if capture_errors else asyncio.subprocess.DEVNULL,
        env=env,
    )
    try:
        out, err = await asyncio.wait_for(process.communicate(), timeout)
    except BaseException:
        await stop_process(process)
        raise
    text = out.decode("utf-8", "replace")
    return process.returncode or 0, text, (err or b"").decode("utf-8", "replace")


async def check_version(
    path: str, env: Dict[str, str], timeout: float, *, capture_errors: bool = False
) -> tuple[bool, Optional[str]]:
    code, version, _ = await probe(path, "--version", env=env, timeout=timeout, capture_errors=capture_errors)
    return code == 0, version.strip().split(" ")[0][:40] or None


@dataclass
class RefreshOrder:
    """Order concurrent reads under the cache's lock, without locking during I/O."""

    issued: int = 0
    published: int = 0

    def begin(self) -> int:
        self.issued += 1
        return self.issued

    def accept(self, ticket: int) -> bool:
        if ticket <= self.published:
            return False
        self.published = ticket
        return True

    def invalidate(self) -> None:
        self.published = self.issued


@dataclass
class PlanState:
    """One lock per plan. A provider can update quota data under the same lock."""

    # Claude reports quotas during turns. A sign-in probe must not erase those events.
    usage_from_events: bool = False
    clear_missing: bool = True
    checked: float = 0.0
    status: Optional[Dict[str, Any]] = None
    limit: Optional[Dict[str, Any]] = None
    usage: Dict[str, Any] = field(default_factory=dict)
    usage_at: Optional[float] = None
    lock: threading.Lock = field(default_factory=threading.Lock, repr=False)
    _order: RefreshOrder = field(default_factory=RefreshOrder, init=False, repr=False)

    async def check(
        self,
        refresh: bool,
        find_path: Callable[[], Optional[str]],
        environment: Callable[[], Dict[str, str]],
        read_sign_in: Callable[[str, Dict[str, Any]], Awaitable[Optional[Dict[str, Any]]]],
        *,
        capture_errors: bool = False,
        **defaults: Any,
    ) -> Dict[str, Any]:
        """Run probes outside the lock, then publish the status and optional quota together."""
        with self.lock:
            if not refresh and self.status is not None and time.monotonic() - self.checked < STATUS_CACHE_SECONDS:
                return dict(self.status)
            ticket = self._order.begin()

        path = find_path()
        status: Dict[str, Any] = {"installed": False, "version": None, "signed_in": False, **defaults, "error": None}
        usage = None
        if path is not None:
            try:
                status["installed"], status["version"] = await check_version(
                    path, environment(), STATUS_SECONDS, capture_errors=capture_errors
                )
                if status["installed"]:
                    usage = await read_sign_in(path, status)
            except (OSError, ValueError, asyncio.TimeoutError) as exc:
                status["error"] = type(exc).__name__

        with self.lock:
            if not self._order.accept(ticket):
                if self.status is not None:
                    return dict(self.status)
                # Account invalidated during the check. Keep only the CLI details.
                return {**status, "signed_in": False, **defaults}
            self.status, self.checked = status, time.monotonic()
            if not self.usage_from_events:
                self.usage = usage or {}
                self.usage_at = time.time() if usage else None
            if self.limit and self.limit["kind"] == "signed_out" and status.get("plan", status["signed_in"]):
                self.limit = None
        return dict(status)

    def cached_status(self, max_age: Optional[float] = None) -> Optional[Dict[str, Any]]:
        with self.lock:
            if self.status is None or (max_age is not None and time.monotonic() - self.checked >= max_age):
                return None
            return dict(self.status)

    def forget_status(self) -> None:
        with self.lock:
            self._order.invalidate()
            self.status = None

    def note_failure(self, kind: str, code: str) -> None:
        with self.lock:
            self.limit = {"kind": kind, "code": code[:80], "at": time.time()}
            if kind == "signed_out" or (self.clear_missing and kind == "not_installed"):
                self._order.invalidate()
                self.status = None

    def note_success(self) -> None:
        with self.lock:
            self.limit = None

    def snapshot(
        self,
        usage_page: str,
        install_page: str,
        windows_of: Optional[Callable[[Dict[str, Any]], List[Dict[str, Any]]]] = None,
    ) -> Dict[str, Any]:
        """Copy the check, quota and refusal from the same point in time."""
        with self.lock:
            check = self.status.copy() if self.status is not None else None
            limit = self.limit.copy() if self.limit else None
            usage, usage_at = self.usage.copy(), self.usage_at
        visible = self.usage_from_events or (check and check.get("signed_in"))
        windows = windows_of(usage) if windows_of and visible else []
        return {
            "check": check,
            "windows": windows,
            "windows_at": usage_at if windows else None,
            "limit": limit,
            "usage_page": usage_page,
            "install_page": install_page,
        }

    def reset_for_tests(self) -> None:
        with self.lock:
            self._order.invalidate()
            self.status, self.checked, self.limit = None, 0.0, None
            self.usage, self.usage_at = {}, None


def command(path: str, arguments: str) -> str:
    """Display the manual sign-in command, quoting paths with spaces."""
    quoted = f'"{path}"' if " " in path else path
    return f"{quoted} {arguments}"


def config_issue(
    roles: List[str],
    provider: str,
    label: str,
    path: Optional[str],
    cached_status: Callable[[], Optional[Dict[str, Any]]],
    *,
    missing: str,
    signed_out: str,
    account_field: str = "signed_in",
) -> Optional[tuple[str, str, Dict[str, str]]]:
    """Never start a program while validating settings. An unknown sign-in is inconclusive."""
    if path is None:
        kind, reason = "missing", missing
    else:
        status = cached_status()
        if not status or not status["installed"] or status[account_field] is not False:
            return None
        kind, reason = "signed_out", signed_out
    used_by = ", ".join(roles)
    return f"{provider}_{kind}", f"{label} is used by {used_by}, but {reason}", {"roles": used_by}
