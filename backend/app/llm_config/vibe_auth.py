"""
@file backend/app/llm_config/vibe_auth.py
@description Ask the installed Vibe ACP companion to check its session or open its own browser login.
"""

from __future__ import annotations

import asyncio
import os
import subprocess
from pathlib import Path
from typing import Any

from app.acp import PROTOCOL_VERSION
from app.acp.jsonrpc import METHOD_NOT_FOUND, Connection, ConnectionClosed, RpcError
from app.llm_config.cli import STATUS_SECONDS


def companion(program: str) -> Path | None:
    path = Path(program).with_name("vibe-acp.exe" if os.name == "nt" else "vibe-acp")
    return path if path.is_file() and os.access(path, os.X_OK) else None


async def _reject(method: str, params: Any) -> None:
    raise RpcError(METHOD_NOT_FOUND, "No client methods available")


async def _ignore(method: str, params: Any) -> None:
    pass


async def account(path: Path, *, login: bool = False) -> bool | None:
    """Vibe opens the browser and receives the callback. Never request delegated credentials."""
    try:
        process = subprocess.Popen(  # noqa: S603 - fixed companion installed alongside Vibe
            [str(path)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL
        )
        assert process.stdin and process.stdout
        rpc = Connection(process.stdout, process.stdin, _reject, _ignore)
        reader = asyncio.create_task(rpc.serve())
        try:
            async with asyncio.timeout(300 if login else STATUS_SECONDS):
                info = await rpc.request("initialize", {"protocolVersion": PROTOCOL_VERSION, "clientCapabilities": {}})
                if not isinstance(info, dict):
                    return None
                if login:
                    methods = info.get("authMethods") or []
                    if not isinstance(methods, list) or not any(
                        isinstance(m, dict) and m.get("id") == "browser-auth" for m in methods
                    ):
                        return None
                    await rpc.request("authenticate", {"methodId": "browser-auth"})
                    return True
                status = await rpc.request("_auth/status", {})
                value = status.get("authenticated") if isinstance(status, dict) else None
                return value if isinstance(value, bool) else None
        finally:
            process.stdin.close()
            try:
                await asyncio.to_thread(process.wait, 1)
            except subprocess.TimeoutExpired:
                process.kill()
                await asyncio.to_thread(process.wait)
            await reader
            process.stdout.close()
    except (OSError, ValueError, TimeoutError, ConnectionClosed, RpcError):
        return None
