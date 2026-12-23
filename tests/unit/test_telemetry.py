"""
@file tests/unit/test_telemetry.py
@description The SQLAlchemy tracing hook works, and its greenlet need is declared.

From 0.67 the OpenTelemetry SQLAlchemy instrumentor wraps
`sqlalchemy.ext.asyncio`, whose import fails without `greenlet`. SQLAlchemy
2.1 no longer installs greenlet on its own, and on CI it arrives through
Playwright, so an image built without the browser would fail at startup
while every test passes. The requirements ask for `SQLAlchemy[asyncio]`.
"""

import re
from pathlib import Path

import pytest
from sqlalchemy import create_engine, text

from app.core.telemetry import instrument_sqlalchemy

BACKEND = Path(__file__).resolve().parents[2] / "backend"


@pytest.mark.parametrize("requirements", ["requirements.txt", "requirements-desktop.txt"])
def test_sqlalchemy_is_installed_with_greenlet(requirements):
    content = (BACKEND / requirements).read_text(encoding="utf-8")
    assert re.search(r"^SQLAlchemy\[asyncio\]", content, re.MULTILINE), requirements


def test_an_instrumented_engine_still_runs_queries():
    from opentelemetry.instrumentation.sqlalchemy import SQLAlchemyInstrumentor

    # The instrumentor is a singleton: the app's startup may have run it
    # already, and a second call would skip the wrapping under test.
    SQLAlchemyInstrumentor().uninstrument()
    engine = create_engine("sqlite://")
    try:
        instrument_sqlalchemy(engine)
        assert SQLAlchemyInstrumentor().is_instrumented_by_opentelemetry
        with engine.connect() as connection:
            assert connection.execute(text("select 1")).scalar() == 1
    finally:
        SQLAlchemyInstrumentor().uninstrument()
        engine.dispose()
