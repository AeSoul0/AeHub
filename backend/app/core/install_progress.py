"""
@file backend/app/core/install_progress.py
@description Progress and terminal states shared by skill and voice installations.
"""

from __future__ import annotations

import time
import uuid
from dataclasses import dataclass, field
from typing import Any


@dataclass(kw_only=True)
class InstallProgress:
    """Cancellation stops downloads. Once saving begins only the writer knows the outcome."""

    id: str = field(default_factory=lambda: uuid.uuid4().hex)
    state: str = "running"
    done: int = 0
    current: str | None = None
    error: str | None = None
    started_at: float = field(default_factory=time.time)
    finished_at: float | None = None
    saving: bool = field(default=False, init=False)

    def finish(self, state: str, error: str | None = None) -> None:
        if self.state != "running":
            return
        self.error = error
        self.current = None
        self.finished_at = time.time()
        self.state = state

    def cancel(self) -> bool:
        if self.state != "running" or self.saving:
            return False
        self.finish("cancelled")
        return True

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "state": self.state,
            "done": self.done,
            "current": self.current,
            "error": self.error,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
        }
