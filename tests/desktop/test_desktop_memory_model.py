"""
@file tests/desktop/test_desktop_memory_model.py
@description The desktop app's memory with the same embedder as Docker
(ADR-095), on the system the tests run on:

- the engine's environment: MiniLM by default, the model kept in the data
  folder (a user name with spaces and accents), the owner's own choice wins;
- the first start without network: a memory is still written and found by
  full text, the failed download is not tried again on every call, and it is
  tried again later;
- the memories embedded with "hash" by 1.0.1 catch up in the background, in
  batches, in every scope, documents included; nothing changes while the
  model cannot load or the memory is off; the background task stops with
  the engine;
- with the real model (downloaded once, skipped offline): a memory is found
  by its meaning, which "hash" misses.
"""

from __future__ import annotations

import asyncio
import importlib.util
import os
import sys
from pathlib import Path
from typing import List

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.runtime_config import replace_stored
from app.domain.models.identity import Base
from app.domain.models.memory import MemoryChunk
from app.memory import catch_up, embeddings
from app.memory.embeddings import EMBEDDING_DIMENSION, HashingEmbedder, SentenceTransformerEmbedder
from app.memory.store import MemoryStore

BACKEND = Path(__file__).resolve().parents[2] / "backend"
sys.path.insert(0, str(BACKEND))
import desktop as sidecar  # noqa: E402

DOCUMENTS = "__documents__"


class FakeModel:
    """Stands for MiniLM: a fixed vector, its own name, counts its calls."""

    name = "st:fake"

    def __init__(self) -> None:
        self.calls = 0

    def embed(self, text: str) -> List[float]:
        self.calls += 1
        return [1.0] + [0.0] * (EMBEDDING_DIMENSION - 1)


class Broken:
    name = "st:broken"

    def embed(self, text: str) -> List[float]:
        raise RuntimeError("no network")


class KeyStore:
    def __init__(self) -> None:
        self.values: dict = {}

    def get(self, key: str):
        return self.values.get(key)

    def set(self, key: str, value: str) -> None:
        self.values[key] = value


@pytest.fixture
def sessions():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine, tables=[MemoryChunk.__table__])
    yield sessionmaker(autocommit=False, autoflush=False, bind=engine)
    engine.dispose()


@pytest.fixture(autouse=True)
def clean(monkeypatch):
    replace_stored({})
    monkeypatch.setattr(embeddings, "_embedder", None)
    monkeypatch.setattr(embeddings, "_embedder_key", None)
    yield
    replace_stored({})


def _use(monkeypatch, embedder) -> None:
    monkeypatch.setattr(catch_up, "get_embedder", lambda: embedder)
    monkeypatch.setattr("app.memory.store.get_embedder", lambda: embedder)


def _seed(sessions, scopes) -> None:
    """Memories written by 1.0.1's desktop: "hash" vectors, and one with none."""
    for workspace, principal in scopes:
        store = MemoryStore(workspace, principal, embedder=HashingEmbedder(), session_factory=sessions)
        for n in range(3):
            store.add(f"fact {n} of {principal}: the boiler is serviced in March", kind="fact")
    with sessions() as db:
        row = db.query(MemoryChunk).first()
        row.embedder = None
        row.embedding = None
        db.commit()


def _embedders(sessions) -> set:
    with sessions() as db:
        return {row.embedder for row in db.query(MemoryChunk).all()}


# THE ENGINE'S ENVIRONMENT


def test_the_desktop_uses_the_same_model_as_docker_and_keeps_it_in_the_data_folder(tmp_path):
    data = tmp_path / "Utente Müller Ø" / "AEHub"

    env = sidecar.desktop_environment(KeyStore(), [], "postgresql://x", 6000, None, base={}, data_dir=data)

    assert env["AEHUB_EMBEDDER"] == "sentence-transformers"
    assert Path(env["HF_HOME"]) == data / "models"


def test_the_owners_choice_still_wins(tmp_path):
    env = sidecar.desktop_environment(
        KeyStore(),
        [],
        "postgresql://x",
        6000,
        None,
        base={"AEHUB_EMBEDDER": "hash", "HF_HOME": "/cache"},
        data_dir=tmp_path,
    )

    assert env["AEHUB_EMBEDDER"] == "hash"
    assert env["HF_HOME"] == "/cache"


# FIRST START WITHOUT NETWORK


def test_a_failed_download_is_not_tried_on_every_call(monkeypatch):
    opened: list = []

    def offline(self):
        opened.append(1)
        raise RuntimeError("Embedding model: onnx/model.onnx not available (ConnectError)")

    monkeypatch.setattr(SentenceTransformerEmbedder, "_open", offline)
    clock = [1000.0]
    monkeypatch.setattr(embeddings.time, "monotonic", lambda: clock[0])
    model = SentenceTransformerEmbedder("all-MiniLM-L6-v2")

    for _ in range(5):
        with pytest.raises(RuntimeError, match="not available"):
            model.embed("hello")
    assert len(opened) == 1

    clock[0] += embeddings.LOAD_RETRY_SECONDS + 1
    with pytest.raises(RuntimeError):
        model.embed("hello")
    assert len(opened) == 2


def test_offline_a_memory_is_written_and_found_by_full_text(sessions):
    store = MemoryStore("ws", "owner", embedder=Broken(), session_factory=sessions)

    store.add("The spare key is under the blue flower pot", kind="fact")
    hits = store.search("where is the spare key")

    assert hits and "blue flower pot" in hits[0].content
    assert _embedders(sessions) == {None}


# CATCH-UP OF THE OLD VECTORS


def test_old_vectors_catch_up_in_every_scope_documents_included(sessions, monkeypatch):
    _seed(sessions, [("ws", "owner"), ("ws", DOCUMENTS), ("other", "owner")])
    model = FakeModel()
    _use(monkeypatch, model)

    assert len(catch_up.stale_scopes(sessions)) == 3
    done = catch_up.catch_up_once(sessions)

    assert done == 9 and model.calls == 9
    assert _embedders(sessions) == {"st:fake"}
    assert catch_up.stale_scopes(sessions) == []
    assert catch_up.catch_up_once(sessions) == 0


def test_catch_up_goes_in_batches(sessions, monkeypatch):
    _seed(sessions, [("ws", "owner")])
    _use(monkeypatch, FakeModel())

    assert catch_up.catch_up_once(sessions, batch=2) == 2
    assert catch_up.catch_up_once(sessions, batch=2) == 1
    assert catch_up.catch_up_once(sessions, batch=2) == 0


def test_nothing_changes_while_the_model_cannot_load(sessions, monkeypatch):
    _seed(sessions, [("ws", "owner")])
    _use(monkeypatch, Broken())

    with pytest.raises(RuntimeError):
        catch_up.catch_up_once(sessions)
    assert _embedders(sessions) == {"hash-v1", None}


async def test_the_background_task_retries_and_stops_with_the_engine(sessions, monkeypatch):
    _seed(sessions, [("ws", "owner")])
    current: list = [Broken()]
    monkeypatch.setattr(catch_up, "get_embedder", lambda: current[0])
    monkeypatch.setattr("app.memory.store.get_embedder", lambda: current[0])
    monkeypatch.setattr(catch_up, "PAUSE_SECONDS", 0)
    monkeypatch.setattr(catch_up, "memory_enabled", lambda: True)

    task = asyncio.create_task(catch_up.catch_up_vectors(first=0, every=0.05, session_factory=sessions))
    await asyncio.sleep(0.2)
    assert _embedders(sessions) == {"hash-v1", None}

    current[0] = FakeModel()  # the network is back
    for _ in range(100):
        if _embedders(sessions) == {"st:fake"}:
            break
        await asyncio.sleep(0.05)
    assert _embedders(sessions) == {"st:fake"}

    task.cancel()
    await asyncio.gather(task, return_exceptions=True)
    assert task.cancelled()


async def test_with_the_memory_off_nothing_is_embedded(sessions, monkeypatch):
    _seed(sessions, [("ws", "owner")])
    model = FakeModel()
    _use(monkeypatch, model)
    monkeypatch.setattr(catch_up, "memory_enabled", lambda: False)

    task = asyncio.create_task(catch_up.catch_up_vectors(first=0, every=0.05, session_factory=sessions))
    await asyncio.sleep(0.2)
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)

    assert model.calls == 0


# THE REAL MODEL: FOUND BY MEANING


@pytest.fixture(scope="module")
def minilm(tmp_path_factory):
    if importlib.util.find_spec("onnxruntime") is None or importlib.util.find_spec("tokenizers") is None:
        pytest.skip("onnxruntime is not installed")

    previous = os.environ.get("HF_HOME")
    os.environ["HF_HOME"] = str(tmp_path_factory.mktemp("Modelli àè"))
    model = SentenceTransformerEmbedder("all-MiniLM-L6-v2")
    try:
        model.embed("warm up")
    except RuntimeError as exc:
        # CI has the network: there a model that cannot be had is a failure.
        if os.getenv("AEHUB_REQUIRE_DESKTOP_TEST") == "1":
            pytest.fail(f"the desktop's memory model could not be downloaded: {exc}")
        pytest.skip(f"the model could not be downloaded here: {exc}")
    finally:
        if previous is None:
            os.environ.pop("HF_HOME", None)
        else:
            os.environ["HF_HOME"] = previous
    return model


FACTS = [
    "My dog is called Fido and he loves the beach.",
    "The electricity bill is paid on the 5th of each month.",
    "Grandma's lasagna recipe uses bechamel, not ricotta.",
    "The car insurance renews in September.",
]


def _rank(embedder, query: str) -> List[str]:
    vector = embedder.embed(query)
    scored = sorted(FACTS, key=lambda fact: -embeddings.cosine_similarity(vector, embedder.embed(fact)))
    return scored


@pytest.mark.parametrize(
    "query, expected",
    [
        ("what is the name of my pet?", FACTS[0]),
        ("when do I pay for power?", FACTS[1]),
        ("how does nonna make that pasta dish?", FACTS[2]),
    ],
)
def test_the_real_model_finds_a_memory_by_its_meaning(minilm, query, expected):
    assert _rank(minilm, query)[0] == expected


def test_the_real_model_beats_hash_on_meaning(minilm):
    queries = [
        ("what is the name of my pet?", FACTS[0]),
        ("when do I pay for power?", FACTS[1]),
        ("how does nonna make that pasta dish?", FACTS[2]),
        ("when is the vehicle policy due?", FACTS[3]),
    ]
    model_hits = sum(_rank(minilm, query)[0] == fact for query, fact in queries)
    hash_hits = sum(_rank(HashingEmbedder(), query)[0] == fact for query, fact in queries)

    assert model_hits == len(queries)
    assert hash_hits < model_hits


async def test_a_stop_waits_for_the_batch_in_its_thread(sessions, monkeypatch):
    import threading

    started, release, finished = threading.Event(), threading.Event(), threading.Event()

    def slow(session_factory=None, batch=catch_up.BATCH):
        started.set()
        release.wait(5)
        finished.set()
        return 0

    monkeypatch.setattr(catch_up, "catch_up_once", slow)
    monkeypatch.setattr(catch_up, "memory_enabled", lambda: True)
    task = asyncio.create_task(catch_up.catch_up_vectors(first=0, every=60, session_factory=sessions))
    await asyncio.to_thread(started.wait, 5)

    task.cancel()
    await asyncio.sleep(0.05)
    assert not task.done(), "the stop did not wait for the batch"
    release.set()
    await asyncio.gather(task, return_exceptions=True)

    assert finished.is_set() and task.cancelled()
