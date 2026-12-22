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
    except asyncio.TimeoutError:
        process.kill()
        await process.wait()
        raise
    text = out.decode("utf-8", "replace")
    return process.returncode or 0, text, (err or b"").decode("utf-8", "replace")


async def check_version(
    path: str, env: Dict[str, str], timeout: float, *, capture_errors: bool = False
) -> tuple[bool, Optional[str]]:
    code, version, _ = await probe(path, "--version", env=env, timeout=timeout, capture_errors=capture_errors)
    return code == 0, version.strip().split(" ")[0][:40] or None


@dataclass
class PlanState:
    """One lock per plan. A provider can update quota data under the same lock."""

    checked: float = 0.0
    status: Optional[Dict[str, Any]] = None
    limit: Optional[Dict[str, Any]] = None
    usage: Dict[str, Any] = field(default_factory=dict)
    usage_at: Optional[float] = None
    lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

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
        if not refresh:
            cached = self.cached_status(STATUS_CACHE_SECONDS)
            if cached is not None:
                return cached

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
            self.status, self.checked, self.usage = status, time.monotonic(), usage or {}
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
            self.status = None

    def note_failure(self, kind: str, code: str, *, clear_missing: bool = True) -> None:
        with self.lock:
            self.limit = {"kind": kind, "code": code[:80], "at": time.time()}
            if kind == "signed_out" or (clear_missing and kind == "not_installed"):
                self.status = None

    def note_success(self) -> None:
        with self.lock:
            self.limit = None
