"""
@file scripts/live_accounts.py
@description The checks with real accounts (ADR-095), against an installed
ÆHub, before a release: what CI cannot do, because it has no ChatGPT plan,
no Google account and no MCP server of the owner's.

    set AEHUB_LIVE_KEY=aehub_dev_...      (a device key from SYSTEM → Devices)
    python scripts/live_accounts.py --origin http://127.0.0.1:3002 --expect-version 1.0.2

It signs in with the key (taken from the environment only, never from the
command line, never printed), reads the app's own status pages and writes
one line per check: PASS, FAIL (with what to do) or SKIP (not set up, and
not asked for with --require). Nothing is written to the app; no message is
sent to a model. The exit code is 1 when a check failed.

The checks: the app answers and has the expected version; the ChatGPT plan
is signed in and has no limit reached; Google is connected without a
problem; every allowed MCP server is connected and lists its tools; the
memory uses the MiniLM model with no vector left to remake; the Tools page
reports the sandbox (Docker, or Python without Docker).

The steps a person must do (a run with each account, a clean install) are in
docs/developers/release-acceptance.md. Only the standard library is used.
"""

from __future__ import annotations

import argparse
import http.cookiejar
import json
import os
import sys
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional, Sequence

PASS, FAIL, SKIP = "PASS", "FAIL", "SKIP"
TIMEOUT_SECONDS = 20.0
ACCOUNTS = ("chatgpt", "google", "mcp")


@dataclass
class Check:
    name: str
    result: str
    detail: str


class Client:
    """The app's API with the session cookie of one sign-in."""

    def __init__(self, origin: str) -> None:
        self.origin = origin.rstrip("/")
        self.jar = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.jar))

    def call(self, method: str, path: str, body: Optional[Dict[str, Any]] = None) -> Any:
        data = json.dumps(body).encode("utf-8") if body is not None else None
        request = urllib.request.Request(
            self.origin + path,
            data=data,
            method=method,
            headers={"Content-Type": "application/json", "Origin": self.origin},
        )
        with self.opener.open(request, timeout=TIMEOUT_SECONDS) as answer:  # nosec B310 - the owner's own app, http(s) only (checked in main)
            text = answer.read().decode("utf-8")
        return json.loads(text) if text else None

    def sign_in(self, key: str) -> None:
        self.call("POST", "/api/auth/login", {"key": key})


def mask(email: Optional[str]) -> str:
    """An address shown without giving it away: s***@example.com."""
    if not email or "@" not in email:
        return "an account"
    name, _, domain = email.partition("@")
    return f"{name[:1]}***@{domain}"


def check_app(client: Client, expect_version: Optional[str]) -> Check:
    system = client.call("GET", "/api/system")
    version = (system or {}).get("app", {}).get("version")
    if expect_version and version != expect_version:
        return Check("app", FAIL, f"version {version!r}, expected {expect_version}: install the new release first")
    database = (system or {}).get("database", {})
    if not database.get("ok"):
        return Check("app", FAIL, "the database does not answer: see SYSTEM → Logs")
    return Check("app", PASS, f"version {version}, database revision {database.get('revision')}")


def check_chatgpt(client: Client) -> Check:
    plan = client.call("GET", "/api/models/chatgpt") or {}
    if not plan.get("connected"):
        return Check("chatgpt", SKIP, "not signed in: SETTINGS → Models → Continue with ChatGPT")
    limit = plan.get("limit")
    if limit:
        return Check("chatgpt", FAIL, f"limit reached ({limit.get('kind')}): try again after it resets")
    return Check("chatgpt", PASS, f"signed in as {mask(plan.get('email'))}, tokens kept in {plan.get('storage')}")


def check_google(client: Client) -> Check:
    google = client.call("GET", "/api/google") or {}
    if not google.get("client_configured"):
        return Check("google", SKIP, "no Google client: docs/user/configuration.md, Google")
    if not google.get("connected"):
        return Check("google", SKIP, "not connected: SETTINGS → Google → Connect")
    if google.get("problem"):
        return Check("google", FAIL, f"connected with a problem: {google['problem']}")
    return Check("google", PASS, f"{mask(google.get('account'))}, {len(google.get('scopes') or [])} scope(s)")


def check_mcp(client: Client) -> List[Check]:
    tools = client.call("GET", "/api/tools") or {}
    servers = (tools.get("mcp") or {}).get("servers") or []
    if not servers:
        return [Check("mcp", SKIP, "no MCP server allowed: TOOLS → MCP servers")]
    found: List[Check] = []
    for server in servers:
        name = f"mcp {server.get('name') or server.get('url')}"
        state = server.get("state")
        if state == "connected" and server.get("tools"):
            found.append(Check(name, PASS, f"{len(server['tools'])} tool(s)"))
        elif state == "connected":
            found.append(Check(name, FAIL, "connected but lists no tool: TOOLS → Reconnect"))
        elif state == "login":
            found.append(Check(name, FAIL, "wants a sign-in: TOOLS → Sign in"))
        else:
            found.append(Check(name, FAIL, f"{state}: {server.get('error') or 'no answer'}"))
    return found


def check_memory(client: Client) -> Check:
    status = (client.call("GET", "/api/memory") or {}).get("status") or {}
    if not status.get("enabled"):
        return Check("memory", SKIP, "the memory is off: MEMORY → on")
    if status.get("embedder_kind") != "sentence-transformers":
        return Check(
            "memory", FAIL, f"embedder {status.get('embedder_kind')!r}: MEMORY → Embedder → sentence-transformers"
        )
    stale = int(status.get("stale_vectors") or 0)
    if stale:
        return Check(
            "memory", FAIL, f"{stale} memory vector(s) still to remake: wait a few minutes, or MEMORY → Recompute"
        )
    return Check("memory", PASS, f"{status.get('embedder')}, {status.get('total', 0)} memories")


def check_sandbox(client: Client) -> Check:
    sandbox = (client.call("GET", "/api/tools") or {}).get("sandbox") or {}
    state = sandbox.get("state")
    wasi = sandbox.get("python_without_docker") or {}
    if state in ("ready", "service"):
        return Check("sandbox", PASS, "Docker runs Python and shell")
    if wasi.get("available"):
        downloaded = "downloaded" if wasi.get("downloaded") else "downloaded at the first call"
        return Check("sandbox", PASS, f"Docker {state}; Python without Docker {wasi.get('python')} ({downloaded})")
    return Check("sandbox", FAIL, f"Docker {state} and Python without Docker off: no code can run")


def run_checks(client: Client, expect_version: Optional[str]) -> List[Check]:
    steps: List[tuple[str, Callable[[], Any]]] = [
        ("app", lambda: check_app(client, expect_version)),
        ("chatgpt", lambda: check_chatgpt(client)),
        ("google", lambda: check_google(client)),
        ("mcp", lambda: check_mcp(client)),
        ("memory", lambda: check_memory(client)),
        ("sandbox", lambda: check_sandbox(client)),
    ]
    checks: List[Check] = []
    for name, step in steps:
        try:
            found = step()
        except urllib.error.HTTPError as exc:
            found = Check(name, FAIL, f"the app answered {exc.code}")
        except (urllib.error.URLError, TimeoutError, OSError, ValueError) as exc:
            found = Check(name, FAIL, f"no answer ({type(exc).__name__})")
        checks.extend(found if isinstance(found, list) else [found])
    return checks


def apply_required(checks: List[Check], required: Sequence[str]) -> List[Check]:
    """A SKIP of an account the owner asked for (--require) is a FAIL."""
    return [
        Check(check.name, FAIL, check.detail) if check.result == SKIP and check.name.split()[0] in required else check
        for check in checks
    ]


def report(checks: List[Check]) -> str:
    width = max(len(check.name) for check in checks)
    return "\n".join(f"{check.result}  {check.name.ljust(width)}  {check.detail}" for check in checks)


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--origin", required=True, help="the app's address, e.g. http://127.0.0.1:3002")
    parser.add_argument("--expect-version", help="the version just installed, e.g. 1.0.2")
    parser.add_argument("--require", nargs="*", default=[], choices=ACCOUNTS, help="accounts that must be connected")
    args = parser.parse_args(argv)

    if not args.origin.startswith(("http://", "https://")):
        parser.error("--origin must be an http or https address")
    key = os.environ.get("AEHUB_LIVE_KEY", "").strip()
    if not key:
        parser.error("set AEHUB_LIVE_KEY to a device key (SYSTEM → Devices); it is never read from the command line")

    client = Client(args.origin)
    try:
        client.sign_in(key)
    except urllib.error.HTTPError as exc:
        reason = "too many wrong keys, wait and retry" if exc.code == 429 else "the key was refused"
        print(f"FAIL  sign-in  {reason} ({exc.code})")
        return 1
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        print(f"FAIL  sign-in  the app does not answer at {args.origin} ({type(exc).__name__}): is it open?")
        return 1

    checks = apply_required(run_checks(client, args.expect_version), args.require)
    print(report(checks))
    return 1 if any(check.result == FAIL for check in checks) else 0


if __name__ == "__main__":
    sys.exit(main())
