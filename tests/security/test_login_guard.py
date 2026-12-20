"""
@file tests/security/test_login_guard.py
@description Z5 (ADR-055): the guard of the access key.

- only wrong keys count, per address, and the right key empties the count;
- after 5 wrong keys the address is blocked for 5 minutes, and each new
  block doubles the time, up to one hour;
- while blocked even the right key is refused, with 429, Retry-After and
  the wait said in the interface's language;
- another address is not blocked.
"""

from __future__ import annotations

import asyncio
from unittest.mock import MagicMock, patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api import auth as auth_api
from app.core import login_guard
from app.core.cache import CacheService
from app.core.config import settings
from app.core.db import get_db


class Clock:
    def __init__(self) -> None:
        self.now = 1_000_000.0

    def time(self) -> float:
        return self.now


@pytest.fixture
def clock(monkeypatch):
    monkeypatch.setenv("AEHUB_EVENT_BUS", "memory")
    monkeypatch.setattr(CacheService, "_local", None)
    clock = Clock()
    monkeypatch.setattr(login_guard.time, "time", clock.time)
    # The in-process cache expires keys on its own clock: keep it in step.
    monkeypatch.setattr("app.core.cache.time.monotonic", clock.time)
    return clock


def _fail(address: str, times: int) -> list[int]:
    return [asyncio.run(login_guard.record_failure(address)) for _ in range(times)]


def test_five_wrong_keys_block_and_each_block_doubles(clock):
    assert _fail("10.0.0.1", 5) == [0, 0, 0, 0, 300]
    assert asyncio.run(login_guard.blocked_for("10.0.0.1")) == 300
    assert asyncio.run(login_guard.blocked_for("10.0.0.2")) == 0

    clock.now += 301
    assert asyncio.run(login_guard.blocked_for("10.0.0.1")) == 0
    # The next block is longer, and so on up to one hour.
    assert _fail("10.0.0.1", 5)[-1] == 600
    longest = []
    for _ in range(5):
        clock.now += 3601
        longest.append(_fail("10.0.0.1", 5)[-1])
    assert longest == [1200, 2400, 3600, 3600, 3600]


def test_the_right_key_empties_the_count(clock):
    _fail("10.0.0.1", 4)
    asyncio.run(login_guard.record_success("10.0.0.1"))
    assert _fail("10.0.0.1", 4) == [0, 0, 0, 0]


def test_old_wrong_keys_are_forgotten(clock):
    _fail("10.0.0.1", 4)
    clock.now += login_guard.FAILURE_WINDOW + 1
    assert _fail("10.0.0.1", 4) == [0, 0, 0, 0]


def test_the_login_route_refuses_even_the_right_key_while_blocked(clock, monkeypatch):
    monkeypatch.setenv("AEHUB_UI_LANGUAGE", "it")
    app = FastAPI()
    app.include_router(auth_api.router)
    app.dependency_overrides[get_db] = lambda: MagicMock()
    client = TestClient(app)

    with patch.object(auth_api, "open_admin_session", return_value="token"):
        assert client.post("/api/auth/login", json={"key": settings.AEHUB_SECRET_KEY}).status_code == 200
        codes = [client.post("/api/auth/login", json={"key": "sbagliata"}).status_code for _ in range(5)]
        assert codes == [401, 401, 401, 401, 429]

        blocked = client.post("/api/auth/login", json={"key": settings.AEHUB_SECRET_KEY})
        assert blocked.status_code == 429
        assert int(blocked.headers["Retry-After"]) > 0
        assert blocked.json()["detail"] == "Troppe chiavi di accesso sbagliate: riprova tra 5 min."

        clock.now += 301
        assert client.post("/api/auth/login", json={"key": settings.AEHUB_SECRET_KEY}).status_code == 200
