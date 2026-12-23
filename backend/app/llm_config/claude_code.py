"""
@file backend/app/llm_config/claude_code.py
@description The owner's Claude plan through Claude Code (ADR-100).

Anthropic lets a person sign in to the unmodified Claude Code program with
their own Claude plan, and forbids apps to offer the Claude.ai login, to
read or keep its credentials, or to send requests with them
(https://code.claude.com/docs/en/legal-and-compliance). So ÆHub, like T3
Code, never touches the sign-in:

- **The program**: the `claude` the owner installed (AEHUB_CLAUDE_CODE_PATH,
  else the one on PATH or in its installer's folder), run as published.
  ÆHub ships no copy.
- **The sign-in**: SETTINGS starts `claude auth login --claudeai` locally
  or shows the command to run on the host. ÆHub checks `claude auth status`
  and keeps only whether the owner signed in and how.
- **The requests**: each model turn of a run is one `claude -p` with no
  built-in tool (adapters/claude_code.py). ÆHub's API key for the
  `anthropic` provider is never passed to it, so the turn uses the plan.
- **The limits**: Claude Code reports the plan's windows (five hours, week)
  in its output when they change (`rate_limit_event`). Between runs ÆHub
  asks Claude Code itself for them (`read_usage`, the Agent SDK's
  `get_usage` control request, as the Solomon project does): Claude Code
  reads claude.ai with its own sign-in and answers the percentages, so ÆHub
  still never sees a credential (ADR-120). The last values are kept here.
- **No price**: the turns cost the plan, not tokens (`claude_code:` models,
  pricing.price_for).
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
import time
from dataclasses import asdict, dataclass
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

from app.llm_config import cli
from app.llm_config.cli import STATUS_CACHE_SECONDS as STATUS_CACHE_SECONDS
from app.llm_config.cli import STATUS_SECONDS, PlanState, find_program, probe

PROVIDER = "claude_code"
PATH_SETTING = "AEHUB_CLAUDE_CODE_PATH"
INSTALL_PAGE = "https://code.claude.com/docs/en/setup"
USAGE_PAGE = "https://claude.ai/settings/usage"
LOGIN_COMMAND = "auth login --claudeai"

# Variables that would make Claude Code bill an API key instead of the plan.
API_KEY_VARIABLES = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN")
HOST_SESSION_VARIABLES = (
    "CLAUDECODE",
    "CLAUDE_CODE_SESSION_ID",
    "CLAUDE_CODE_HOST_SESSION_ID",
    "CLAUDE_CODE_CHILD_SESSION",
    "CLAUDE_CODE_SESSION_ATTENDED",
    "CLAUDE_CODE_MESSAGING_SOCKET",
    "CLAUDE_CODE_MESSAGING_TOKEN",
    "CLAUDE_CODE_EXECPATH",
    "CLAUDE_CODE_DESKTOP_APP_VERSION",
    "CLAUDE_EFFORT",
    "CLAUDE_PID",
    "CLAUDE_AGENT_SDK_VERSION",
)
# The windows Claude Code reports, by its names.
WINDOW_MINUTES = {
    "five_hour": 300,
    "seven_day": 7 * 24 * 60,
    "seven_day_opus": 7 * 24 * 60,
    "seven_day_sonnet": 7 * 24 * 60,
}


# Asking Claude Code for the plan's windows: at most every USAGE_SECONDS,
# longer after failures (up to USAGE_MAX_BACKOFF), as Solomon does.
USAGE_SECONDS = 300.0
USAGE_RETRY_SECONDS = 300.0
USAGE_MAX_BACKOFF = 3600.0
USAGE_TIMEOUT = 30.0
USAGE_ARGUMENTS = (
    "-p",
    "--verbose",
    "--input-format",
    "stream-json",
    "--output-format",
    "stream-json",
    "--tools",
    "",
    "--setting-sources",
    "",
    "--disable-slash-commands",
    "--no-session-persistence",
    "--name",
    "aehub-usage",
)


class NotAvailable(RuntimeError):
    """Claude Code is not installed, or not signed in with a Claude plan."""


def install_dirs() -> List[str]:
    """
    Where Claude Code's own installer and npm put `claude`, for an app opened
    from the Dock, the Start menu or a launcher, whose PATH lacks the user's
    shell additions. Adapted from T3 Code (MIT, Copyright (c) 2026 T3 Tools
    Inc.): packages/shared/src/vendorCliInstall.ts and
    listExistingPosixCliDirs in packages/shared/src/shell.ts.
    """
    home = os.path.expanduser("~")
    if os.name == "nt":
        profile = os.environ.get("USERPROFILE") or home
        dirs = [os.path.join(profile, ".local", "bin")]
        if os.environ.get("APPDATA"):
            dirs.append(os.path.join(os.environ["APPDATA"], "npm"))
        return dirs
    brew = "/opt/homebrew/bin" if sys.platform == "darwin" else "/home/linuxbrew/.linuxbrew/bin"
    return [os.path.join(home, ".local", "bin"), os.path.join(home, ".claude", "local"), brew, "/usr/local/bin"]


def cli_path() -> Optional[str]:
    """
    The Claude Code program: AEHUB_CLAUDE_CODE_PATH, else `claude` on PATH,
    else in the installers' folders. The path is read from the environment
    only, never from SETTINGS, so no saved setting can name a program to run.
    """
    return find_program(PATH_SETTING, "claude", install_dirs)


def environment() -> Dict[str, str]:
    """
    The environment of a Claude Code process: the user's, without ÆHub's API
    keys and without the variables of a Claude Code session that may have
    started ÆHub (a `claude` run with them acts as part of that session).
    The list and the entrypoint follow T3 Code (MIT, Copyright (c) 2026 T3
    Tools Inc.), apps/server/src/provider/Drivers/ClaudeHome.ts.
    """
    dropped = set(API_KEY_VARIABLES) | set(HOST_SESSION_VARIABLES)
    env = {name: value for name, value in os.environ.items() if name not in dropped}
    env["CLAUDE_CODE_ENTRYPOINT"] = "aehub"
    # No prompt for updates or telemetry questions in the middle of a turn.
    env.setdefault("DISABLE_AUTOUPDATER", "1")
    return env


@dataclass
class Window:
    name: str
    used_percent: Optional[float]
    window_minutes: Optional[int]
    resets_in_seconds: Optional[int]
    status: str


_state = PlanState(usage_from_events=True, clear_missing=False)
cached_status = _state.cached_status
forget_status = _state.forget_status
note_success = _state.note_success
reset_for_tests = _state.reset_for_tests
note_failure = _state.note_failure


async def _read_sign_in(path: str, status: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    _, answer, _ = await probe(path, "auth", "status", "--json", env=environment(), timeout=STATUS_SECONDS)
    auth = json.loads(answer or "{}")
    status["signed_in"] = bool(auth.get("loggedIn"))
    method = str(auth.get("authMethod") or "none")[:40]
    status["auth_method"] = method
    # A Claude plan signs in through claude.ai; a Console key or
    # a cloud provider is billed per token instead.
    per_token = any(word in method.lower() for word in ("key", "console", "bedrock", "vertex", "foundry"))
    status["plan"] = status["signed_in"] and not per_token
    return None


async def check(refresh: bool = False) -> Dict[str, Any]:
    """
    Whether Claude Code can answer: installed (its version), signed in, and
    with what (a Claude plan or another method). Cached STATUS_CACHE_SECONDS.
    Signed in with a plan, the plan's windows are asked too (read_usage).
    """
    found = await _state.check(refresh, cli_path, environment, _read_sign_in, auth_method=None, plan=False)
    if found.get("plan"):
        await read_usage(refresh)
    return found


def config_issue(roles: List[str]) -> Optional[Tuple[str, str, Dict[str, str]]]:
    return cli.config_issue(
        roles,
        PROVIDER,
        "Claude Code",
        cli_path(),
        cached_status,
        missing=f"the claude program is not found: install it ({INSTALL_PAGE}) or set {PATH_SETTING}.",
        signed_out="it is not signed in with a Claude plan: SETTINGS → Models → Claude Code.",
        account_field="plan",
    )


def note_rate_limit(info: Dict[str, Any]) -> None:
    """One `rate_limit_event` of Claude Code: the plan's window as it is now."""
    name = str(info.get("rateLimitType") or "")
    if name not in WINDOW_MINUTES:
        return
    used = info.get("utilization")
    resets = info.get("resetsAt")
    with _state.lock:
        _state.usage[name] = {
            "status": str(info.get("status") or "allowed")[:20],
            "used_percent": round(float(used) * 100, 1) if isinstance(used, (int, float)) else None,
            "resets_at": float(resets) if isinstance(resets, (int, float)) else None,
        }
        _state.usage_at = time.time()
        if info.get("status") == "rejected":
            _state.limit = {"kind": "limit", "code": name, "at": time.time()}


def note_usage_windows(rate_limits: Dict[str, Any]) -> bool:
    """
    The windows of a `get_usage` answer (utilization 0-100, ISO reset time).
    Returns whether any was read.
    """
    found: Dict[str, Dict[str, Any]] = {}
    for name in WINDOW_MINUTES:
        window = rate_limits.get(name)
        if not isinstance(window, dict):
            continue
        used = window.get("utilization_precise", window.get("utilization"))
        if isinstance(used, bool) or not isinstance(used, (int, float)):
            continue
        found[name] = {
            "status": "rejected" if used >= 100 else "allowed",
            "used_percent": round(max(0.0, min(100.0, float(used))), 1),
            "resets_at": _iso_time(window.get("resets_at")),
        }
    if not found:
        return False
    with _state.lock:
        _state.usage = found
        _state.usage_at = time.time()
    return True


def _iso_time(value: Any) -> Optional[float]:
    if not isinstance(value, str) or not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


@dataclass
class _UsageAsk:
    at: float = 0.0
    retry_at: float = 0.0
    failures: int = 0
    error: Optional[str] = None
    running: bool = False


_usage_ask = _UsageAsk()


def usage_error() -> Optional[str]:
    """Why the last `get_usage` gave no windows, if it did not."""
    return _usage_ask.error


async def _ask_usage(path: str) -> Dict[str, Any]:
    """One `get_usage` control request to Claude Code, as the Agent SDK sends it."""
    process = await asyncio.create_subprocess_exec(
        path,
        *USAGE_ARGUMENTS,
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
        env=environment(),
    )
    assert process.stdin is not None and process.stdout is not None
    try:
        for request_id, request in (
            ("aehub-init", {"subtype": "initialize"}),
            ("aehub-usage", {"subtype": "get_usage", "skip_behaviors": True}),
        ):
            line = {"type": "control_request", "request_id": request_id, "request": request}
            process.stdin.write((json.dumps(line) + "\n").encode("utf-8"))
        await process.stdin.drain()

        async def answer() -> Dict[str, Any]:
            assert process.stdout is not None
            while True:
                raw = await process.stdout.readline()
                if not raw:
                    raise ValueError("no usage answer")
                try:
                    event = json.loads(raw)
                except ValueError:
                    continue
                reply = event.get("response") if isinstance(event, dict) else None
                if event.get("type") != "control_response" or not isinstance(reply, dict):
                    continue
                if reply.get("request_id") != "aehub-usage":
                    continue
                if reply.get("subtype") != "success" or not isinstance(reply.get("response"), dict):
                    raise ValueError("usage refused")
                found: Dict[str, Any] = reply["response"]
                return found

        return await asyncio.wait_for(answer(), USAGE_TIMEOUT)
    finally:
        if process.stdin and not process.stdin.is_closing():
            process.stdin.close()
        await cli.stop_process(process)


async def read_usage(refresh: bool = False) -> bool:
    """
    Ask Claude Code for the plan's windows when it is signed in with a plan,
    at most every USAGE_SECONDS (`refresh` only skips that wait, never the
    back-off after failures). Returns whether new windows were read.
    """
    now = time.time()
    if _usage_ask.running or now < _usage_ask.retry_at or (not refresh and now - _usage_ask.at < USAGE_SECONDS):
        return False
    path = cli_path()
    status = cached_status()
    if path is None or not status or not status.get("plan"):
        return False
    # One ask at a time: a concurrent caller keeps the values already there.
    _usage_ask.at, _usage_ask.running = now, True
    try:
        usage = await _ask_usage(path)
        limits = usage.get("rate_limits")
        if not usage.get("rate_limits_available") or not isinstance(limits, dict):
            raise ValueError("no plan limits")
        if not note_usage_windows(limits):
            raise ValueError("no windows")
    except (OSError, ValueError, asyncio.TimeoutError) as exc:
        _usage_ask.failures += 1
        delay = min(USAGE_MAX_BACKOFF, USAGE_RETRY_SECONDS * 2 ** (_usage_ask.failures - 1))
        _usage_ask.retry_at = now + delay
        _usage_ask.error = str(exc) if isinstance(exc, ValueError) else type(exc).__name__
        return False
    finally:
        _usage_ask.running = False
    _usage_ask.failures, _usage_ask.retry_at, _usage_ask.error = 0, 0.0, None
    return True


def reset_usage_for_tests() -> None:
    _usage_ask.at = _usage_ask.retry_at = 0.0
    _usage_ask.failures, _usage_ask.error, _usage_ask.running = 0, None, False


def windows() -> List[Window]:
    """The plan's windows last reported, with the time left to their reset."""
    with _state.lock:
        seen = _state.usage.copy()
    return _windows_of(seen)


def _windows_of(seen: Dict[str, Any]) -> List[Window]:
    now = time.time()
    return [
        Window(
            name=name,
            used_percent=window["used_percent"],
            window_minutes=WINDOW_MINUTES[name],
            resets_in_seconds=max(0, int(window["resets_at"] - now)) if window["resets_at"] else None,
            status=window["status"],
        )
        for name, window in sorted(seen.items())
    ]


def _window_dicts(usage: Dict[str, Any]) -> List[Dict[str, Any]]:
    return [asdict(window) for window in _windows_of(usage)]


def status() -> Dict[str, Any]:
    return _state.snapshot(USAGE_PAGE, INSTALL_PAGE, _window_dicts)


def login_command() -> str:
    return cli.command(cli_path() or "claude", LOGIN_COMMAND)


__all__ = [
    "INSTALL_PAGE",
    "NotAvailable",
    "PATH_SETTING",
    "PROVIDER",
    "USAGE_PAGE",
    "check",
    "cached_status",
    "cli_path",
    "config_issue",
    "environment",
    "forget_status",
    "install_dirs",
    "login_command",
    "note_failure",
    "note_rate_limit",
    "note_success",
    "note_usage_windows",
    "read_usage",
    "reset_usage_for_tests",
    "status",
    "usage_error",
    "windows",
]
