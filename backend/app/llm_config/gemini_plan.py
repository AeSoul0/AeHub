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
from typing import Any, Dict, List, Optional, Tuple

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


def windows_of(payload: Dict[str, Any]) -> List[Dict[str, Any]]:
    """
    Read quota groups and their windows from the command envelope. Also
    accept the older flat usage reports.
    """
    windows: List[Dict[str, Any]] = []
    command = payload.get("command")
    if isinstance(command, dict):
        data = command.get("data")
        if payload.get("status") != "SUCCESS" or command.get("name") != "usage" or not isinstance(data, dict):
            return []
        groups = data.get("groups")
        for group in groups if isinstance(groups, list) else ():
            if not isinstance(group, dict) or not isinstance(group.get("buckets"), list):
                continue
            for bucket in group["buckets"]:
                if not isinstance(bucket, dict):
                    continue
                fraction = bucket.get("remaining_fraction")
                if isinstance(fraction, bool) or not isinstance(fraction, (int, float)) or not math.isfinite(fraction):
                    continue
                reset = bucket.get("reset_time")
                remaining = None
                if isinstance(reset, str):
                    try:
                        timestamp = datetime.fromisoformat(reset.replace("Z", "+00:00")).timestamp()
                        if timestamp > 0:
                            remaining = max(0.0, timestamp - time.time())
                    except (ValueError, OverflowError, OSError):
                        pass
                label = bucket.get("name") or bucket.get("window") or bucket.get("id")
                bucket_name = " · ".join(part for part in (group.get("name"), label) if isinstance(part, str))
                if bucket_name:
                    windows.append(
                        {
                            "name": bucket_name[:80],
                            "used_percent": round(100 * (1 - min(1.0, max(0.0, fraction))), 1),
                            "window_minutes": {"5h": 300, "weekly": 10_080}.get(str(bucket.get("window"))),
                            "resets_in_seconds": remaining,
                        }
                    )
                if len(windows) == MAX_WINDOWS:
                    return windows
        return windows
    # One list only: the program's shape may change, but it says it once.
    for key in ("models", "windows", "quotas"):
        items = payload.get(key)
        if isinstance(items, list):
            break
    else:
        return windows
    for item in items:
        if not isinstance(item, dict):
            continue
        name = item.get("name") or item.get("model") or item.get("id")
        used = item.get("used_percent", item.get("percent", item.get("used")))
        if name is None or not isinstance(used, (int, float)):
            continue
        window: Dict[str, Any] = {
            "name": str(name)[:80],
            "used_percent": round(float(used), 1),
            "window_minutes": item.get("window_minutes") if isinstance(item.get("window_minutes"), int) else None,
            "resets_in_seconds": (
                item.get("resets_in_seconds") if isinstance(item.get("resets_in_seconds"), (int, float)) else None
            ),
        }
        if window["resets_in_seconds"] is not None:
            window["resets_in_seconds"] = float(window["resets_in_seconds"])
        windows.append(window)
        if len(windows) >= MAX_WINDOWS:
            return windows
    return windows


_state = PlanState()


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


def cached_status() -> Optional[Dict[str, Any]]:
    return _state.cached_status()


def cached_windows() -> List[Dict[str, Any]]:
    with _state.lock:
        return windows_of(_state.usage)


def forget_status() -> None:
    _state.forget_status()


def config_issue(roles: List[str]) -> Optional[Tuple[str, str, Dict[str, str]]]:
    """
    The Antigravity CLI missing, or known to have no sign-in cached (ADR-102),
    as the configuration check's (code, message, values). Whether a sign-in
    is there comes from the last check: a check runs a program, so the
    configuration check never waits for one, and an unknown sign-in is no
    problem.
    """
    used_by = ", ".join(roles)
    if cli_path() is None:
        return (
            "gemini_plan_missing",
            f"The Gemini plan is used by {used_by}, but the Antigravity CLI (agy) is not found: install it "
            f"({INSTALL_PAGE}) or set {PATH_SETTING}.",
            {"roles": used_by},
        )
    status = cached_status()
    if status is not None and status["installed"] and status["signed_in"] is False:
        return (
            "gemini_plan_signed_out",
            f"The Gemini plan is used by {used_by}, but Antigravity has no sign-in cached: "
            "SETTINGS \u2192 AI subscriptions \u2192 Gemini plan.",
            {"roles": used_by},
        )
    return None


def note_failure(kind: str, code: str) -> None:
    """A turn refused: the plan's limit, no sign-in cached, or an error."""
    _state.note_failure(kind, code)


def note_success() -> None:
    _state.note_success()


def status() -> Dict[str, Any]:
    """What SETTINGS shows of the plan: the last check, windows, last refusal."""
    with _state.lock:
        checked = dict(_state.status) if _state.status is not None else None
        windows = windows_of(_state.usage) if checked and checked.get("signed_in") else []
        usage_at = _state.usage_at if windows else None
        limit = dict(_state.limit) if _state.limit else None
    return {
        "check": checked,
        "windows": windows,
        "windows_at": usage_at,
        "limit": limit,
        "usage_page": USAGE_PAGE,
        "install_page": INSTALL_PAGE,
    }


def login_command() -> str:
    """Run Antigravity’s own browser sign-in without opening its interactive session."""
    path = cli_path() or PROGRAM
    quoted = f'"{path}"' if " " in path else path
    return f"{quoted} {LOGIN_COMMAND}"


def reset_for_tests() -> None:
    with _state.lock:
        _state.status, _state.checked, _state.usage, _state.limit = None, 0.0, {}, None
        _state.usage_at = None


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
