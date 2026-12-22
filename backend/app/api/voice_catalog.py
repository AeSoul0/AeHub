"""
@file backend/app/api/voice_catalog.py
@description The Piper voice browser (roadmap point 11, ADR-111). Admin
only: every route reads the internet or writes the voices folder.

GET    /api/voice/piper/voices          the catalogue: every voice with its
                                        language, quality, size and whether
                                        it is on disk (?refresh=true reads it
                                        again now).
DELETE /api/voice/piper/voices/{name}   delete an installed voice (not the
                                        one that speaks the replies).
GET    /api/voice/piper/install         the download, if any.
POST   /api/voice/piper/install         download a voice, checked (size, MD5).
DELETE /api/voice/piper/install         cancel it: nothing is kept.

Choosing the voice stays a setting (AEHUB_TTS_VOICE, PUT /api/settings).
"""

from __future__ import annotations

import asyncio
from typing import Any, Dict, List, Optional, Set

from fastapi import APIRouter, Depends, Path, Query
from pydantic import BaseModel, Field

from app.api.guards import http_errors, require_admin
from app.api.shapes import Shape
from app.core.messages import translate
from app.core.security import Principal, resolve_principal
from app.voice import catalog
from app.voice.engines import tts_config

router = APIRouter(prefix="/api/voice/piper", tags=["voice"])
_ADMIN_ONLY = "Only an admin can download or delete voices."

# The running download's thread, kept so it is not collected.
_tasks: Set["asyncio.Future[None]"] = set()


class PiperVoice(Shape):
    key: str
    name: str
    language: str
    family: str
    language_native: str
    language_english: str
    country: str
    quality: str
    speakers: int
    bytes: int
    installed: bool


class PiperLanguage(Shape):
    family: str
    native: str
    english: str
    voices: int


class PiperCatalog(Shape):
    voices: List[PiperVoice]
    languages: List[PiperLanguage]
    fetched_at: float
    # True: Hugging Face could not be read, this is the copy on disk.
    offline: bool
    error: Optional[str]
    # The voice that speaks the replies now (or is the cloud voice's fallback).
    selected: str


class PiperDownload(Shape):
    state: str
    id: Optional[str] = None
    voice: Optional[str] = None
    total: int = 0
    done: int = 0
    current: Optional[str] = None
    error: Optional[str] = None
    started_at: Optional[float] = None
    finished_at: Optional[float] = None


class DownloadRequest(BaseModel):
    voice: str = Field(min_length=5, max_length=80)


class RemovedVoice(Shape):
    removed: str


def _view(job: Optional[catalog.Job]) -> Dict[str, Any]:
    if job is None:
        return {"state": "idle"}
    view = job.to_dict()
    view["error"] = translate(view["error"])
    return view


def _languages(voices: List[catalog.Voice]) -> List[Dict[str, Any]]:
    found: Dict[str, Dict[str, Any]] = {}
    for voice in voices:
        entry = found.setdefault(
            voice.family,
            {"family": voice.family, "native": voice.language_native, "english": voice.language_english, "voices": 0},
        )
        entry["voices"] += 1
    return sorted(found.values(), key=lambda entry: entry["english"] or entry["family"])


@router.get("/voices", response_model=PiperCatalog)
async def list_voices(
    refresh: bool = Query(False), principal: Principal = Depends(resolve_principal)
) -> Dict[str, Any]:
    require_admin(principal, _ADMIN_ONLY)
    with http_errors(catalog.VoiceDownloadError):
        found = await asyncio.to_thread(catalog.catalog, refresh)
        on_disk = await asyncio.to_thread(catalog.installed)
    voices: List[catalog.Voice] = found["voices"]
    config = tts_config()
    return {
        "voices": [
            {
                "key": voice.key,
                "name": voice.name,
                "language": voice.language,
                "family": voice.family,
                "language_native": voice.language_native,
                "language_english": voice.language_english,
                "country": voice.country,
                "quality": voice.quality,
                "speakers": voice.speakers,
                "bytes": voice.size,
                "installed": voice.key in on_disk,
            }
            for voice in voices
        ],
        "languages": _languages(voices),
        "fetched_at": found["fetched_at"],
        "offline": found["offline"],
        "error": translate(found["error"]),
        "selected": config[1] if config[0] == "piper" else config[-1],
    }


@router.delete("/voices/{name}", response_model=RemovedVoice)
async def remove_voice(
    name: str = Path(max_length=80), principal: Principal = Depends(resolve_principal)
) -> Dict[str, str]:
    require_admin(principal, _ADMIN_ONLY)
    with http_errors(catalog.VoiceDownloadError):
        await asyncio.to_thread(catalog.remove, name, tts_config())
    return {"removed": name}


@router.get("/install", response_model=PiperDownload)
async def download_state(principal: Principal = Depends(resolve_principal)) -> Dict[str, Any]:
    require_admin(principal, _ADMIN_ONLY)
    return _view(catalog.current())


@router.post("/install", response_model=PiperDownload)
async def download(request: DownloadRequest, principal: Principal = Depends(resolve_principal)) -> Dict[str, Any]:
    require_admin(principal, _ADMIN_ONLY)
    with http_errors(catalog.VoiceDownloadError):
        job, voice = await asyncio.to_thread(catalog.start, request.voice.strip())
    task = asyncio.ensure_future(asyncio.to_thread(catalog.run, job, voice))
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)
    return _view(job)


@router.delete("/install", response_model=PiperDownload)
async def cancel_download(principal: Principal = Depends(resolve_principal)) -> Dict[str, Any]:
    require_admin(principal, _ADMIN_ONLY)
    return _view(catalog.cancel())
