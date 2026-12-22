"""
@file evals/cli_setup.py
@description Set up the backend path and offline defaults for the evaluation commands.
"""

from __future__ import annotations

import os
import secrets
import sys
from pathlib import Path


def configure(*, live: bool = False, checker: bool = False) -> None:
    # Live evaluations must read the configured values. Offline runs can use
    # throwaway settings and never override the caller's environment.
    if not live:
        os.environ.setdefault("AEHUB_SECRET_KEY", secrets.token_urlsafe(32))
        os.environ.setdefault("POSTGRES_URL", "postgresql://offline-eval@localhost:5432/offline-eval")
        if checker:
            os.environ.setdefault("AEHUB_CHECKER_MODEL", "eval-critic")
        os.environ.setdefault("AEHUB_TELEMETRY_CONSOLE", "0")

    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
