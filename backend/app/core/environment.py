"""
@file backend/app/core/environment.py
@description Read positive timeouts from the process environment.
"""

from __future__ import annotations

import os


def positive_seconds(variable: str, default: float) -> float:
    """A positive number of seconds from the environment, else the default."""
    try:
        value = float(os.getenv(variable, ""))
    except ValueError:
        return default
    return value if value > 0 else default
