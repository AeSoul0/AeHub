"""
@file tests/desktop/test_live_accounts.py
@description The harness for the checks with real accounts (ADR-095,
scripts/live_accounts.py), against a fake app on this system's loopback:

- every account connected: all PASS, exit 0;
- nothing set up: SKIP, exit 0; set up but required (--require): FAIL;
- a ChatGPT limit, a Google problem, an MCP server that wants a sign-in or
  lists no tool, old memory vectors, no way to run code: FAIL with what to do;
- the wrong version installed;
- the key: refused, locked out (429), never on the command line, never
  printed; an e-mail address shown masked, also with accents;
- the app closed, or a page that answers 500: a line, not a traceback.
"""

from __future__ import annotations

import importlib.util
import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "live_accounts.py"
KEY = "aehub_dev_" + "k" * 43


def _module():
    spec = importlib.util.spec_from_file_location("live_accounts", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    # Registered first: its dataclass looks itself up by module name.
    sys.modules["live_accounts"] = module
    spec.loader.exec_module(module)
    return module


live = _module()


def connected() -> Dict[str, Any]:
    return {
        "/api/system": {"app": {"version": "1.0.2"}, "database": {"ok": True, "revision": "abc"}},
        "/api/models/chatgpt": {"connected": True, "email": "samuele@example.com", "storage": "keyring", "limit": None},
        "/api/google": {
            "client_configured": True,
            "connected": True,
            "account": "sàmu@gmail.com",
            "problem": None,
            "scopes": ["a", "b"],
        },
        "/api/tools": {
            "mcp": {
                "servers": [
                    {
                        "name": "notion",
                        "url": "https://mcp.notion.com/mcp",
                        "state": "connected",
                        "tools": ["search"],
                        "error": None,
                    }
                ]
            },
            "sandbox": {
                "state": "not_installed",
                "python_without_docker": {"available": True, "downloaded": True, "python": "3.14.9"},
            },
        },
        "/api/memory": {
            "status": {
                "enabled": True,
                "embedder": "st:all-MiniLM-L6-v2",
                "embedder_kind": "sentence-transformers",
                "stale_vectors": 0,
                "total": 12,
            }
        },
    }


@pytest.fixture
def app():
    """A fake ÆHub: pages from `state["pages"]`, the login checks the key."""
    state: Dict[str, Any] = {"pages": connected(), "login": 200, "keys": [], "status": {}}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            return None

        def _send(self, code: int, body: Any, cookie: bool = False) -> None:
            data = json.dumps(body).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            if cookie:
                self.send_header("Set-Cookie", "aehub_session_token=s; HttpOnly; Path=/")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            state["keys"].append(body.get("key"))
            if state["login"] != 200 or body.get("key") != KEY:
                self._send(state["login"] if state["login"] != 200 else 401, {"detail": "no"})
            else:
                self._send(200, {"status": "ok"}, cookie=True)

        def do_GET(self):
            if "aehub_session_token=s" not in (self.headers.get("Cookie") or ""):
                return self._send(401, {"detail": "no session"})
            code = state["status"].get(self.path, 200)
            self._send(code, state["pages"].get(self.path, {}) if code == 200 else {"detail": "boom"})

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    state["origin"] = f"http://127.0.0.1:{server.server_address[1]}"
    yield state
    server.shutdown()
    server.server_close()


def run(app, monkeypatch, capsys, *args: str, key: str = KEY):
    monkeypatch.setenv("AEHUB_LIVE_KEY", key)
    code = live.main(["--origin", app["origin"], *args])
    return code, capsys.readouterr().out


def test_everything_connected_passes(app, monkeypatch, capsys):
    code, out = run(app, monkeypatch, capsys, "--expect-version", "1.0.2", "--require", "chatgpt", "google", "mcp")

    assert code == 0, out
    assert "FAIL" not in out and "SKIP" not in out
    assert "Python without Docker 3.14.9" in out


def test_nothing_set_up_is_skipped_unless_required(app, monkeypatch, capsys):
    app["pages"]["/api/models/chatgpt"] = {"connected": False}
    app["pages"]["/api/google"] = {"client_configured": False}
    app["pages"]["/api/tools"]["mcp"] = {"servers": []}

    code, out = run(app, monkeypatch, capsys)
    assert code == 0
    assert out.count("SKIP") == 3

    code, out = run(app, monkeypatch, capsys, "--require", "google")
    assert code == 1
    assert "FAIL  google" in out and "SKIP  chatgpt" in out


@pytest.mark.parametrize(
    "page, value, expected",
    [
        ("/api/models/chatgpt", {"connected": True, "limit": {"kind": "weekly"}}, "limit reached (weekly)"),
        ("/api/google", {"client_configured": True, "connected": True, "problem": "token revoked"}, "token revoked"),
        ("/api/memory", {"status": {"enabled": True, "embedder_kind": "hash"}}, "MEMORY → Embedder"),
        (
            "/api/memory",
            {"status": {"enabled": True, "embedder_kind": "sentence-transformers", "stale_vectors": 7}},
            "7 memory vector(s)",
        ),
    ],
    ids=["chatgpt-limit", "google-problem", "memory-hash", "memory-stale"],
)
def test_a_problem_fails_with_what_to_do(app, monkeypatch, capsys, page, value, expected):
    app["pages"][page] = value

    code, out = run(app, monkeypatch, capsys)

    assert code == 1
    assert expected in out


@pytest.mark.parametrize(
    "server, expected",
    [
        ({"name": "notion", "state": "login", "tools": []}, "wants a sign-in"),
        ({"name": "notion", "state": "connected", "tools": []}, "lists no tool"),
        ({"name": "notion", "state": "error", "tools": [], "error": "TLS failed"}, "TLS failed"),
    ],
)
def test_mcp_servers_one_line_each(app, monkeypatch, capsys, server, expected):
    app["pages"]["/api/tools"]["mcp"]["servers"].append(server)

    code, out = run(app, monkeypatch, capsys)

    assert code == 1
    assert "PASS  mcp notion" in out  # the first server still passes
    assert expected in out


def test_no_way_to_run_code_fails(app, monkeypatch, capsys):
    app["pages"]["/api/tools"]["sandbox"] = {"state": "not_installed", "python_without_docker": {"available": False}}

    code, out = run(app, monkeypatch, capsys)

    assert code == 1 and "no code can run" in out


def test_the_wrong_version_is_said(app, monkeypatch, capsys):
    code, out = run(app, monkeypatch, capsys, "--expect-version", "1.0.3")

    assert code == 1 and "expected 1.0.3" in out


@pytest.mark.parametrize("status, expected", [(401, "the key was refused"), (429, "too many wrong keys")])
def test_a_refused_key(app, monkeypatch, capsys, status, expected):
    app["login"] = status

    code, out = run(app, monkeypatch, capsys)

    assert code == 1 and expected in out


def test_the_key_comes_only_from_the_environment_and_is_never_printed(app, monkeypatch, capsys):
    code, out = run(app, monkeypatch, capsys)

    assert app["keys"] == [KEY]
    assert KEY not in out
    monkeypatch.delenv("AEHUB_LIVE_KEY")
    with pytest.raises(SystemExit):
        live.main(["--origin", app["origin"]])
    with pytest.raises(SystemExit):
        live.main(["--origin", app["origin"], "--key", KEY])


def test_addresses_are_masked(app, monkeypatch, capsys):
    code, out = run(app, monkeypatch, capsys)

    assert "samuele@example.com" not in out and "s***@example.com" in out
    assert "s***@gmail.com" in out
    assert live.mask(None) == "an account" and live.mask("no-at-sign") == "an account"


def test_a_page_that_fails_is_one_line_not_a_traceback(app, monkeypatch, capsys):
    app["status"]["/api/google"] = 500

    code, out = run(app, monkeypatch, capsys)

    assert code == 1
    assert "FAIL  google" in out and "answered 500" in out
    assert "Traceback" not in out


def test_the_app_closed(monkeypatch, capsys):
    import socket

    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    monkeypatch.setenv("AEHUB_LIVE_KEY", KEY)

    code = live.main(["--origin", f"http://127.0.0.1:{port}"])

    assert code == 1 and "is it open?" in capsys.readouterr().out


def test_only_web_addresses(monkeypatch):
    monkeypatch.setenv("AEHUB_LIVE_KEY", KEY)
    with pytest.raises(SystemExit):
        live.main(["--origin", "file:///etc/passwd"])
