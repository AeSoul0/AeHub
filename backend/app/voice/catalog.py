"""
@file backend/app/voice/catalog.py
@description The Piper voice catalogue and its downloads (roadmap point 11,
ADR-111).

- The catalogue is Piper's own voices.json (rhasspy/piper-voices on Hugging
  Face): every voice with its language, quality, speakers, file sizes and
  MD5. It is read at most once a day and kept on disk
  (<models>/piper/voices.json), so the list still shows offline, marked so.
- A download streams the model (.onnx) and its config (.onnx.json) into a
  temporary folder next to the voices. Each file must have the catalogue's
  size and MD5, and the config must be JSON. Only then do both files move into
  place, the config first, so a voice is never half there: a cancelled, cut or
  wrong download leaves nothing behind.
- One download runs at a time (the page and the first use of a voice share
  it). It can be cancelled; the progress is in bytes.
- Only Hugging Face is read, also after a redirect (its file CDN), or the
  address set in AEHUB_PIPER_VOICES_URL (a mirror; the tests' fake server).

PiperTTS (engines.py) downloads a missing voice through install() too.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import shutil
import tempfile
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional
from urllib.parse import urlsplit

import httpx

from app.core.install_progress import InstallProgress
from app.voice.paths import models_dir

logger = logging.getLogger(__name__)

DEFAULT_BASE = "https://huggingface.co/rhasspy/piper-voices/resolve/main"
BASE_SETTING = "AEHUB_PIPER_VOICES_URL"
CATALOG_FILE = "voices.json"
CATALOG_MAX_AGE_SECONDS = 24 * 3600
OFFLINE_RETRY_SECONDS = 300
MAX_CATALOG_BYTES = 8 * 1024 * 1024
# The largest voice in the catalogue is about 140 MB.
MAX_VOICE_BYTES = 400 * 1024 * 1024
CHUNK_BYTES = 256 * 1024
TIMEOUT = httpx.Timeout(30.0, connect=10.0)
# Hugging Face serves large files from its CDN after a redirect.
ALLOWED_SUFFIXES = (".huggingface.co", ".hf.co")
ALLOWED_HOSTS = ("huggingface.co", "hf.co")
DOWNLOAD_PREFIX = ".download-"
# Folders Piper's own downloader leaves when it is stopped half way.
LEFTOVER_PREFIXES = (DOWNLOAD_PREFIX, ".piper-download-")

# The same shape as the AEHUB_TTS_VOICE setting: language_REGION-name-quality.
VOICE_NAME = re.compile(r"[a-z]{2,3}_[A-Z]{2}-\w{1,40}-(x_low|low|medium|high)")
SAFE_SEGMENT = re.compile(r"[\w.\-]{1,80}")
QUALITIES = ("x_low", "low", "medium", "high")


class VoiceDownloadError(RuntimeError):
    """A catalogue or download failure, said to the user as it is."""

    def __init__(self, message: str, status: int = 502) -> None:
        super().__init__(message)
        self.status = status


@dataclass(frozen=True)
class VoiceFile:
    name: str
    path: str
    size: int
    md5: str


@dataclass(frozen=True)
class Voice:
    key: str
    name: str
    language: str
    family: str
    language_native: str
    language_english: str
    country: str
    quality: str
    speakers: int
    model: VoiceFile
    config: VoiceFile
    aliases: tuple[str, ...] = ()

    @property
    def size(self) -> int:
        return self.model.size + self.config.size


# Tests point downloads at a fake transport (httpx.MockTransport).
_transport: Optional[httpx.BaseTransport] = None
_cache: Dict[str, Any] = {}
_cache_lock = threading.Lock()


def set_transport(transport: Optional[httpx.BaseTransport]) -> None:
    """For tests: read through this transport instead of the network."""
    global _transport
    _transport = transport
    forget()


def forget() -> None:
    """Drop the catalogue read in this process (tests; a new source)."""
    with _cache_lock:
        _cache.clear()


def base_url() -> str:
    return (os.getenv(BASE_SETTING, "").strip() or DEFAULT_BASE).rstrip("/")


def voices_dir() -> Path:
    folder = models_dir() / "piper"
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def _host_allowed(host: str) -> bool:
    host = (host or "").lower()
    own = (urlsplit(base_url()).hostname or "").lower()
    return host == own or host in ALLOWED_HOSTS or host.endswith(ALLOWED_SUFFIXES)


def _check_host(request: httpx.Request) -> None:
    if not _host_allowed(request.url.host):
        host = request.url.host
        raise VoiceDownloadError(f"ÆHub reads Piper voices only from Hugging Face, not from {host}.")


def client() -> httpx.Client:
    return httpx.Client(
        timeout=TIMEOUT,
        follow_redirects=True,
        transport=_transport,
        event_hooks={"request": [_check_host]},
        headers={"User-Agent": "AeHub voice catalogue"},
    )


def _refused(response: httpx.Response, what: str) -> VoiceDownloadError:
    if response.status_code == 404:
        return VoiceDownloadError(f"{what} is not on Hugging Face any more (404).", status=404)
    if response.status_code == 429:
        return VoiceDownloadError("Hugging Face asked to slow down (429): try again in a minute.", status=429)
    return VoiceDownloadError(f"Hugging Face answered {response.status_code} for {what}.")


# --- The catalogue ----------------------------------------------------------


def _file(files: Dict[str, Any], suffix: str) -> Optional[VoiceFile]:
    for path, info in files.items():
        if not isinstance(path, str) or not isinstance(info, dict) or not path.endswith(suffix):
            continue
        segments = path.split("/")
        if any(part in {"", ".", ".."} or not SAFE_SEGMENT.fullmatch(part) for part in segments):
            return None
        size, md5 = info.get("size_bytes"), info.get("md5_digest")
        if not isinstance(size, int) or not 0 < size <= MAX_VOICE_BYTES:
            return None
        if not isinstance(md5, str) or not re.fullmatch(r"[0-9a-f]{32}", md5):
            return None
        return VoiceFile(name=segments[-1], path=path, size=size, md5=md5)
    return None


def parse(document: Any) -> List[Voice]:
    """The usable voices of a voices.json: anything odd is left out."""
    voices: List[Voice] = []
    if not isinstance(document, dict):
        return voices
    for key, entry in document.items():
        if not isinstance(key, str) or not VOICE_NAME.fullmatch(key) or not isinstance(entry, dict):
            continue
        files = entry.get("files")
        language = entry.get("language")
        if not isinstance(files, dict) or not isinstance(language, dict):
            continue
        model = _file(files, ".onnx")
        config = _file(files, ".onnx.json")
        if model is None or config is None or model.name != f"{key}.onnx" or config.name != f"{key}.onnx.json":
            continue
        aliases = entry.get("aliases")
        voices.append(
            Voice(
                key=key,
                name=str(entry.get("name") or key.split("-")[1]),
                language=str(language.get("code") or key.split("-")[0]),
                family=str(language.get("family") or key.split("_")[0]),
                language_native=str(language.get("name_native") or ""),
                language_english=str(language.get("name_english") or ""),
                country=str(language.get("country_english") or ""),
                quality=str(entry.get("quality") or key.rsplit("-", 1)[1]),
                speakers=max(1, int(entry.get("num_speakers") or 1)),
                model=model,
                config=config,
                aliases=tuple(alias for alias in aliases if isinstance(alias, str))
                if isinstance(aliases, list)
                else (),
            )
        )
    voices.sort(key=lambda voice: (voice.language, voice.name, QUALITIES.index(voice.quality)))
    return voices


def _download_catalog() -> bytes:
    url = f"{base_url()}/{CATALOG_FILE}?download=true"
    with client() as http, http.stream("GET", url) as response:
        if response.status_code != 200:
            raise _refused(response, CATALOG_FILE)
        body = bytearray()
        for chunk in response.iter_bytes(CHUNK_BYTES):
            body.extend(chunk)
            if len(body) > MAX_CATALOG_BYTES:
                raise VoiceDownloadError("The voice catalogue is larger than expected: not read.")
    return bytes(body)


def catalog(refresh: bool = False) -> Dict[str, Any]:
    """
    {"voices", "fetched_at", "offline", "error"}: read from Hugging Face at
    most once a day; offline, the copy on disk, with the reason it is old.
    """
    with _cache_lock:
        cached: Optional[Dict[str, Any]] = _cache.get("catalog")
        now = time.time()
        if cached and not refresh:
            # Offline, Hugging Face is tried again after a few minutes.
            fresh = now - cached["checked_at"] < OFFLINE_RETRY_SECONDS
            if fresh if cached["offline"] else now - cached["fetched_at"] < CATALOG_MAX_AGE_SECONDS:
                return cached
        copy = voices_dir() / CATALOG_FILE
        try:
            body = _download_catalog()
            voices = parse(json.loads(body))
            if not voices:
                raise VoiceDownloadError("The voice catalogue has no voice ÆHub can use.")
            _write_atomic(copy, body)
            result: Dict[str, Any] = {"voices": voices, "fetched_at": now, "offline": False, "error": None}
        except (httpx.HTTPError, VoiceDownloadError, ValueError) as exc:
            reason = str(
                exc if isinstance(exc, VoiceDownloadError) else VoiceDownloadError("Hugging Face cannot be reached.")
            )
            logger.info("Piper catalogue not read: %s", exc)
            if cached:
                result = {**cached, "offline": True, "error": reason}
            elif copy.is_file():
                try:
                    voices = parse(json.loads(copy.read_bytes()))
                except (OSError, ValueError):
                    voices = []
                if not voices:
                    raise VoiceDownloadError(reason) from exc
                result = {"voices": voices, "fetched_at": copy.stat().st_mtime, "offline": True, "error": reason}
            else:
                raise VoiceDownloadError(reason) from exc
        result["checked_at"] = now
        _cache["catalog"] = result
        return result


def find(name: str, voices: List[Voice]) -> Optional[Voice]:
    """The voice by its name, or by an old name it was renamed from."""
    for voice in voices:
        if voice.key == name:
            return voice
    for voice in voices:
        if name in voice.aliases:
            return voice
    return None


# --- On disk ----------------------------------------------------------------


def _write_atomic(path: Path, body: bytes) -> None:
    handle, temp = tempfile.mkstemp(prefix=DOWNLOAD_PREFIX, dir=path.parent)
    try:
        with os.fdopen(handle, "wb") as out:
            out.write(body)
        os.replace(temp, path)
    except BaseException:
        Path(temp).unlink(missing_ok=True)
        raise


def installed(folder: Optional[Path] = None) -> Dict[str, int]:
    """Voices on disk with both files, name -> bytes."""
    folder = folder or voices_dir()
    found: Dict[str, int] = {}
    for model in folder.glob("*.onnx"):
        config = model.with_name(model.name + ".json")
        if model.is_file() and config.is_file() and model.stat().st_size > 0 and config.stat().st_size > 0:
            found[model.stem] = model.stat().st_size + config.stat().st_size
    return found


def clean_leftovers(folder: Optional[Path] = None) -> int:
    """Remove the temporary folders of downloads that did not finish."""
    folder = folder or voices_dir()
    removed = 0
    for path in folder.iterdir():
        if path.name.startswith(LEFTOVER_PREFIXES) and not _job_running():
            if path.is_dir():
                shutil.rmtree(path, ignore_errors=True)
            else:
                path.unlink(missing_ok=True)
            removed += 1
    return removed


def remove(name: str, in_use: Iterable[str] = ()) -> None:
    """Delete a voice's two files; refuses the voices the replies use."""
    if not VOICE_NAME.fullmatch(name):
        raise VoiceDownloadError(f"{name} is not a Piper voice name.", status=400)
    if name in set(in_use):
        raise VoiceDownloadError("This voice speaks the replies: choose and save another one first.", status=409)
    folder = voices_dir()
    model, config = folder / f"{name}.onnx", folder / f"{name}.onnx.json"
    if not model.exists() and not config.exists():
        raise VoiceDownloadError(f"{name} is not installed.", status=404)
    model.unlink(missing_ok=True)
    config.unlink(missing_ok=True)


# --- The download -----------------------------------------------------------


@dataclass
class Job(InstallProgress):
    voice: str
    total: int
    stop: threading.Event = field(default_factory=threading.Event)

    def to_dict(self) -> Dict[str, Any]:
        return {**super().to_dict(), "voice": self.voice, "total": self.total}


class Cancelled(Exception):
    pass


_job: Optional[Job] = None
_job_lock = threading.Lock()


def current() -> Optional[Job]:
    return _job


def _job_running() -> bool:
    return _job is not None and _job.state == "running"


def _fetch(http: httpx.Client, voice: Voice, item: VoiceFile, target: Path, job: Job) -> None:
    with _job_lock:
        if job.stop.is_set():
            raise Cancelled()
        job.current = item.name
    digest = hashlib.md5(usedforsecurity=False)
    size = 0
    with http.stream("GET", f"{base_url()}/{item.path}?download=true") as response:
        if response.status_code != 200:
            raise _refused(response, voice.key)
        with open(target, "wb") as out:
            for chunk in response.iter_bytes(CHUNK_BYTES):
                if job.stop.is_set():
                    raise Cancelled()
                size += len(chunk)
                if size > item.size:
                    raise VoiceDownloadError(f"{item.name} is larger than the catalogue says: not kept.")
                digest.update(chunk)
                out.write(chunk)
                with _job_lock:
                    if not job.stop.is_set():
                        job.done += len(chunk)
    if size != item.size:
        got, expected = size, item.size
        raise VoiceDownloadError(f"{item.name} arrived cut short ({got} of {expected} bytes): not kept.")
    if digest.hexdigest() != item.md5:
        raise VoiceDownloadError(f"{item.name} does not match the catalogue (MD5): not kept.")


def _install_files(voice: Voice, temp: Path, folder: Path) -> None:
    """Publish the model last. Restore the previous config if either move fails."""
    config = folder / voice.config.name
    backup = temp / "previous.json"
    if config.exists():
        shutil.copy2(config, backup, follow_symlinks=False)
    os.replace(temp / voice.config.name, config)
    try:
        os.replace(temp / voice.model.name, folder / voice.model.name)
    except OSError:
        if backup.exists():
            os.replace(backup, config)
        else:
            config.unlink(missing_ok=True)
        raise


def _download(voice: Voice, job: Job) -> None:
    folder = voices_dir()
    temp = Path(tempfile.mkdtemp(prefix=DOWNLOAD_PREFIX, dir=folder))
    try:
        with client() as http:
            for item in (voice.model, voice.config):
                _fetch(http, voice, item, temp / item.name, job)
        try:
            json.loads((temp / voice.config.name).read_text(encoding="utf-8"))
        except (UnicodeDecodeError, ValueError) as exc:
            name = voice.config.name
            raise VoiceDownloadError(f"{name} is not valid JSON: not kept.") from exc
        # Serialize just the decision with cancel(), never the disk I/O.
        with _job_lock:
            if job.stop.is_set():
                raise Cancelled()
            job.saving = True
        _install_files(voice, temp, folder)
    finally:
        shutil.rmtree(temp, ignore_errors=True)


def run(job: Job, voice: Voice) -> None:
    """Download a voice for this job (in a worker thread); never raises."""
    if job.stop.is_set():
        return
    try:
        _download(voice, job)
        job.finish("done")
    except Exception as exc:  # noqa: BLE001 - every failure ends the job, said
        with _job_lock:
            if job.stop.is_set() or isinstance(exc, Cancelled):
                job.finish("cancelled")
            else:
                _fail(job, exc)


def _fail(job: Job, exc: Exception) -> None:
    if isinstance(exc, VoiceDownloadError):
        reason = str(exc)
    elif isinstance(exc, httpx.HTTPError):
        reason = str(VoiceDownloadError("Hugging Face cannot be reached."))
    elif isinstance(exc, OSError):
        detail = exc.strerror or str(exc)
        reason = str(VoiceDownloadError(f"The voice could not be written to disk: {detail}"))
    else:
        logger.exception("Piper voice download failed", exc_info=exc)
        reason = f"{type(exc).__name__}: {exc}"[:300]
    job.finish("failed", reason)


def start(name: str) -> tuple[Job, Voice]:
    """A new download job for a voice of the catalogue; one at a time."""
    global _job
    voice = find(name, catalog()["voices"])
    if voice is None:
        raise VoiceDownloadError(f"{name} is not in the Piper catalogue.", status=404)
    with _job_lock:
        if _job_running():
            raise VoiceDownloadError("Another voice is downloading: wait for it or cancel it.", status=409)
        clean_leftovers()
        _job = Job(voice=voice.key, total=voice.size)
        return _job, voice


def cancel() -> Optional[Job]:
    with _job_lock:
        job = _job
        if job is not None and job.cancel():
            job.stop.set()
        return job


def install(name: str) -> str:
    """
    For the first use of a voice (PiperTTS): download it, checked, and
    return its current name (a renamed voice comes under its new name).
    Waits for a download already running (it may be this voice).
    """
    running = _job
    while running is not None and running.state == "running":
        time.sleep(0.2)
    if name in installed():
        return name
    job, voice = start(name)
    run(job, voice)
    if job.state != "done":
        raise VoiceDownloadError(job.error or f"{voice.key} was not downloaded.")
    return voice.key


__all__ = [
    "BASE_SETTING",
    "DEFAULT_BASE",
    "Job",
    "Voice",
    "VoiceDownloadError",
    "cancel",
    "catalog",
    "clean_leftovers",
    "current",
    "find",
    "install",
    "installed",
    "parse",
    "remove",
    "run",
    "set_transport",
    "start",
]
