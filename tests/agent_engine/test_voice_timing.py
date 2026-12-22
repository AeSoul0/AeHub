"""
@file tests/agent_engine/test_voice_timing.py
@description Z6 (ADR-066): the time of the voice, from the end of a spoken
command to the first word read back, measured by the Nucleo and kept with
the command timings against its promise of 2 s.
"""

from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.agent_engine import timings
from app.api import system as system_api
from app.core.security import Principal, RoleEnum, resolve_principal

OWNER = Principal(id="owner", role=RoleEnum.ADMIN, workspace_id="w")
GUEST = Principal(id="guest", role=RoleEnum.MEMBER, workspace_id="w")


@pytest.fixture(autouse=True)
def fresh():
    timings.reset()
    yield
    timings.reset()


def _client(principal: Principal) -> TestClient:
    app = FastAPI()
    app.include_router(system_api.router)
    app.dependency_overrides[resolve_principal] = lambda: principal
    return TestClient(app)


def test_no_spoken_command_yet():
    assert timings.stats()["voice"] == {"count": 0, "median": None, "p95": None, "target": 2.0, "within": None}


def test_the_measures_against_the_promise():
    for value in (1.2, 1.5, 1.8):
        timings.record_voice(value)
    voice = timings.stats()["voice"]
    assert (voice["count"], voice["median"], voice["within"]) == (3, 1.5, True)

    timings.record_voice(4.0)
    assert timings.stats()["voice"]["within"] is False


def test_the_nucleo_sends_its_measure():
    client = _client(OWNER)
    assert client.post("/api/system/timings/voice", json={"seconds": 1.7}).json() == {"kept": True}
    assert client.get("/api/system/timings").json()["voice"]["median"] == 1.7

    for wrong in (0, -1, 601, "soon"):
        assert client.post("/api/system/timings/voice", json={"seconds": wrong}).status_code == 422
    assert _client(GUEST).post("/api/system/timings/voice", json={"seconds": 1}).status_code == 403
