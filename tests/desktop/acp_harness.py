"""
@file tests/desktop/acp_harness.py
@description What the ACP tests (test_desktop_acp.py) run against: a fake
ÆHub over real loopback HTTP, and an editor that starts the real
`backend/acp.py` as a child process and speaks JSON-RPC on its pipes.

- `FakeAehub`: the routes the bridge uses (session, ask, approvals, run
  cancel, the SSE event stream), with the session cookie marked `Secure` as
  in production. A test sets what a command answers (`on_ask`) and pushes
  live events (`push`); every request is recorded.
- `Editor`: requests with their answers, the notifications in order, and a
  handler for the agent's own requests (`session/request_permission`).
"""

from __future__ import annotations

import json
import os
import queue
import subprocess
import sys
import threading
import time
from email.parser import BytesParser
from email.policy import HTTP
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable, Optional
from urllib.parse import parse_qsl

BACKEND = Path(__file__).resolve().parents[2] / "backend"
DEVICE_KEY = "aehub_device_" + "A" * 43
COOKIE = "session-cookie-value"
OWNER_KEY = "owner-login-key"
TIMEOUT = 20.0


def parse_form(content_type: str, body: bytes) -> tuple[dict[str, str], list[tuple[str, bytes]]]:
    if content_type.startswith("application/x-www-form-urlencoded"):
        return dict(parse_qsl(body.decode("utf-8"), keep_blank_values=True)), []
    message = BytesParser(policy=HTTP).parsebytes(b"Content-Type: " + content_type.encode() + b"\r\n\r\n" + body)
    fields: dict[str, str] = {}
    files: list[tuple[str, bytes]] = []
    for part in message.iter_parts():
        name = part.get_param("name", header="content-disposition")
        filename = part.get_filename()
        payload = part.get_payload(decode=True) or b""
        if filename:
            files.append((filename, payload))
        elif isinstance(name, str):
            fields[name] = payload.decode("utf-8")
    return fields, files


class FakeAehub:
    def __init__(self) -> None:
        self.boot = "boot-1"
        self.requests: list[tuple[str, str, Any]] = []
        self.approvals: list[dict[str, Any]] = []
        self.decisions: list[tuple[str, str]] = []
        self.cancelled: list[str] = []
        self.on_ask: Callable[[dict[str, str], list[tuple[str, bytes]]], dict[str, Any]] = lambda form, files: {
            "transcription": "ok",
            "audio_base64": "",
        }
        self.on_decide: Callable[[str, str], None] = lambda approval_id, decision: None
        self._streams: list[queue.Queue[Optional[str]]] = []
        self._lock = threading.Lock()
        self.connected = threading.Event()
        harness = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *args: Any) -> None:
                pass

            def _json(self, status: int, body: Any, headers: Optional[dict[str, str]] = None) -> None:
                data = json.dumps(body).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                for key, value in (headers or {}).items():
                    self.send_header(key, value)
                self.end_headers()
                self.wfile.write(data)

            def _body(self) -> bytes:
                return self.rfile.read(int(self.headers.get("Content-Length") or 0))

            def _signed(self) -> bool:
                if f"aehub_session_token={COOKIE}" in (self.headers.get("Cookie") or ""):
                    return True
                self._json(401, {"detail": "Unauthorized"})
                return False

            def do_POST(self) -> None:  # noqa: N802 - http.server's name
                body = self._body()
                path = self.path
                if path == "/api/v1/session":
                    key = json.loads(body).get("key")
                    harness.requests.append(("POST", path, {"key_ok": key == DEVICE_KEY}))
                    if key != DEVICE_KEY:
                        self._json(401, {"detail": "Unauthorized"})
                        return
                    self._json(
                        200,
                        {"status": "ok"},
                        {"Set-Cookie": f"aehub_session_token={COOKIE}; HttpOnly; Secure; SameSite=lax; Path=/"},
                    )
                    return
                if path == "/api/auth/login":
                    ok = json.loads(body).get("key") == OWNER_KEY
                    harness.requests.append(("POST", path, {"key_ok": ok}))
                    if not ok:
                        self._json(401, {"detail": "Unauthorized"})
                        return
                    self._json(200, {"status": "ok"}, {"Set-Cookie": f"aehub_session_token={COOKIE}; HttpOnly; Path=/"})
                    return
                if not self._signed():
                    return
                if path == "/api/system/access-devices":
                    harness.requests.append(("POST", path, json.loads(body)))
                    if json.loads(body).get("confirm") is not True:
                        self._json(428, {"detail": "Confirm."})
                        return
                    self._json(201, {"device": {"id": "d1", "name": "Editor (ACP)"}, "key": DEVICE_KEY})
                elif path == "/api/orchestrator/ask":
                    form, files = parse_form(self.headers["Content-Type"], body)
                    harness.requests.append(("POST", path, {"form": form, "files": files}))
                    self._json(200, harness.on_ask(form, files))
                elif path.startswith("/api/approvals/"):
                    approval_id = path.rsplit("/", 1)[1]
                    decision = json.loads(body)["decision"]
                    harness.decisions.append((approval_id, decision))
                    found = [item for item in harness.approvals if item["id"] == approval_id]
                    if not found:
                        self._json(404, {"detail": "Approval request not found."})
                        return
                    harness.approvals.remove(found[0])
                    self._json(200, {**found[0], "decision": decision})
                    harness.on_decide(approval_id, decision)
                elif path.startswith("/api/runs/") and path.endswith("/cancel"):
                    run_id = path.split("/")[3]
                    harness.cancelled.append(run_id)
                    self._json(200, {"run_id": run_id, "status": "cancelling"})
                else:
                    self._json(404, {"detail": "Not Found"})

            def do_GET(self) -> None:  # noqa: N802 - http.server's name
                if not self._signed():
                    return
                if self.path == "/api/approvals":
                    self._json(200, harness.approvals)
                elif self.path.startswith("/api/events"):
                    harness.requests.append(("GET", self.path, None))
                    self._stream()
                else:
                    self._json(404, {"detail": "Not Found"})

            def _stream(self) -> None:
                events: queue.Queue[Optional[str]] = queue.Queue()
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.send_header("Connection", "close")
                self.end_headers()
                self.close_connection = True
                opening = json.dumps({"type": "stream.open", "data": {"boot": harness.boot}})
                self.wfile.write(f"data: {opening}\n\n".encode())
                self.wfile.flush()
                with harness._lock:
                    harness._streams.append(events)
                harness.connected.set()
                try:
                    while True:
                        try:
                            message = events.get(timeout=0.5)
                        except queue.Empty:
                            self.wfile.write(b": keepalive\n\n")
                            self.wfile.flush()
                            continue
                        if message is None:
                            return
                        self.wfile.write(f"data: {message}\n\n".encode())
                        self.wfile.flush()
                except OSError:
                    return
                finally:
                    with harness._lock:
                        if events in harness._streams:
                            harness._streams.remove(events)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def push(self, event_type: str, data: dict[str, Any]) -> None:
        message = json.dumps({"type": event_type, "data": data}, ensure_ascii=False)
        with self._lock:
            for stream in self._streams:
                stream.put(message)

    def restart(self, boot: str) -> None:
        """The backend started again: open streams end, the next ones carry a new boot id."""
        self.boot = boot
        self.connected.clear()
        with self._lock:
            for stream in self._streams:
                stream.put(None)

    def asks(self) -> list[dict[str, Any]]:
        return [payload for method, path, payload in self.requests if path == "/api/orchestrator/ask"]

    def close(self) -> None:
        self.restart("closed")
        self.server.shutdown()
        self.server.server_close()


class Editor:
    """An ACP client driving `python backend/acp.py` over its pipes."""

    def __init__(self, env: dict[str, str], args: Optional[list[str]] = None) -> None:
        full_env = {key: value for key, value in os.environ.items() if not key.startswith("AEHUB_")}
        full_env.update(env)
        full_env["PYTHONIOENCODING"] = "cp1252" if sys.platform == "win32" else "ascii"
        self.process = subprocess.Popen(
            [sys.executable, str(BACKEND / "acp.py"), *(args or [])],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=full_env,
            cwd=str(BACKEND.parent),
        )
        self._next = 0
        self.messages: queue.Queue[dict[str, Any]] = queue.Queue()
        self.notifications: list[dict[str, Any]] = []
        self.raw: list[bytes] = []
        self.on_request: Callable[[dict[str, Any]], dict[str, Any]] = lambda message: {
            "error": {"code": -32601, "message": "no"}
        }
        self._reader = threading.Thread(target=self._read, daemon=True)
        self._reader.start()
        self.stderr = ""

    def _read(self) -> None:
        assert self.process.stdout is not None
        for line in self.process.stdout:
            self.raw.append(line)
            self.messages.put(json.loads(line))

    def send_raw(self, data: bytes) -> None:
        assert self.process.stdin is not None
        self.process.stdin.write(data)
        self.process.stdin.flush()

    def send(self, message: dict[str, Any]) -> None:
        self.send_raw(json.dumps(message, ensure_ascii=False).encode("utf-8") + b"\n")

    def notify(self, method: str, params: dict[str, Any]) -> None:
        self.send({"jsonrpc": "2.0", "method": method, "params": params})

    def start(self, method: str, params: dict[str, Any]) -> int:
        self._next += 1
        self.send({"jsonrpc": "2.0", "id": self._next, "method": method, "params": params})
        return self._next

    def wait(self, request_id: Any, timeout: float = TIMEOUT) -> dict[str, Any]:
        """The answer to one request; the agent's requests and notifications meanwhile are handled."""
        deadline = time.monotonic() + timeout
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise AssertionError(f"No answer to request {request_id}; stderr: {self.stderr_now()}")
            try:
                message = self.messages.get(timeout=remaining)
            except queue.Empty:
                continue
            if "method" in message and "id" in message:
                self.send({"jsonrpc": "2.0", "id": message["id"], **self.on_request(message)})
            elif "method" in message:
                self.notifications.append(message)
            elif message.get("id") == request_id:
                return message

    def call(self, method: str, params: dict[str, Any], timeout: float = TIMEOUT) -> dict[str, Any]:
        return self.wait(self.start(method, params), timeout)

    def text(self, session_id: str) -> str:
        return "".join(
            note["params"]["update"]["content"]["text"]
            for note in self.notifications
            if note["params"].get("sessionId") == session_id
            and note["params"]["update"]["sessionUpdate"] == "agent_message_chunk"
        )

    def updates(self, kind: str) -> list[dict[str, Any]]:
        return [
            note["params"]["update"] for note in self.notifications if note["params"]["update"]["sessionUpdate"] == kind
        ]

    def stderr_now(self) -> str:
        return self.stderr if self.process.poll() is not None else "(running)"

    def close(self) -> int:
        """Close the pipe as an editor does; the exit code (killed after 15 s)."""
        assert self.process.stdin is not None and self.process.stdout is not None and self.process.stderr is not None
        if self.process.stdin.closed:
            return self.process.wait()
        try:
            self.process.stdin.close()
        except OSError:
            pass
        try:
            code = self.process.wait(timeout=15)
        except subprocess.TimeoutExpired:
            self.process.kill()
            code = self.process.wait()
        self._reader.join(timeout=5)
        self.stderr = self.process.stderr.read().decode("utf-8", "replace")
        self.process.stdout.close()
        self.process.stderr.close()
        return code
