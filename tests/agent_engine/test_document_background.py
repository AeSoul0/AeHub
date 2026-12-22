"""
@file tests/agent_engine/test_document_background.py
@description Z7 (ADR-069): the documents are indexed in the background with
their progress. A sync reports each file, stops when cancelled (the rest is
pending) and does not wait for another sync when asked not to; one job runs
per workspace; the agent's search does not wait for a job and hands the
files it leaves to one; the API shows, starts and stops the job, with the
file permission.
"""

from __future__ import annotations

import threading
import time
from contextlib import contextmanager
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api import documents as documents_api
from app.core.security import Principal, RoleEnum, resolve_principal
from app.documents import background
from app.documents import index as index_module
from app.documents.index import DocumentIndex
from app.skills import documents_skill
from app.skills.memory_skill import clear_memory_context, set_memory_context

WORKSPACE = "workspace-z7"
ADMIN = Principal(id="owner", role=RoleEnum.ADMIN, workspace_id=WORKSPACE)
MEMBER = Principal(id="member", role=RoleEnum.MEMBER, workspace_id=WORKSPACE)


@pytest.fixture(autouse=True)
def no_jobs():
    background.reset()
    yield
    background.reset()


@pytest.fixture
def folder(folder: Path) -> Path:
    for number in range(5):
        (folder / f"note{number}.md").write_text(f"# Note {number}\nThe lemon tree number {number}.\n", encoding="utf-8")
    return folder


@contextmanager
def memory_scope(workspace: str, principal: str):
    set_memory_context(session_id="s1", workspace_id=workspace, principal_id=principal)
    try:
        yield
    finally:
        clear_memory_context()


def _wait(predicate, seconds: float = 5.0) -> None:
    deadline = time.monotonic() + seconds
    while not predicate():
        assert time.monotonic() < deadline, "timed out"
        time.sleep(0.01)


def test_a_sync_reports_each_file_and_stops_when_cancelled(agent_infrastructure, folder):
    seen = []
    cancel = threading.Event()

    def progress(done, total, path):
        seen.append((done, total, path))
        if done == 1:
            cancel.set()

    report = DocumentIndex(WORKSPACE).sync(progress=progress, cancel=cancel)

    assert [(done, total) for done, total, _ in seen] == [(n, 5) for n in range(5)]
    assert seen[0][2] == "note0.md"
    # The first file was indexed, the cancel came during the second.
    assert report.added == ["note0.md"] and report.pending == 4

    again = DocumentIndex(WORKSPACE).sync()
    assert sorted(again.added) == [f"note{n}.md" for n in range(1, 5)] and again.unchanged == 1


def test_a_sync_that_does_not_wait_says_busy(agent_infrastructure, folder):
    with index_module._SYNC_LOCK:
        report = DocumentIndex(WORKSPACE).sync(wait=False)

    assert report.busy and report.added == [] and report.to_dict()["busy"] is True


def test_one_job_per_workspace_runs_to_the_end(agent_infrastructure, folder):
    gate = threading.Event()
    real_sync = DocumentIndex.sync

    def slow_sync(self, **kwargs):
        gate.wait(5)
        return real_sync(self, **kwargs)

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(DocumentIndex, "sync", slow_sync)
        first = background.start(WORKSPACE)
        assert background.start(WORKSPACE) is first
        assert background.running(WORKSPACE)
        gate.set()
        _wait(lambda: not background.running(WORKSPACE))

    job = background.status(WORKSPACE)
    assert job.state == background.DONE and job.done == job.total == 5
    assert len(job.report["added"]) == 5 and job.current is None and job.finished_at


def test_a_cancelled_job_leaves_the_rest_pending(agent_infrastructure, folder):
    def factory(workspace):
        index = DocumentIndex(workspace)
        real = index.sync

        def sync(**kwargs):
            progress = kwargs.pop("progress")

            def stop_after_first(done, total, path):
                progress(done, total, path)
                if done == 1:
                    background.cancel(workspace)

            return real(progress=stop_after_first, **kwargs)

        index.sync = sync
        return index

    background.start(WORKSPACE, index_factory=factory)
    _wait(lambda: not background.running(WORKSPACE))

    job = background.status(WORKSPACE)
    assert job.state == background.CANCELLED
    assert len(job.report["added"]) == 1 and job.report["pending"] == 4


def test_a_failed_job_says_so(agent_infrastructure, folder):
    def broken(workspace):
        raise OSError("disk gone")

    background.start(WORKSPACE, index_factory=broken)
    _wait(lambda: not background.running(WORKSPACE))

    job = background.status(WORKSPACE)
    assert job.state == background.FAILED and job.error == "OSError"


def test_the_agent_search_does_not_wait_for_a_job(agent_infrastructure, folder):
    DocumentIndex(WORKSPACE).sync()

    with memory_scope(WORKSPACE, "owner"), index_module._SYNC_LOCK:
        text = documents_skill.search_documents("lemon tree")

    assert "[doc: note" in text
    assert "being indexed in the background" in text


def test_the_agent_search_hands_what_is_left_to_a_job(agent_infrastructure, folder, monkeypatch):
    started = []
    monkeypatch.setattr(documents_skill, "SYNC_BUDGET_SECONDS", -1)
    monkeypatch.setattr(background, "start", lambda workspace: started.append(workspace))

    with memory_scope(WORKSPACE, "owner"):
        text = documents_skill.search_documents("lemon tree")

    assert started == [WORKSPACE]
    assert "5 changed files are still being indexed" in text


def test_the_api_shows_starts_and_stops_the_job(agent_infrastructure, folder):
    app = FastAPI()
    app.include_router(documents_api.router)
    app.dependency_overrides[resolve_principal] = lambda: ADMIN
    client = TestClient(app)

    assert client.get("/api/documents/index").json()["state"] == "idle"
    started = client.post("/api/documents/index")
    assert started.status_code == 200 and started.json()["state"] in ("running", "done")
    _wait(lambda: client.get("/api/documents/index").json()["state"] == "done")
    finished = client.get("/api/documents/index").json()
    assert finished["done"] == finished["total"] == 5 and len(finished["report"]["added"]) == 5

    assert client.delete("/api/documents/index").json()["state"] == "done"

    app.dependency_overrides[resolve_principal] = lambda: MEMBER
    for method in ("get", "post", "delete"):
        assert getattr(client, method)("/api/documents/index").status_code == 403
