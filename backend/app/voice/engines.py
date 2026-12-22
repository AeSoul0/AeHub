"""
@file backend/app/voice/engines.py
@description The speech engines (ADR-021, ADR-024).

- SpeechToText: faster-whisper, model AEHUB_STT_MODEL ("base"), language
  AEHUB_STT_LANGUAGE ("it", "auto" to detect), int8 on CPU, voice-activity
  filter on.
- TextToSpeech, chosen by AEHUB_TTS_ENGINE:
  - "piper" (default): voice AEHUB_TTS_VOICE ("it_IT-paola-medium"), WAV out,
    on this machine;
  - "elevenlabs" (optional, ADR-024): voice AEHUB_ELEVENLABS_VOICE, model
    AEHUB_ELEVENLABS_MODEL, key ELEVENLABS_API_KEY; the reply text leaves the
    machine;
  - "spacexai" (optional, ADR-038): SpaceXAI (xAI) TTS, voice
    AEHUB_SPACEXAI_VOICE (eve or altair), language AEHUB_SPACEXAI_LANGUAGE
    (it, en, fr: always a code), key XAI_API_KEY; the reply text leaves the
    machine.
  Piper speaks whenever a cloud voice cannot.

The settings are read on every use (Control Plane, app.core.runtime_config):
a changed model or voice applies to the next sentence. Models are downloaded
on first use into AEHUB_VOICE_MODELS_DIR (default ~/.cache/aehub/voice).
AEHUB_VOICE=off turns voice off. Tests replace the engines with set_engines().
"""

from __future__ import annotations

import gc
import importlib.util
import io
import logging
import os
import re
import threading
import time
import wave
from pathlib import Path
from typing import TYPE_CHECKING, Any, Dict, List, Literal, Optional, Protocol, Tuple, Union, overload

from app.core.runtime_config import config_value
from app.core.runtime_config import voice_enabled as voice_enabled
from app.voice.paths import models_dir

if TYPE_CHECKING:
    import httpx
    from piper import PiperVoice


logger = logging.getLogger(__name__)

DEFAULT_STT_MODEL = "base"
DEFAULT_STT_LANGUAGE = "it"
DEFAULT_TTS_VOICE = "it_IT-paola-medium"
DEFAULT_ELEVENLABS_MODEL = "eleven_flash_v2_5"
# Minutes without use after which the voice models leave memory (F9).
DEFAULT_IDLE_MINUTES = 15
WAV_MIME = "audio/wav"
MP3_MIME = "audio/mpeg"

ELEVENLABS_API = "https://api.elevenlabs.io"
SPACEXAI_TTS_URL = "https://api.x.ai/v1/tts"
DEFAULT_SPACEXAI_VOICE = "eve"
DEFAULT_SPACEXAI_LANGUAGE = "it"
SPACEXAI_VOICES = ("eve", "altair")
SPACEXAI_LANGUAGES = ("it", "en", "fr")
# Pay per use, no subscription: what one character costs (ADR-038).
SPACEXAI_USD_PER_MILLION_CHARS = 15.0
CLOUD_TIMEOUT_SECONDS = 20.0
# Longer replies are spoken by Piper: cost is per character, and a long
# reply is better read than listened to.
MAX_CLOUD_CHARS = 2500


class VoiceUnavailable(RuntimeError):
    pass


class SpeechToText(Protocol):
    def transcribe(self, audio: bytes) -> str: ...


class TextToSpeech(Protocol):
    def synthesize(self, text: str) -> Tuple[bytes, str]: ...


def idle_seconds_limit() -> float:
    """
    After how long without use the voice models are let go (F9); 0: never.
    """
    try:
        minutes = float(config_value("AEHUB_VOICE_IDLE_MINUTES", str(DEFAULT_IDLE_MINUTES)) or DEFAULT_IDLE_MINUTES)
    except ValueError:
        minutes = DEFAULT_IDLE_MINUTES
    return max(0.0, minutes) * 60


def missing_packages() -> List[str]:
    """
    The engine packages that are not installed (none in a full install).
    """
    return [
        package
        for module, package in (("faster_whisper", "faster-whisper"), ("piper", "piper-tts"))
        if importlib.util.find_spec(module) is None
    ]


def stt_config() -> Tuple[str, Optional[str]]:
    """
    (model, language) as set now; language None means "detect it".
    """
    model = config_value("AEHUB_STT_MODEL", DEFAULT_STT_MODEL) or DEFAULT_STT_MODEL
    language = config_value("AEHUB_STT_LANGUAGE", DEFAULT_STT_LANGUAGE) or ""
    return model, (None if language in {"", "auto"} else language)


def tts_config() -> Tuple[str, ...]:
    """
    The engine and its voice as set now: ("piper", voice),
    ("elevenlabs", voice_id, model, piper voice for the fallback) or
    ("spacexai", voice, language, piper voice for the fallback).
    """
    piper_voice = config_value("AEHUB_TTS_VOICE", DEFAULT_TTS_VOICE) or DEFAULT_TTS_VOICE

    if config_value("AEHUB_TTS_ENGINE", "piper") == "elevenlabs":
        return (
            "elevenlabs",
            config_value("AEHUB_ELEVENLABS_VOICE", "") or "",
            config_value("AEHUB_ELEVENLABS_MODEL", DEFAULT_ELEVENLABS_MODEL) or DEFAULT_ELEVENLABS_MODEL,
            piper_voice,
        )

    if config_value("AEHUB_TTS_ENGINE", "piper") == "spacexai":
        voice = config_value("AEHUB_SPACEXAI_VOICE", DEFAULT_SPACEXAI_VOICE) or DEFAULT_SPACEXAI_VOICE
        language = config_value("AEHUB_SPACEXAI_LANGUAGE", DEFAULT_SPACEXAI_LANGUAGE) or DEFAULT_SPACEXAI_LANGUAGE
        return (
            "spacexai",
            voice if voice in SPACEXAI_VOICES else DEFAULT_SPACEXAI_VOICE,
            language if language in SPACEXAI_LANGUAGES else DEFAULT_SPACEXAI_LANGUAGE,
            piper_voice,
        )

    return ("piper", piper_voice)


class WhisperSTT:
    def __init__(self, model_name: str = DEFAULT_STT_MODEL, language: Optional[str] = DEFAULT_STT_LANGUAGE) -> None:
        self.model_name = model_name
        self.language = language
        self.config = (model_name, language)
        # faster-whisper ships no types.
        self._model: Any = None
        self._lock = threading.Lock()

    def _load(self) -> Any:
        with self._lock:
            if self._model is None:
                from faster_whisper import WhisperModel

                self._model = WhisperModel(
                    self.model_name, device="cpu", compute_type="int8", download_root=str(models_dir() / "whisper")
                )
        return self._model

    def transcribe(self, audio: bytes) -> str:
        # Any container the browser records (webm/opus, ogg, wav): faster-whisper
        # decodes it with PyAV, no system ffmpeg needed.
        segments, _info = self._load().transcribe(io.BytesIO(audio), language=self.language, vad_filter=True)
        return " ".join(segment.text.strip() for segment in segments).strip()


def _ascii_path(path: Path) -> Path:
    """
    espeak-ng (inside Piper) cannot open a folder whose path is not ASCII,
    e.g. under C:\\Users\\Renée or C:\\ÆHub. On Windows the 8.3 short name is
    ASCII; failing that, a copy goes into the models folder.
    """
    if str(path).isascii():
        return path

    if os.name == "nt":
        import ctypes

        buffer = ctypes.create_unicode_buffer(32768)
        # windll exists only on Windows (the type stubs of Linux lack it).
        kernel32 = getattr(ctypes, "windll").kernel32  # noqa: B009 - windll is not in the Linux stubs
        if kernel32.GetShortPathNameW(str(path), buffer, len(buffer)) and buffer.value.isascii():
            return Path(buffer.value)

    copy = models_dir() / "espeak-ng-data"
    if not copy.is_dir():
        import shutil

        shutil.copytree(path, copy)
    return copy


class PiperTTS:
    def __init__(self, voice_name: str = DEFAULT_TTS_VOICE) -> None:
        self.voice_name = voice_name
        self.config: Tuple[str, ...] = ("piper", voice_name)
        self._voice: Optional[PiperVoice] = None
        self._lock = threading.Lock()

    def _load(self) -> PiperVoice:
        with self._lock:
            if self._voice is None:
                from piper import PiperVoice
                from piper.phonemize_espeak import ESPEAK_DATA_DIR

                from app.voice import catalog

                folder = catalog.voices_dir()
                name = self.voice_name
                if name not in catalog.installed(folder):
                    # Checked against the catalogue's size and MD5 (ADR-111);
                    # a renamed voice comes under its new name.
                    try:
                        name = catalog.install(name)
                    except catalog.VoiceDownloadError as exc:
                        raise VoiceUnavailable(f"The Piper voice {name} could not be downloaded: {exc}") from exc
                model = folder / f"{name}.onnx"

                self._voice = PiperVoice.load(model, espeak_data_dir=_ascii_path(Path(ESPEAK_DATA_DIR)))
            voice = self._voice
        return voice

    def synthesize(self, text: str) -> Tuple[bytes, str]:
        # Loaded first: an error while loading (a voice that cannot be
        # downloaded) is reported as itself, not hidden behind the empty
        # WAV's "# channels not specified".
        voice = self._load()
        buffer = io.BytesIO()

        with wave.open(buffer, "wb") as wav_file:
            voice.synthesize_wav(text, wav_file)

        return buffer.getvalue(), WAV_MIME


class ElevenLabsTTS:
    """
    The optional cloud voice (ADR-024): the reply text goes to ElevenLabs,
    MP3 comes back. Without a key or a voice, on any failure and for a reply
    longer than MAX_CLOUD_CHARS, Piper speaks instead, so a reply is never
    silent because of the cloud.
    """

    def __init__(self, voice_id: str, model: str, fallback: TextToSpeech) -> None:
        self.voice_id = voice_id
        self.model = model
        self.fallback = fallback
        self.config: Tuple[str, ...] = ("elevenlabs", voice_id, model, getattr(fallback, "voice_name", ""))

    def synthesize_cloud(self, text: str) -> Tuple[bytes, str]:
        """
        ElevenLabs only, errors raised (the Settings preview shows them).
        """
        key = (os.getenv("ELEVENLABS_API_KEY") or "").strip()

        if not key:
            raise VoiceUnavailable("ELEVENLABS_API_KEY is not set.")

        if not self.voice_id:
            raise VoiceUnavailable("No ElevenLabs voice is selected.")

        if len(text) > MAX_CLOUD_CHARS:
            raise VoiceUnavailable(f"Replies longer than {MAX_CLOUD_CHARS} characters are spoken by Piper.")

        import httpx

        response = httpx.post(
            f"{ELEVENLABS_API}/v1/text-to-speech/{self.voice_id}",
            params={"output_format": "mp3_44100_128"},
            headers={"xi-api-key": key, "accept": MP3_MIME},
            json={"text": text, "model_id": self.model},
            timeout=CLOUD_TIMEOUT_SECONDS,
        )

        if response.status_code != 200:
            raise VoiceUnavailable(f"ElevenLabs answered {response.status_code}: {_cloud_error(response)}")

        return response.content, MP3_MIME

    def synthesize(self, text: str) -> Tuple[bytes, str]:
        try:
            return self.synthesize_cloud(text)
        except Exception as exc:  # noqa: BLE001 - any cloud error falls back to Piper, logged
            logger.warning("ElevenLabs voice unavailable, Piper speaks instead: %s", exc)
            return self.fallback.synthesize(text)


class SpaceXAITTS:
    """
    SpaceXAI (xAI) text to speech (ADR-038): the reply text goes to
    api.x.ai with the voice and an explicit language code, MP3 comes back.
    Without a key, on any failure and for a reply longer than
    MAX_CLOUD_CHARS, Piper speaks instead.
    """

    def __init__(self, voice: str, language: str, fallback: TextToSpeech) -> None:
        self.voice = voice
        self.language = language
        self.fallback = fallback
        self.config: Tuple[str, ...] = ("spacexai", voice, language, getattr(fallback, "voice_name", ""))

    def synthesize_cloud(self, text: str) -> Tuple[bytes, str]:
        """
        SpaceXAI only, errors raised (the Settings preview shows them).
        """
        key = (os.getenv("XAI_API_KEY") or "").strip()

        if not key:
            raise VoiceUnavailable("XAI_API_KEY is not set.")

        if len(text) > MAX_CLOUD_CHARS:
            raise VoiceUnavailable(f"Replies longer than {MAX_CLOUD_CHARS} characters are spoken by Piper.")

        import httpx

        response = httpx.post(
            SPACEXAI_TTS_URL,
            headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
            json={
                "text": text,
                "voice_id": self.voice,
                "language": self.language,
                "output_format": {"codec": "mp3", "sample_rate": 24000, "bit_rate": 128000},
            },
            timeout=CLOUD_TIMEOUT_SECONDS,
        )

        if response.status_code != 200:
            raise VoiceUnavailable(f"SpaceXAI answered {response.status_code}: {_spacexai_error(response)}")

        if not response.content:
            raise VoiceUnavailable("SpaceXAI answered without audio.")

        logger.info(
            "SpaceXAI voice: %d characters, about %.4f $",
            len(text),
            len(text) * SPACEXAI_USD_PER_MILLION_CHARS / 1_000_000,
        )
        return response.content, MP3_MIME

    def synthesize(self, text: str) -> Tuple[bytes, str]:
        try:
            return self.synthesize_cloud(text)
        except Exception as exc:  # noqa: BLE001 - any cloud error falls back to Piper, logged
            logger.warning("SpaceXAI voice unavailable, Piper speaks instead: %s", exc)
            return self.fallback.synthesize(text)


def _spacexai_error(response: httpx.Response) -> str:
    """
    The API's own message ({"error": ...} or {"detail": ...}), short.
    """
    try:
        body = response.json()
    except ValueError:  # not JSON
        body = None

    detail = None
    if isinstance(body, dict):
        detail = body.get("error") or body.get("detail") or body.get("message")
        if isinstance(detail, dict):
            detail = detail.get("message") or detail.get("code")

    return str(detail or response.reason_phrase or "error")[:200]


def _cloud_error(response: httpx.Response) -> str:
    """
    ElevenLabs' own message ({"detail": {"message": ...}}), short.
    """
    try:
        detail = response.json().get("detail")
    except (ValueError, AttributeError):  # not JSON, or not an object
        detail = None

    if isinstance(detail, dict):
        detail = detail.get("message") or detail.get("status")

    return str(detail or response.reason_phrase or "error")[:200]


def elevenlabs_voices() -> List[Dict[str, str]]:
    """
    The voices of the ElevenLabs account (id, name, a few labels), for the
    Settings page. Raises VoiceUnavailable without a key or on an error.
    """
    key = (os.getenv("ELEVENLABS_API_KEY") or "").strip()

    if not key:
        raise VoiceUnavailable("ELEVENLABS_API_KEY is not set.")

    import httpx

    response = httpx.get(
        f"{ELEVENLABS_API}/v2/voices",
        params={"page_size": 100, "include_total_count": "false"},
        headers={"xi-api-key": key},
        timeout=CLOUD_TIMEOUT_SECONDS,
    )

    if response.status_code != 200:
        raise VoiceUnavailable(f"ElevenLabs answered {response.status_code}: {_cloud_error(response)}")

    voices = []
    listed = response.json().get("voices") or []

    # The language of each voice, for the notice of the interface (ADR-034).
    from app.voice.languages import remember_elevenlabs_languages

    remember_elevenlabs_languages(listed)

    for voice in listed:
        voice_id = str(voice.get("voice_id") or "")

        if not re.fullmatch(r"[A-Za-z0-9]{8,64}", voice_id):
            continue

        labels = voice.get("labels") if isinstance(voice.get("labels"), dict) else {}
        voices.append(
            {
                "id": voice_id,
                "name": str(voice.get("name") or voice_id)[:80],
                "labels": ", ".join(
                    str(labels[key])[:30] for key in ("gender", "accent", "language", "use_case") if labels.get(key)
                ),
            }
        )

    return voices


def _folder_bytes(folder: Path) -> int:
    return sum(path.stat().st_size for path in folder.rglob("*") if path.is_file())


def downloaded_models() -> Dict[str, List[Dict[str, object]]]:
    """
    Speech models already on disk: Whisper models (Hugging Face cache layout
    "models--<owner>--faster-whisper-<name>") and Piper voices (<name>.onnx).
    """
    root = models_dir()
    whisper = []
    piper = []

    whisper_dir = root / "whisper"
    if whisper_dir.is_dir():
        for folder in sorted(whisper_dir.glob("models--*--faster-whisper-*")):
            if folder.is_dir():
                whisper.append({"name": folder.name.split("faster-whisper-", 1)[1], "bytes": _folder_bytes(folder)})

    piper_dir = root / "piper"
    if piper_dir.is_dir():
        from app.voice.catalog import installed

        # Only whole voices: a model without its config cannot speak.
        for name, size in sorted(installed(piper_dir).items()):
            piper.append({"name": name, "bytes": size})

    return {"whisper": whisper, "piper": piper}


# Engines in use, rebuilt when their settings change; overrides set by tests.
_Engine = Union[WhisperSTT, PiperTTS, ElevenLabsTTS, SpaceXAITTS]
_engines: Dict[str, _Engine] = {}
_overrides: Dict[str, Union[SpeechToText, TextToSpeech, None]] = {}
_engines_lock = threading.Lock()
# When each engine was last asked for (time.monotonic()).
_last_used: Dict[str, float] = {}


def set_engines(stt: Optional[SpeechToText] = None, tts: Optional[TextToSpeech] = None) -> None:
    """
    Replace the engines (tests); None restores the local ones on next use.
    """
    with _engines_lock:
        _overrides["stt"] = stt
        _overrides["tts"] = tts
        _engines.clear()


def _build(kind: str, config: Tuple[Any, ...]) -> _Engine:
    if kind == "stt":
        return WhisperSTT(*config)

    if config[0] == "elevenlabs":
        _name, voice_id, model, piper_voice = config
        return ElevenLabsTTS(voice_id, model, fallback=PiperTTS(piper_voice))

    if config[0] == "spacexai":
        _name, voice, language, piper_voice = config
        return SpaceXAITTS(voice, language, fallback=PiperTTS(piper_voice))

    return PiperTTS(config[1])


@overload
def _engine(kind: Literal["stt"]) -> SpeechToText: ...
@overload
def _engine(kind: Literal["tts"]) -> TextToSpeech: ...
def _engine(kind: str) -> Union[SpeechToText, TextToSpeech]:
    if not voice_enabled():
        raise VoiceUnavailable("Voice is off (AEHUB_VOICE=off).")

    with _engines_lock:
        override = _overrides.get(kind)

        if override is not None:
            return override

        # Read on every use: a model or voice changed in Settings applies to
        # the next sentence, and the old one is let go.
        config = stt_config() if kind == "stt" else tts_config()
        engine = _engines.get(kind)

        if engine is None or engine.config != config:
            missing = missing_packages()
            if missing:
                raise VoiceUnavailable(f"Voice needs {', '.join(missing)}: pip install {' '.join(missing)}")

            engine = _build(kind, config)
            _engines[kind] = engine

        _last_used[kind] = time.monotonic()

    return engine


def _model_loaded(engine: object) -> bool:
    if isinstance(engine, WhisperSTT):
        return engine._model is not None
    if isinstance(engine, PiperTTS):
        return engine._voice is not None
    if isinstance(engine, (ElevenLabsTTS, SpaceXAITTS)):
        return _model_loaded(engine.fallback)
    return False


def loaded_engines(now: Optional[float] = None) -> List[Dict[str, object]]:
    """
    The voice models in memory now, and how long each has been unused.
    """
    now = time.monotonic() if now is None else now

    with _engines_lock:
        return [
            {"kind": kind, "config": list(engine.config), "idle_seconds": round(now - _last_used.get(kind, now), 1)}
            for kind, engine in sorted(_engines.items())
            if _model_loaded(engine)
        ]


def release_idle_engines(now: Optional[float] = None) -> List[str]:
    """
    Let go of the engines unused for longer than AEHUB_VOICE_IDLE_MINUTES
    (F9): their models leave memory and load again with the next sentence.
    A sentence in progress keeps its engine until it ends.
    """
    limit = idle_seconds_limit()

    if limit <= 0:
        return []

    now = time.monotonic() if now is None else now

    with _engines_lock:
        idle = [kind for kind in _engines if now - _last_used.get(kind, now) >= limit]
        for kind in idle:
            _engines.pop(kind, None)
            _last_used.pop(kind, None)

    if idle:
        gc.collect()

    return idle


def speech_to_text() -> SpeechToText:
    return _engine("stt")


def text_to_speech() -> TextToSpeech:
    return _engine("tts")


__all__ = [
    "ElevenLabsTTS",
    "MAX_CLOUD_CHARS",
    "PiperTTS",
    "SpeechToText",
    "TextToSpeech",
    "VoiceUnavailable",
    "WAV_MIME",
    "WhisperSTT",
    "downloaded_models",
    "elevenlabs_voices",
    "loaded_engines",
    "release_idle_engines",
    "missing_packages",
    "models_dir",
    "set_engines",
    "speech_to_text",
    "stt_config",
    "text_to_speech",
    "tts_config",
    "voice_enabled",
]
