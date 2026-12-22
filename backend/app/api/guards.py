"""
@file backend/app/api/guards.py
@description Shared role checks and HTTP responses for explicitly public domain failures.
"""

from __future__ import annotations

from contextlib import contextmanager
from typing import TYPE_CHECKING, Iterator

from fastapi import HTTPException

from app.core.security import Principal
from app.domain.models.identity import RoleEnum

if TYPE_CHECKING:
    from app.files.drafts import DraftError
    from app.skills.skill_hub import HubError
    from app.voice.catalog import VoiceDownloadError


def require_admin(principal: Principal, detail: str) -> None:
    if principal.role != RoleEnum.ADMIN:
        raise HTTPException(status_code=403, detail=detail)


@contextmanager
def http_errors(error: type[DraftError | HubError | VoiceDownloadError]) -> Iterator[None]:
    """Expose only the named failure. Unexpected exceptions retain their normal handling."""
    try:
        yield
    except error as exc:
        raise HTTPException(status_code=exc.status, detail=str(exc)) from exc
