"""
@file backend/app/llm_config/vibe.py
@description The owner's Mistral plan through the Vibe program (ADR-101), the
way ADR-100 takes the Claude plan through Claude Code: the program the owner
installed and signed in is run as published, and ÆHub never touches the
sign-in.

- **The program**: the `vibe` the owner installed (AEHUB_VIBE_PATH, else the
  one on PATH or in an installer's folder). ÆHub ships no copy.
- **The sign-in**: the installed vibe-acp companion opens the browser and
  reports account status. Older versions can still run vibe --setup.
- **The requests**: each model turn of a run is one `vibe -p` in
  programmatic mode with no tool (adapters/vibe.py). A Mistral key on a Pro
  plan uses the plan's included API allowance (ADR-100).
- **No windows**: unlike Claude Code, Vibe's programmatic output reports no
  rate-limit window, so SETTINGS shows the last refusal only.
- **No price**: the turns cost the plan, not tokens (`vibe:` models,
  pricing.price_for).
"""

from __future__ import annotations

import os
from typing import Any, Dict, List, Optional, Tuple

from app.llm_config import vibe_auth
from app.llm_config.cli import STATUS_CACHE_SECONDS as STATUS_CACHE_SECONDS
from app.llm_config.cli import STATUS_SECONDS as STATUS_SECONDS
from app.llm_config.cli import PlanState, find_program

PROVIDER = "vibe"
PATH_SETTING = "AEHUB_VIBE_PATH"
INSTALL_PAGE = "https://docs.mistral.ai/vibe"
USAGE_PAGE = "https://console.mistral.ai/usage"
LOGIN_COMMAND = "--setup"
# The default variable Vibe reads its key from (its configuration may name
# another one; this is only what "seems signed in" means for SETTINGS).
KEY_VARIABLE = "MISTRAL_API_KEY"


class NotAvailable(RuntimeError):
    """Vibe is not installed, or has no key to answer with."""


def install_dirs() -> List[str]:
    """
    Where Vibe's installer and pip put `vibe`, for an app opened from the
    Dock, the Start menu or a launcher, whose PATH lacks the user's shell
    additions.
    """
    home = os.path.expanduser("~")
    if os.name == "nt":
        profile = os.environ.get("USERPROFILE") or home
        return [os.path.join(profile, ".local", "bin"), os.path.join(home, "AppData", "Roaming", "Python", "Scripts")]
    return [os.path.join(home, ".local", "bin"), "/usr/local/bin"]


def cli_path() -> Optional[str]:
    """
    The Vibe program: AEHUB_VIBE_PATH, else `vibe` on PATH, else in the
    installers' folders. The path is read from the environment only, never
    from SETTINGS, so no saved setting can name a program to run.
    """
    return find_program(PATH_SETTING, "vibe", install_dirs)


def environment() -> Dict[str, str]:
    """
    The environment of a Vibe process: the user's, as it is. Unlike Claude
    Code, Vibe's sign-in may live in an environment variable (MISTRAL_API_KEY
    by default): dropping it would cut the plan off, not protect it.
    """
    return dict(os.environ)


def configured_key() -> bool:
    """
    Whether a key seems to be there, without reading it: the default
    variable is set, or Vibe's own configuration exists (it may name
    another variable, or hold the provider itself).
    """
    if (os.getenv(KEY_VARIABLE) or "").strip():
        return True
    home = os.path.expanduser("~")
    return os.path.isfile(os.path.join(home, ".vibe", "config.toml"))


_state = PlanState()


async def _read_sign_in(path: str, status: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    companion = vibe_auth.companion(path)
    signed_in = await vibe_auth.account(companion) if companion else None
    status["signed_in"] = configured_key() if signed_in is None else signed_in
    return None


async def check(refresh: bool = False) -> Dict[str, Any]:
    """
    Whether Vibe can answer: installed (its version) and with a key to
    answer with, as far as can be known without reading one. Cached
    STATUS_CACHE_SECONDS.
    """
    return await _state.check(refresh, cli_path, environment, _read_sign_in)


def cached_status() -> Optional[Dict[str, Any]]:
    return _state.cached_status()


def forget_status() -> None:
    _state.forget_status()


def config_issue(roles: List[str]) -> Optional[Tuple[str, str, Dict[str, str]]]:
    """
    Vibe missing, or known to have no key (ADR-101), as the configuration
    check's (code, message, values). Whether a key is there comes from the
    last check: a check runs a program, so the configuration check never
    waits for one, and an unknown sign-in is no problem.
    """
    used_by = ", ".join(roles)
    if cli_path() is None:
        return (
            "vibe_missing",
            f"Vibe is used by {used_by}, but the vibe program is not found: install it "
            f"({INSTALL_PAGE}) or set {PATH_SETTING}.",
            {"roles": used_by},
        )
    status = cached_status()
    if status is not None and status["installed"] and not status["signed_in"]:
        return (
            "vibe_signed_out",
            f"Vibe is used by {used_by}, but Vibe is signed out: SETTINGS → Models → Vibe.",
            {"roles": used_by},
        )
    return None


def note_failure(kind: str, code: str) -> None:
    """A turn refused: the plan's limit, no key, or an error of Vibe."""
    _state.note_failure(kind, code)


def note_success() -> None:
    _state.note_success()


def status() -> Dict[str, Any]:
    """What SETTINGS shows of the plan: the last check and the last refusal."""
    with _state.lock:
        checked = dict(_state.status) if _state.status is not None else None
        limit = dict(_state.limit) if _state.limit else None
    return {
        "check": checked,
        "windows": [],
        "windows_at": None,
        "limit": limit,
        "usage_page": USAGE_PAGE,
        "install_page": INSTALL_PAGE,
    }


def login_command() -> str:
    """The command that signs Vibe in, as the owner types it in a terminal."""
    path = cli_path() or "vibe"
    quoted = f'"{path}"' if " " in path else path
    return f"{quoted} {LOGIN_COMMAND}"


def reset_for_tests() -> None:
    with _state.lock:
        _state.status, _state.checked, _state.limit = None, 0.0, None


__all__ = [
    "INSTALL_PAGE",
    "KEY_VARIABLE",
    "LOGIN_COMMAND",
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
    "note_success",
    "reset_for_tests",
    "status",
]
