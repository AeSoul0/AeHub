"""
@file tests/security/test_api_fuzz.py
@description Z5 (ADR-058): fuzzing of the routes from the OpenAPI schema.

Schemathesis generates requests from the schema the frontend types come from
and sends them through the whole application (middlewares included) with a
real session, on an in-memory database:
- every GET route with valid inputs (positive) and invalid ones (negative);
- every write route with invalid inputs only: valid ones would act (stop
  the runs, rotate the key…), invalid ones must be refused.

No answer may be a 500, and no 5xx may show the inside of the backend (a
traceback, the database driver). 503 is how a route says a service is not
configured, and stays allowed.

Left out, because even a refused-looking request could reach outside the
process (the OS keyring, the network, MQTT, a model): see EXCLUDED. The
engine behind /ask and /listen is replaced: here the routes are tested, not
the model.
"""

from __future__ import annotations

import sys
from contextlib import closing
from typing import Any, Dict, List, Tuple
from unittest.mock import AsyncMock, patch

import pytest
from catalog_servers import catalog_environment

schemathesis = pytest.importorskip("schemathesis")

from fastapi.testclient import TestClient  # noqa: E402
from hypothesis import HealthCheck, given, settings  # noqa: E402
from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402

BASE_URL = "http://testserver"
EXAMPLES = 8

EXCLUDED = {
    # A stream: it never ends.
    ("GET", "/api/events"),
    # The OS keyring.
    ("PUT", "/api/desktop/secrets"),
    ("POST", "/api/system/access-key/rotate"),
    ("POST", "/api/google/connect"),
    ("DELETE", "/api/google"),
    # The network: providers, MQTT, MCP servers, updates, voices, skills.
    ("GET", "/api/settings/provider-models/{provider}"),
    ("GET", "/api/voice/elevenlabs/voices"),
    ("GET", "/api/voice/wake/{model}"),
    ("POST", "/api/voice/speak"),
    ("POST", "/api/home/broker/check"),
    ("POST", "/api/home/devices/{device_id}/command"),
    ("POST", "/api/tools/mcp/refresh"),
    ("POST", "/api/system/updates/check"),
    ("POST", "/api/skills/import"),
    # The whole eval suite: minutes, and its own tests.
    ("POST", "/api/system/evals"),
}

# What a 5xx must never show.
INSIDE = ("Traceback", "psycopg", "sqlalchemy", 'File "')

FORWARDED = ("method", "url", "params", "headers", "json", "content", "data", "files")


@pytest.fixture
def api(tmp_path, monkeypatch):
    """The app on an in-memory database, signed in as the owner."""
    monkeypatch.setenv("AEHUB_EVENT_BUS", "memory")
    monkeypatch.setenv("AEHUB_ALLOWED_HOSTS", "testserver")
    monkeypatch.setenv("AEHUB_ALLOWED_DIRS", str(tmp_path))
    monkeypatch.setenv("AEHUB_FLIGHT_RECORDER_PATH", str(tmp_path / "flight.jsonl"))

    import app.core.db as db_module
    import main
    from app.api import auth as auth_api
    from app.core import runtime_config
    from app.core.cache import CacheService
    from app.core.db import Base, get_db

    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False)

    # Every module that took SessionLocal at import time. Not only those
    # holding the current one: a module first imported while another test had
    # its own factory in place keeps that one, and would reach a database
    # outside this test (a 500 that depends on the order of the tests).
    monkeypatch.setattr(db_module, "SessionLocal", factory)
    for name, module in list(sys.modules.items()):
        if (name.startswith("app") or name == "main") and hasattr(module, "SessionLocal"):
            monkeypatch.setattr(module, "SessionLocal", factory)

    # Settings, cache and live events stay inside this test.
    monkeypatch.setattr(runtime_config, "_stored", {})
    monkeypatch.setattr(CacheService, "_local", None)
    monkeypatch.setattr("app.voice.catalog._cache", {})
    monkeypatch.setattr("app.core.cache.CacheService.check_rate_limit", AsyncMock(return_value=True))
    monkeypatch.setattr("app.core.event_bus.event_bus.publish", AsyncMock())

    def database():
        with factory() as db:
            yield db

    monkeypatch.setitem(main.app.dependency_overrides, get_db, database)
    reply = {"transcription": "ok", "audio_base64": ""}
    with (
        catalog_environment(tmp_path) as catalogs,
        patch("app.agents.orchestrator.generate_ai_response", AsyncMock(return_value=reply)),
        patch("app.agents.orchestrator.transcribe_audio", AsyncMock(return_value="ciao")),
    ):
        with factory() as db:
            token = auth_api.open_admin_session(db)
        for name, value in catalogs.items():
            monkeypatch.setenv(name, value)
        with closing(TestClient(main.app, base_url=BASE_URL, raise_server_exceptions=False)) as client:
            client.cookies.set("aehub_session_token", token)
            yield main.app, client


def _operations(app) -> List[Tuple[str, Any]]:
    schema = schemathesis.openapi.from_dict(app.openapi())
    operations = []
    for result in schema.get_all_operations():
        operation = result.ok()
        method = operation.method.upper()
        if (method, operation.path) in EXCLUDED:
            continue
        modes = ["positive", "negative"] if method == "GET" else ["negative"]
        for mode in modes:
            operations.append((mode, operation))
    return operations


def _fuzz(client: TestClient, operation: Any, mode: str) -> List[Dict[str, Any]]:
    """The requests of one operation that got a wrong answer."""
    failures: List[Dict[str, Any]] = []
    strategy = operation.as_strategy(generation_mode=schemathesis.GenerationMode(mode))

    @settings(
        max_examples=EXAMPLES, deadline=None, suppress_health_check=list(HealthCheck), database=None, derandomize=True
    )
    @given(strategy)
    def send(case):
        request = case.as_transport_kwargs(base_url=BASE_URL)
        if isinstance(request.get("data"), (bytes, str)):
            # A raw body goes as content (data= is for forms).
            request["content"] = request.pop("data")
        answer = client.request(**{key: value for key, value in request.items() if key in FORWARDED})
        shows_inside = answer.status_code >= 500 and any(word in answer.text for word in INSIDE)
        if answer.status_code == 500 or answer.status_code in (501, 502, 504) or shows_inside:
            failures.append(
                {
                    "status": answer.status_code,
                    "request": {key: str(value)[:200] for key, value in request.items() if key in FORWARDED},
                    "answer": answer.text[:300],
                }
            )

    try:
        send()
    except Exception as exc:  # noqa: BLE001 - no input can be generated for this mode
        if "Unable to satisfy" not in str(exc) and "Unsatisfiable" not in type(exc).__name__:
            raise
    return failures


def test_no_route_answers_500_or_shows_its_inside(api):
    app, client = api
    operations = _operations(app)
    assert len(operations) > 60, "the schema lost its routes"

    found: Dict[str, List[Dict[str, Any]]] = {}
    for mode, operation in operations:
        failures = _fuzz(client, operation, mode)
        if failures:
            found[f"{operation.method.upper()} {operation.path} ({mode})"] = failures[:2]

    assert not found, "\n".join(f"{name}: {failures}" for name, failures in found.items())


def test_an_unexpected_error_stays_in_the_log(api, caplog):
    """The catch-all of /ask no longer answers with the exception's text."""
    _, client = api
    # Like a database error: where the database is (no credentials, which a secret scanner would flag).
    secret = "connection to server at db-host-7f3a, port 5432 failed"
    with patch("app.agents.orchestrator.generate_ai_response", AsyncMock(side_effect=RuntimeError(secret))):
        answer = client.post("/api/orchestrator/ask", data={"text": "ciao"})

    assert answer.status_code == 500
    assert secret not in answer.text
    assert "backend log" in answer.json()["detail"] or "log del backend" in answer.json()["detail"]
    assert secret in caplog.text


def test_the_engine_s_own_errors_still_reach_the_user(api):
    from app.contracts.errors import TaskTimeoutError

    _, client = api
    with patch(
        "app.agents.orchestrator.generate_ai_response",
        AsyncMock(side_effect=TaskTimeoutError("The command took longer than 120 s.")),
    ):
        answer = client.post("/api/orchestrator/ask", data={"text": "ciao"})

    assert "120 s" in answer.json()["detail"]


def test_a_malformed_image_is_refused(api):
    _, client = api
    answer = client.post(
        "/api/orchestrator/ask",
        data={"text": "cosa vedi?"},
        files={"image": ("photo.png", b"\x89PNG not really", "image/png")},
    )
    assert answer.status_code == 422
    assert "not a valid image/png" in answer.text
