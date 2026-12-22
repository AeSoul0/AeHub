"""
@file tests/agent_engine/test_voice_catalog.py
@description The Piper voice browser (roadmap point 11, ADR-111): the
catalogue read once a day and kept offline, downloads checked against the
catalogue's size and MD5, nothing half written after a failure or a cancel,
the voice in use never deleted, the routes admin only. A fake Hugging Face
on httpx.MockTransport stands in for the network.
"""

from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path
from typing import Any, Callable, Dict, Iterator, List, Optional

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api import voice_catalog as catalog_api
from app.core.messages import translate
from app.core.runtime_config import replace_stored
from app.core.security import Principal, resolve_principal
from app.core.settings_service import _check_value
from app.domain.models.identity import RoleEnum
from app.voice import catalog, engines

ADMIN = Principal(id="owner", role=RoleEnum.ADMIN, workspace_id="desk")
GUEST = Principal(id="guest", role=RoleEnum.USER, workspace_id="desk")

MODEL = b"onnx-model-bytes " * 40_000  # about 680 KB: several chunks
CONFIG = json.dumps({"audio": {"sample_rate": 22050}}).encode()


def _entry(key: str, model: bytes = MODEL, config: bytes = CONFIG, **extra: Any) -> Dict[str, Any]:
    code, name, quality = key.split("-")
    family = code.split("_")[0]
    folder = f"{family}/{code}/{name}/{quality}"
    return {
        "key": key,
        "name": name,
        "language": {
            "code": code,
            "family": family,
            "region": code.split("_")[1],
            "name_native": {"it": "Italiano", "en": "English"}.get(family, family),
            "name_english": {"it": "Italian", "en": "English"}.get(family, family),
            "country_english": "Somewhere",
        },
        "quality": quality,
        "num_speakers": 1,
        "files": {
            f"{folder}/{key}.onnx": {"size_bytes": len(model), "md5_digest": hashlib.md5(model).hexdigest()},
            f"{folder}/{key}.onnx.json": {"size_bytes": len(config), "md5_digest": hashlib.md5(config).hexdigest()},
            f"{folder}/MODEL_CARD": {"size_bytes": 3, "md5_digest": "0" * 32},
        },
        "aliases": [],
        **extra,
    }


class FakeHub:
    """Hugging Face as the catalogue and the files, with knobs for failures."""

    def __init__(self) -> None:
        self.catalogue: Dict[str, Any] = {
            "it_IT-paola-medium": _entry("it_IT-paola-medium"),
            "it_IT-riccardo-x_low": _entry("it_IT-riccardo-x_low", aliases=["it-riccardo-low"]),
            "en_US-lessac-high": _entry("en_US-lessac-high"),
        }
        self.files: Dict[str, bytes] = {}
        self.catalogue_reads = 0
        self.down = False
        self.on_chunk: Optional[Callable[[int], None]] = None
        self.redirect_to: Optional[str] = None

    def serve(self, key: str, model: bytes = MODEL, config: bytes = CONFIG) -> None:
        for path in self.catalogue[key]["files"]:
            if path.endswith(".onnx"):
                self.files[path] = model
            elif path.endswith(".onnx.json"):
                self.files[path] = config

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if self.down:
            raise httpx.ConnectError("offline", request=request)
        path = request.url.path.split("/resolve/main/", 1)[1]
        if path == "voices.json":
            self.catalogue_reads += 1
            return httpx.Response(200, json=self.catalogue)
        if self.redirect_to:
            return httpx.Response(302, headers={"Location": self.redirect_to})
        if path not in self.files:
            return httpx.Response(404)
        body = self.files[path]

        def chunks() -> Iterator[bytes]:
            for index, start in enumerate(range(0, len(body), 100_000)):
                if self.on_chunk:
                    self.on_chunk(index)
                yield body[start : start + 100_000]

        return httpx.Response(200, content=chunks())


@pytest.fixture
def hub(monkeypatch, tmp_path) -> Iterator[FakeHub]:
    monkeypatch.delenv("AEHUB_TTS_VOICE", raising=False)
    monkeypatch.delenv("AEHUB_TTS_ENGINE", raising=False)
    monkeypatch.delenv(catalog.BASE_SETTING, raising=False)
    monkeypatch.setenv("AEHUB_VOICE_MODELS_DIR", str(tmp_path / "voice"))
    replace_stored({})
    fake = FakeHub()
    catalog.set_transport(httpx.MockTransport(fake))
    monkeypatch.setattr(catalog, "_job", None)
    yield fake
    catalog.set_transport(None)
    replace_stored({})


def folder() -> Path:
    return catalog.voices_dir()


def leftovers() -> List[str]:
    return [path.name for path in folder().iterdir() if path.name.startswith(catalog.LEFTOVER_PREFIXES)]


def download(name: str) -> catalog.Job:
    job, voice = catalog.start(name)
    catalog.run(job, voice)
    return job


# --- The catalogue ----------------------------------------------------------


def test_parse_keeps_only_sound_entries():
    bad_path = _entry("it_IT-bad-medium")
    bad_path["files"] = {
        "it/../../etc/it_IT-bad-medium.onnx": {"size_bytes": 3, "md5_digest": "a" * 32},
        "it/it_IT/bad/medium/it_IT-bad-medium.onnx.json": {"size_bytes": 3, "md5_digest": "a" * 32},
    }
    no_md5 = _entry("it_IT-nomd5-medium")
    for info in no_md5["files"].values():
        info["md5_digest"] = "not-a-digest"
    other_file = _entry("it_IT-other-medium")
    other_file["files"] = {
        "it/it_IT/other/medium/something-else.onnx": {"size_bytes": 3, "md5_digest": "a" * 32},
        "it/it_IT/other/medium/something-else.onnx.json": {"size_bytes": 3, "md5_digest": "a" * 32},
    }
    document = {
        "en_US-lessac-high": _entry("en_US-lessac-high"),
        "it_IT-paola-medium": _entry("it_IT-paola-medium"),
        "it_IT-bad-medium": bad_path,
        "it_IT-nomd5-medium": no_md5,
        "it_IT-other-medium": other_file,
        "not a voice": _entry("it_IT-paola-medium"),
        "pt_PT-tugão-medium": _entry("pt_PT-tugão-medium"),
    }

    voices = catalog.parse(document)

    assert [voice.key for voice in voices] == ["en_US-lessac-high", "it_IT-paola-medium", "pt_PT-tugão-medium"]
    paola = voices[1]
    assert paola.language_native == "Italiano" and paola.quality == "medium"
    assert paola.size == len(MODEL) + len(CONFIG)
    assert catalog.parse(["not", "a", "dict"]) == []


def test_catalogue_is_read_once_a_day_and_kept_for_offline(hub, monkeypatch):
    first = catalog.catalog()
    catalog.catalog()
    assert hub.catalogue_reads == 1 and first["offline"] is False
    assert (folder() / "voices.json").is_file()

    # Offline after a restart: the copy on disk, said so.
    catalog.forget()
    hub.down = True
    offline = catalog.catalog()
    assert offline["offline"] is True and offline["error"] == "Hugging Face cannot be reached."
    assert [voice.key for voice in offline["voices"]] == [voice.key for voice in first["voices"]]

    # Online again: tried again after a few minutes, not a day.
    hub.down = False
    now = time.time()
    assert catalog.catalog()["offline"] is True and hub.catalogue_reads == 1
    monkeypatch.setattr(catalog.time, "time", lambda: now + catalog.OFFLINE_RETRY_SECONDS + 5)
    assert catalog.catalog()["offline"] is False and hub.catalogue_reads == 2

    # A day later: read again.
    monkeypatch.setattr(catalog.time, "time", lambda: now + catalog.CATALOG_MAX_AGE_SECONDS + 600)
    catalog.catalog()
    assert hub.catalogue_reads == 3


def test_catalogue_offline_without_a_copy_says_why(hub):
    hub.down = True
    with pytest.raises(catalog.VoiceDownloadError, match="cannot be reached"):
        catalog.catalog()


def test_the_setting_takes_every_catalogue_name():
    assert _check_value("AEHUB_TTS_VOICE", "pt_PT-tugão-medium") is None
    assert _check_value("AEHUB_TTS_VOICE", "../it_IT-paola-medium") is not None


# --- Downloads ----------------------------------------------------------------


def test_download_checks_and_moves_both_files(hub):
    hub.serve("it_IT-paola-medium")

    job = download("it_IT-paola-medium")

    assert job.state == "done", job.error
    assert job.done == job.total == len(MODEL) + len(CONFIG)
    assert (folder() / "it_IT-paola-medium.onnx").read_bytes() == MODEL
    assert json.loads((folder() / "it_IT-paola-medium.onnx.json").read_text())["audio"]
    assert catalog.installed() == {"it_IT-paola-medium": len(MODEL) + len(CONFIG)}
    assert leftovers() == []


@pytest.mark.parametrize(
    ("model", "config", "reason"),
    [
        (MODEL[:-1] + b"X", CONFIG, "does not match the catalogue (MD5)"),
        (MODEL[: len(MODEL) // 2], CONFIG, "arrived cut short"),
        (MODEL + b"extra", CONFIG, "larger than the catalogue says"),
        (MODEL, b"{not json}" + b" " * (len(CONFIG) - 10), "not valid JSON"),
    ],
)
def test_a_wrong_download_leaves_nothing(hub, model, config, reason):
    entry = hub.catalogue["it_IT-paola-medium"]
    # The catalogue keeps the right size and digest; the server sends other bytes.
    hub.serve("it_IT-paola-medium", model=model, config=config)
    if config != CONFIG:
        for path, info in entry["files"].items():
            if path.endswith(".onnx.json"):
                info.update(size_bytes=len(config), md5_digest=hashlib.md5(config).hexdigest())

    job = download("it_IT-paola-medium")

    assert job.state == "failed" and reason in (job.error or "")
    assert catalog.installed() == {}
    assert sorted(path.name for path in folder().iterdir()) == ["voices.json"]


def test_cancel_stops_the_download_and_keeps_nothing(hub):
    hub.serve("it_IT-paola-medium")
    job, voice = catalog.start("it_IT-paola-medium")
    # The fifth piece the server sends: one 256 KB chunk is already written.
    hub.on_chunk = lambda index: catalog.cancel() if index == 4 else None

    catalog.run(job, voice)

    assert job.state == "cancelled" and 0 < job.done < job.total
    assert catalog.installed() == {} and leftovers() == []
    # Another download can start right away.
    hub.on_chunk = None
    assert download("it_IT-paola-medium").state == "done"


def test_cancel_before_worker_starts_never_contacts_the_voice_server(hub):
    key = "it_IT-paola-medium"
    hub.serve(key)
    job, voice = catalog.start(key)
    assert catalog.cancel() is job
    before = job.to_dict()
    chunks = []
    hub.on_chunk = chunks.append
    catalog.run(job, voice)
    assert chunks == []
    assert job.to_dict() == before and job.state == "cancelled"


def test_cancel_while_moving_a_verified_voice_does_not_report_a_false_cancellation(hub, monkeypatch):
    key = "it_IT-paola-medium"
    hub.serve(key)
    job, voice = catalog.start(key)
    replace = catalog.os.replace
    states = []

    def move(source, target):
        states.append(catalog.cancel().state)
        replace(source, target)

    monkeypatch.setattr(catalog.os, "replace", move)
    catalog.run(job, voice)
    assert states == ["running", "running"]
    assert job.state == "done" and key in catalog.installed()


@pytest.mark.parametrize("existing", [False, True])
def test_model_move_failure_restores_the_previous_voice_files(hub, monkeypatch, existing):
    key = "it_IT-paola-medium"
    hub.serve(key)
    job, voice = catalog.start(key)
    config, model = folder() / voice.config.name, folder() / voice.model.name
    if existing:
        config.write_bytes(b"old config")
        model.write_bytes(b"old model")
    replace = catalog.os.replace

    def fail_model(source, target):
        if target == model:
            raise OSError("cannot install model")
        replace(source, target)

    monkeypatch.setattr(catalog.os, "replace", fail_model)
    catalog.run(job, voice)
    assert job.state == "failed" and leftovers() == []
    if existing:
        assert config.read_bytes() == b"old config" and model.read_bytes() == b"old model"
    else:
        assert not config.exists() and not model.exists()


def test_one_download_at_a_time(hub):
    hub.serve("it_IT-paola-medium")
    catalog.start("it_IT-paola-medium")
    with pytest.raises(catalog.VoiceDownloadError, match="Another voice is downloading") as refused:
        catalog.start("en_US-lessac-high")
    assert refused.value.status == 409


def test_a_redirect_elsewhere_is_refused(hub):
    hub.serve("it_IT-paola-medium")
    hub.redirect_to = "https://example.org/voice.onnx"

    job = download("it_IT-paola-medium")

    assert job.state == "failed" and "only from Hugging Face, not from example.org" in (job.error or "")
    assert catalog.installed() == {}


def test_a_missing_file_and_an_unknown_voice(hub):
    assert download("it_IT-paola-medium").error == "it_IT-paola-medium is not on Hugging Face any more (404)."
    with pytest.raises(catalog.VoiceDownloadError) as unknown:
        catalog.start("xx_XX-nobody-low")
    assert unknown.value.status == 404


def test_leftovers_of_an_old_download_are_cleaned(hub):
    stale = folder() / ".piper-download-abc"
    stale.mkdir()
    (stale / "it_IT-paola-medium.onnx").write_bytes(b"half")
    hub.serve("it_IT-paola-medium")

    download("it_IT-paola-medium")

    assert not stale.exists()


def test_first_use_resolves_a_renamed_voice(hub):
    hub.serve("it_IT-riccardo-x_low")

    assert catalog.install("it-riccardo-low") == "it_IT-riccardo-x_low"
    assert "it_IT-riccardo-x_low" in catalog.installed()
    # Already there: no new download.
    hub.files.clear()
    assert catalog.install("it_IT-riccardo-x_low") == "it_IT-riccardo-x_low"


def test_piper_downloads_a_missing_voice_through_the_catalogue(hub, monkeypatch):
    piper = pytest.importorskip("piper")
    loaded: List[Path] = []
    monkeypatch.setattr(piper.PiperVoice, "load", staticmethod(lambda model, **_: loaded.append(model) or object()))

    with pytest.raises(engines.VoiceUnavailable, match="could not be downloaded"):
        engines.PiperTTS("it_IT-paola-medium")._load()

    hub.serve("it_IT-paola-medium")
    engines.PiperTTS("it_IT-paola-medium")._load()
    assert loaded == [folder() / "it_IT-paola-medium.onnx"]


# --- Removing -------------------------------------------------------------------


def test_remove_keeps_the_voice_in_use(hub):
    hub.serve("it_IT-paola-medium")
    hub.serve("en_US-lessac-high")
    download("it_IT-paola-medium")
    download("en_US-lessac-high")

    with pytest.raises(catalog.VoiceDownloadError, match="speaks the replies") as refused:
        catalog.remove("it_IT-paola-medium", engines.tts_config())
    assert refused.value.status == 409

    catalog.remove("en_US-lessac-high", engines.tts_config())
    assert list(catalog.installed()) == ["it_IT-paola-medium"]
    with pytest.raises(catalog.VoiceDownloadError, match="not installed"):
        catalog.remove("en_US-lessac-high")
    with pytest.raises(catalog.VoiceDownloadError, match="not a Piper voice name"):
        catalog.remove("../secrets")


# --- Routes -----------------------------------------------------------------------


def client(principal: Principal = ADMIN) -> TestClient:
    app = FastAPI()
    app.include_router(catalog_api.router)
    app.dependency_overrides[resolve_principal] = lambda: principal
    return TestClient(app)


def test_routes_are_admin_only(hub):
    guest = client(GUEST)
    for method, path in (
        ("GET", "/api/voice/piper/voices"),
        ("GET", "/api/voice/piper/install"),
        ("DELETE", "/api/voice/piper/install"),
        ("DELETE", "/api/voice/piper/voices/en_US-lessac-high"),
    ):
        assert guest.request(method, path).status_code == 403
    assert guest.post("/api/voice/piper/install", json={"voice": "en_US-lessac-high"}).status_code == 403


def test_browse_download_and_remove_through_the_routes(hub):
    hub.serve("en_US-lessac-high")
    api = client()

    listed = api.get("/api/voice/piper/voices").json()
    assert listed["selected"] == "it_IT-paola-medium" and listed["offline"] is False
    assert {language["family"]: language["voices"] for language in listed["languages"]} == {"en": 1, "it": 2}
    lessac = next(voice for voice in listed["voices"] if voice["key"] == "en_US-lessac-high")
    assert lessac["installed"] is False and lessac["bytes"] == len(MODEL) + len(CONFIG)

    started = api.post("/api/voice/piper/install", json={"voice": "en_US-lessac-high"}).json()
    assert started["state"] in {"running", "done"} and started["total"] == lessac["bytes"]
    deadline = time.time() + 10
    state = started
    while state["state"] == "running" and time.time() < deadline:
        time.sleep(0.05)
        state = api.get("/api/voice/piper/install").json()
    assert state["state"] == "done" and state["done"] == state["total"]

    listed = api.get("/api/voice/piper/voices").json()
    assert next(voice for voice in listed["voices"] if voice["key"] == "en_US-lessac-high")["installed"] is True

    in_use = api.delete("/api/voice/piper/voices/it_IT-paola-medium")
    assert in_use.status_code == 409
    assert api.delete("/api/voice/piper/voices/en_US-lessac-high").json() == {"removed": "en_US-lessac-high"}


def test_route_errors_are_said_in_italian(hub):
    refused = client().post("/api/voice/piper/install", json={"voice": "xx_XX-nobody-low"})
    assert refused.status_code == 404
    detail = refused.json()["detail"]
    assert translate(detail, "it") == "xx_XX-nobody-low non è nel catalogo Piper."
    hub.serve("it_IT-paola-medium", model=MODEL[:10] + b"?" + MODEL[11:])
    job = download("it_IT-paola-medium")
    assert translate(job.error, "it") == "it_IT-paola-medium.onnx non corrisponde al catalogo (MD5): scartata."
