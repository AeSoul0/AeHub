"""
@file tests/support/voice_test_data.py
@description Isolated voice settings, API client and speech provider doubles.
"""

from __future__ import annotations

from typing import Any, List, Tuple

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.core.runtime_config import replace_stored
from app.core.security import Principal, resolve_principal
from app.domain.models.identity import RoleEnum
from app.voice import engines


def local_voice(monkeypatch, tmp_path, *settings: str):
    """Clear only the provider settings under test and restore the engine cache on exit."""
    for name in settings:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("AEHUB_VOICE", "local")
    monkeypatch.setenv("AEHUB_VOICE_MODELS_DIR", str(tmp_path / "voice"))
    monkeypatch.setattr(engines, "missing_packages", lambda: [])
    replace_stored({})
    engines.set_engines()
    try:
        yield
    finally:
        replace_stored({})
        engines.set_engines()


def voice_client() -> TestClient:
    from app.api import voice as voice_api

    admin = Principal(id="admin-owner", role=RoleEnum.ADMIN, workspace_id="workspace-1")
    app = FastAPI()
    app.include_router(voice_api.router)
    app.dependency_overrides[resolve_principal] = lambda: admin
    return TestClient(app)


class FakeTTS:
    def __init__(self, *, audio: bytes = b"RIFF-local", fail: bool = False) -> None:
        self.audio = audio
        self.fail = fail
        self.spoken: List[str] = []

    def synthesize(self, text: str) -> Tuple[bytes, str]:
        if self.fail:
            raise RuntimeError("model file is corrupt")
        self.spoken.append(text)
        return self.audio, "audio/wav"


class FakeResponse:
    def __init__(self, status_code: int, content: bytes = b"", body: Any = None) -> None:
        self.status_code = status_code
        self.content = content
        self.reason_phrase = "Unauthorized" if status_code == 401 else "OK"
        self._body = body

    def json(self) -> Any:
        if self._body is None:
            raise ValueError("no json")
        return self._body


def capture_speech_requests(monkeypatch, key_name: str, key: str):
    calls = []

    def post(url, **kwargs):
        calls.append({"url": url, **kwargs})
        return FakeResponse(200, b"ID3-mp3")

    monkeypatch.setattr("httpx.post", post)
    monkeypatch.setenv(key_name, key)
    return calls


def assert_local_fallback(monkeypatch, tts, local: FakeTTS, key_name: str, key: str, refusal: dict):
    """Only the short request with a key reaches the provider. All three are spoken locally."""
    posted = []

    def post(url, **kwargs):
        posted.append(kwargs["json"]["text"])
        return FakeResponse(401, body=refusal)

    monkeypatch.setattr("httpx.post", post)
    assert tts.synthesize("uno") == (b"RIFF-local", "audio/wav")
    assert posted == []

    monkeypatch.setenv(key_name, key)
    assert tts.synthesize("due") == (b"RIFF-local", "audio/wav")
    assert posted == ["due"]

    long_reply = "x" * (engines.MAX_CLOUD_CHARS + 1)
    assert tts.synthesize(long_reply) == (b"RIFF-local", "audio/wav")
    assert posted == ["due"]
    assert local.spoken == ["uno", "due", long_reply]
