"""
@file backend/app/acp/jsonrpc.py
@description JSON-RPC 2.0 for the ACP bridge (ADR-098): one message per
line, UTF-8, on the process's stdin and stdout.

The pipes are read in a thread and written as bytes, so neither Windows'
console code page nor a missing event loop pipe support on the Proactor loop
can change what goes over the wire. stdout carries only protocol messages:
everything else the bridge prints goes to stderr.

Every request from the editor runs in its own task, so a long prompt never
stops a `session/cancel` or the answer to a permission request from arriving.
"""

from __future__ import annotations

import asyncio
import json
import logging
import threading
from collections.abc import Awaitable, Callable
from typing import IO, Any

logger = logging.getLogger(__name__)

# A message longer than this is refused without being kept in memory: an
# editor embeds file contents in prompts, 16 MiB is well above any of them.
MAX_LINE_BYTES = 16 * 1024 * 1024

PARSE_ERROR = -32700
INVALID_REQUEST = -32600
METHOD_NOT_FOUND = -32601
INVALID_PARAMS = -32602
INTERNAL_ERROR = -32603
# ACP: the request needs the authentication advertised in `initialize`.
AUTH_REQUIRED = -32000

RequestHandler = Callable[[str, Any], Awaitable[Any]]
NotificationHandler = Callable[[str, Any], Awaitable[None]]


class RpcError(Exception):
    """An error answered to the peer as it is: code, message, data."""

    def __init__(self, code: int, message: str, data: Any = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.data = data

    def payload(self) -> dict[str, Any]:
        error: dict[str, Any] = {"code": self.code, "message": self.message}
        if self.data is not None:
            error["data"] = self.data
        return error


class ConnectionClosed(Exception):
    """The editor closed the pipe while a request to it was still open."""


class Connection:
    """Both directions of one JSON-RPC peer over a pair of byte streams."""

    def __init__(
        self,
        reader: IO[bytes],
        writer: IO[bytes],
        on_request: RequestHandler,
        on_notification: NotificationHandler,
        max_line_bytes: int = MAX_LINE_BYTES,
    ) -> None:
        self._reader = reader
        self._writer = writer
        self._on_request = on_request
        self._on_notification = on_notification
        self._max_line = max_line_bytes
        self._write_lock = threading.Lock()
        self._next_id = 0
        self._pending: dict[int, asyncio.Future[Any]] = {}
        self._tasks: set[asyncio.Task[None]] = set()
        self.closed = False

    # ------------------------------------------------------------------ out

    def _write(self, message: dict[str, Any]) -> None:
        data = json.dumps(message, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        with self._write_lock:
            if self.closed:
                return
            try:
                self._writer.write(data + b"\n")
                self._writer.flush()
            except (BrokenPipeError, OSError, ValueError):
                # The editor went away: what is left to say has no reader.
                self.closed = True

    async def notify(self, method: str, params: Any) -> None:
        self._write({"jsonrpc": "2.0", "method": method, "params": params})

    async def request(self, method: str, params: Any) -> Any:
        """Ask the editor and wait for its answer; RpcError if it answers an error."""
        if self.closed:
            raise ConnectionClosed(method)
        self._next_id += 1
        request_id = self._next_id
        future: asyncio.Future[Any] = asyncio.get_running_loop().create_future()
        self._pending[request_id] = future
        self._write({"jsonrpc": "2.0", "id": request_id, "method": method, "params": params})
        try:
            return await future
        finally:
            self._pending.pop(request_id, None)

    # ------------------------------------------------------------------- in

    def _readline(self) -> bytes | None:
        """One whole line, b"" for one too long (dropped), None at the end."""
        line = self._reader.readline(self._max_line + 1)
        if not line:
            return None
        if len(line) > self._max_line and not line.endswith(b"\n"):
            # Drop the rest of the oversized message without holding it.
            while True:
                rest = self._reader.readline(self._max_line)
                if not rest or rest.endswith(b"\n"):
                    break
            return b""
        return line

    async def serve(self) -> None:
        """Read until the editor closes stdin, then fail what still waits for it."""
        loop = asyncio.get_running_loop()
        try:
            while True:
                line = await loop.run_in_executor(None, self._readline)
                if line is None:
                    break
                if line == b"":
                    self._write(_error(None, RpcError(PARSE_ERROR, "Message too large.")))
                    continue
                text = line.strip()
                if text:
                    self._receive(text)
        finally:
            self.closed = True
            for future in self._pending.values():
                if not future.done():
                    future.set_exception(ConnectionClosed("The editor closed the connection."))
            for task in list(self._tasks):
                task.cancel()

    def _spawn(self, work: Awaitable[None]) -> None:
        task: asyncio.Task[None] = asyncio.ensure_future(work)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    def _receive(self, text: bytes) -> None:
        try:
            message = json.loads(text.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            self._write(_error(None, RpcError(PARSE_ERROR, "Parse error.")))
            return
        if not isinstance(message, dict) or message.get("jsonrpc") != "2.0":
            self._write(_error(None, RpcError(INVALID_REQUEST, "Invalid request.")))
            return

        method = message.get("method")
        has_id = "id" in message
        if isinstance(method, str):
            params = message.get("params")
            if has_id:
                self._spawn(self._answer(message["id"], method, params))
            else:
                self._spawn(self._notified(method, params))
            return
        if has_id and ("result" in message or "error" in message):
            self._resolve(message)
            return
        self._write(_error(message.get("id") if has_id else None, RpcError(INVALID_REQUEST, "Invalid request.")))

    def _resolve(self, message: dict[str, Any]) -> None:
        future = self._pending.get(message["id"]) if isinstance(message["id"], int) else None
        if future is None or future.done():
            return
        error = message.get("error")
        if isinstance(error, dict):
            future.set_exception(
                RpcError(int(error.get("code") or INTERNAL_ERROR), str(error.get("message") or ""), error.get("data"))
            )
        elif error is not None:
            future.set_exception(RpcError(INTERNAL_ERROR, "Malformed error."))
        else:
            future.set_result(message.get("result"))

    async def _answer(self, request_id: Any, method: str, params: Any) -> None:
        try:
            result = await self._on_request(method, params)
        except RpcError as error:
            self._write(_error(request_id, error))
            return
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 - logged here, answered as a generic internal error
            logger.exception("ACP request %s failed", method)
            self._write(_error(request_id, RpcError(INTERNAL_ERROR, "Internal error.")))
            return
        self._write({"jsonrpc": "2.0", "id": request_id, "result": result})

    async def _notified(self, method: str, params: Any) -> None:
        try:
            await self._on_notification(method, params)
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 - a notification has no answer: the failure is logged
            logger.exception("ACP notification %s failed", method)


def _error(request_id: Any, error: RpcError) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": request_id, "error": error.payload()}


__all__ = [
    "AUTH_REQUIRED",
    "INTERNAL_ERROR",
    "INVALID_PARAMS",
    "INVALID_REQUEST",
    "MAX_LINE_BYTES",
    "METHOD_NOT_FOUND",
    "PARSE_ERROR",
    "Connection",
    "ConnectionClosed",
    "RpcError",
]
