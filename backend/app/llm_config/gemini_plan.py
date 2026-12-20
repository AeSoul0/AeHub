"""
@file backend/app/llm_config/gemini_plan.py
@description The owner's Gemini plan through Google's Antigravity CLI
(ADR-102), the way ADR-100 takes the Claude plan through Claude Code and
ADR-101 the Mistral plan through Vibe: the program the owner installed and
signed in is run as published, and ÆHub never touches the sign-in.

- **The program**: the `agy` the owner installed with Google's installer
  (AEHUB_GEMINI_PLAN_PATH, else the one on PATH or in the installers'
  folder). ÆHub ships no copy.
- **The sign-in**: `agy login` opens Google's browser flow. Google keeps
  the credentials in the computer's keyring. ÆHub only
  asks whether they seem to be there, never their value.
- **The requests**: each model turn of a run is one `agy -p` headless, in
  JSON (adapters/gemini_plan.py). Headless answers with the credentials
  cached on this computer; a tool that would need an approval is soft-denied
  by the program itself, so a run asks no question and touches nothing.
- **The quota**: `agy usage --json` reports what is left of
  the plan without starting a conversation - the check runs it, so both
  SETTINGS and the limits chip see the windows (ADR-099).
- **No price**: the turns cost the plan, not tokens (`gemini_plan:` models,
  pricing.price_for).
"""

from __future__ import annotations

import json
import math
import os
import time
from datetime import datetime
from itertools import islice
from typing import Any, Dict, Iterator, List, Optional, Tuple

from app.llm_config import cli
from app.llm_config.cli import STATUS_CACHE_SECONDS as STATUS_CACHE_SECONDS
from app.llm_config.cli import STATUS_SECONDS, PlanState, find_program, probe

PROVIDER = "gemini_plan"
PATH_SETTING = "AEHUB_GEMINI_PLAN_PATH"
PROGRAM = "agy"
INSTALL_PAGE = "https://antigravity.google/docs/cli"
USAGE_PAGE = "https://antigravity.google/docs/cli/commands/usage/"
LOGIN_COMMAND = "login"

# Windows of the plan, at most: the quota of each model of the plan.
MAX_WINDOWS = 8


class NotAvailable(RuntimeError):
    """The Antigravity CLI is not installed, or has no sign-in cached."""


def install_dirs() -> List[str]:
    """
    Where Google's installer puts `agy`, for an app opened from the Dock,
    the Start menu or a launcher, whose PATH lacks the user's shell
    additions (the installer's default is ~/.local/bin, and
    %LOCALAPPDATA%\\agy\\bin on Windows).
    """
    home = os.path.expanduser("~")
    if os.name == "nt":
        profile = os.environ.get("USERPROFILE") or home
        local = os.environ.get("LOCALAPPDATA") or os.path.join(profile, "AppData", "Local")
        return [os.path.join(local, "agy", "bin"), os.path.join(home, ".local", "bin")]
    return [os.path.join(home, ".local", "bin"), "/usr/local/bin"]


def cli_path() -> Optional[str]:
    """
    The Antigravity CLI program: AEHUB_GEMINI_PLAN_PATH, else `agy` on PATH,
    else in the installers' folders. The path is read from the environment
    only, never from SETTINGS, so no saved setting can name a program to run.
    """
    return find_program(PATH_SETTING, PROGRAM, install_dirs)


def environment() -> Dict[str, str]:
    """
    The environment of an `agy` process: the user's, as it is. The sign-in
    lives in the computer's keyring, but a GEMINI_API_KEY the owner set is
    also a way the program accepts: dropping it would cut the plan off, not
    protect it.
    """
    return dict(os.environ)


def _records(items: Any) -> Iterator[Dict[str, Any]]:
    if isinstance(items, list):
        yield from (item for item in items if isinstance(item, dict))


def _reset_delay(reset: Any) -> Optional[float]:
    if not isinstance(reset, str):
        return None
    try:
        timestamp = datetime.fromisoformat(reset.replace("Z", "+00:00")).timestamp()
        return max(0.0, timestamp - time.time()) if timestamp > 0 else None
    except (ValueError, OverflowError, OSError):
        return None


def _grouped_windows(groups: Any) -> Iterator[Dict[str, Any]]:
    for group in _records(groups):
        for bucket in _records(group.get("buckets")):
            fraction = bucket.get("remaining_fraction")
            if isinstance(fraction, bool) or not isinstance(fraction, (int, float)) or not math.isfinite(fraction):
                continue
            label = bucket.get("name") or bucket.get("window") or bucket.get("id")
            name = " · ".join(part for part in (group.get("name"), label) if isinstance(part, str))
            if name:
                yield {
                    "name": name[:80],
                    "used_percent": round(100 * (1 - min(1.0, max(0.0, fraction))), 1),
                    "window_minutes": {"5h": 300, "weekly": 10_080}.get(str(bucket.get("window"))),
                    "resets_in_seconds": _reset_delay(bucket.get("reset_time")),
                }


def _flat_windows(payload: Dict[str, Any]) -> Iterator[Dict[str, Any]]:
    # The first list is authoritative, even when empty.
    reports = (payload.get(key) for key in ("models", "windows", "quotas"))
    items = next((report for report in reports if isinstance(report, list)), None)
    for item in _records(items):
        name = item.get("name") or item.get("model") or item.get("id")
        used = item.get("used_percent", item.get("percent", item.get("used")))
        if name is None or not isinstance(used, (int, float)):
            continue
        minutes = item.get("window_minutes")
        delay = item.get("resets_in_seconds")
        yield {
            "name": str(name)[:80],
            "used_percent": round(float(used), 1),
            "window_minutes": minutes if isinstance(minutes, int) else None,
            "resets_in_seconds": float(delay) if isinstance(delay, (int, float)) else None,
        }


def windows_of(payload: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Read the command envelope or a legacy flat report, counting only valid windows."""
    command = payload.get("command")
    if isinstance(command, dict):
        data = command.get("data")
        if payload.get("status") != "SUCCESS" or command.get("name") != "usage" or not isinstance(data, dict):
            return []
        windows = _grouped_windows(data.get("groups"))
    else:
        windows = _flat_windows(payload)
    return list(islice(windows, MAX_WINDOWS))


_state = PlanState()
cached_status = _state.cached_status
forget_status = _state.forget_status
note_success = _state.note_success
reset_for_tests = _state.reset_for_tests
note_failure = _state.note_failure


def _signed_out_said(said: str) -> bool:
    lowered = said.lower()
    return any(word in lowered for word in ("authentication", "sign in", "sign-in", "logged in", "login", "credential"))


async def _read_sign_in(path: str, status: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    try:
        code, said, err = await probe(
            path, "usage", "--json", env=environment(), timeout=STATUS_SECONDS, capture_errors=True
        )
    except (OSError, ValueError, TimeoutError):
        status["signed_in"] = None
        raise
    if code == 0:
        try:
            payload = json.loads(said)
        except ValueError:
            payload = None
        if isinstance(payload, dict) and payload.get("status", "SUCCESS") == "SUCCESS":
            status["signed_in"] = True
            return payload
        else:
            # The quota that answers is the sign-in: what cannot be
            # read is no proof either way.
            status["signed_in"] = None
            status["error"] = "usage_not_json"
    elif _signed_out_said(f"{said} {err}"):
        status["signed_in"] = False
    else:
        # A quota that could not be read is not proof of a sign-out:
        # the plan may still answer.
        status["signed_in"] = None
        status["error"] = f"usage_failed_{code}"
    return None


async def check(refresh: bool = False) -> Dict[str, Any]:
    """
    Whether the Antigravity CLI can answer: installed (its version) and with
    a sign-in cached (its quota answers, which costs no conversation).
    Cached STATUS_CACHE_SECONDS.
    """
    return await _state.check(refresh, cli_path, environment, _read_sign_in, capture_errors=True)


def cached_windows() -> List[Dict[str, Any]]:
    with _state.lock:
        return windows_of(_state.usage)


def config_issue(roles: List[str]) -> Optional[Tuple[str, str, Dict[str, str]]]:
    return cli.config_issue(
        roles,
        PROVIDER,
        "The Gemini plan",
        cli_path(),
        cached_status,
        missing=f"the Antigravity CLI (agy) is not found: install it ({INSTALL_PAGE}) or set {PATH_SETTING}.",
        signed_out="Antigravity has no sign-in cached: SETTINGS \u2192 AI subscriptions \u2192 Gemini plan.",
    )


def status() -> Dict[str, Any]:
    return _state.snapshot(USAGE_PAGE, INSTALL_PAGE, windows_of)


def login_command() -> str:
    return cli.command(cli_path() or PROGRAM, LOGIN_COMMAND)


__all__ = [
    "INSTALL_PAGE",
    "LOGIN_COMMAND",
    "MAX_WINDOWS",
    "NotAvailable",
    "PATH_SETTING",
    "PROGRAM",
    "PROVIDER",
    "USAGE_PAGE",
    "cached_status",
    "cached_windows",
    "check",
    "cli_path",
    "config_issue",
    "environment",
    "forget_status",
    "install_dirs",
    "login_command",
    "note_failure",
    "note_success",
    "reset_for_tests",
    "status",
    "windows_of",
]
