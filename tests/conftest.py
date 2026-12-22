"""
@file tests/conftest.py
@description Test-only environment defaults.

Settings() fails closed when secrets are missing, which is the correct
production behaviour. Unit tests must not need real credentials, so this
module provides placeholder values before any app module is imported.
Values already present in the environment (e.g. from CI) always win.
"""

import os

_TEST_ENV_DEFAULTS = {
    "AEHUB_SECRET_KEY": "test-only-secret-key",
    "POSTGRES_URL": "postgresql://aehub_user:password@localhost:5432/aehub_db",
    "REDIS_URL": "redis://localhost:6379/0",
    # Spec 4.1: the Critic must differ from the Implementer, or the engine
    # refuses to start.
    "AEHUB_CHECKER_MODEL": "test-only-critic-model",
    # Long-term memory needs the database; tests that exercise it enable it
    # explicitly against their own store. The hash embedder needs no model
    # download.
    "AEHUB_MEMORY_ENABLED": "0",
    "AEHUB_EMBEDDER": "hash",
    # TestClient sends Host: testserver; the API answers only to the host
    # names it knows (ADR-020).
    "AEHUB_ALLOWED_HOSTS": "testserver",
    # No test downloads speech models; voice tests install fake engines.
    "AEHUB_VOICE": "off",
    # The skill index lives in memory: no test writes ~/.cache. Tool
    # selection is a defense layer of its own: off here, so every other layer
    # (provenance, approvals, delegation) is tested alone; its own tests and
    # the eval gate turn it on.
    "AEHUB_SKILL_INDEX_PATH": ":memory:",
    "AEHUB_TOOL_SELECTION": "off",
    # No test downloads LiteLLM's prices; their own tests serve them.
    "AEHUB_PRICE_UPDATES": "off",
}

for _key, _value in _TEST_ENV_DEFAULTS.items():
    os.environ.setdefault(_key, _value)

# Some legacy test modules overwrite POSTGRES_URL at import time; tests that
# need the real database read this snapshot instead.
os.environ.setdefault("AEHUB_TEST_POSTGRES_URL", os.environ["POSTGRES_URL"])


# WINDOWS: A CONNECTION CLOSED AS THE TEST'S LOOP ENDS (Z10, ADR-078)

import sys  # noqa: E402

# On Windows (Proactor) a closed connection finishes closing on a later turn
# of the loop, when the system confirms the cancelled read. pytest-asyncio
# closes each test's loop as the test returns, so a connection the test
# closed last can still hold its socket when it is collected, and Python
# reports it as left open in whichever test is running then. The backend's
# loop lives on, so the product never meets this. A pause after each async
# test and a collection after each test did not cover every case and made
# the Windows run three times longer: these two warnings are ignored on
# Windows only. Linux keeps them as errors, and catches a real leak.
_PROACTOR_CLOSING = (
    r"ignore:unclosed <socket\.socket:ResourceWarning",
    r"ignore:unclosed transport <_Proactor:ResourceWarning",
)


def pytest_configure(config):
    if sys.platform == "win32":
        for line in _PROACTOR_CLOSING:
            config.addinivalue_line("filterwarnings", line)


# INSTALLED APPS: NEVER THIS MACHINE'S MENUS (ADR-093)

import pytest  # noqa: E402


@pytest.fixture(autouse=True)
def _no_real_installed_apps(monkeypatch, tmp_path_factory):
    """
    "apri <app>" looks among the apps installed on the computer. In a test
    the menus are empty and the index lives in a throwaway folder, so no
    test depends on what this machine has installed nor writes to its home.
    Tests of the index give their own menus.
    """
    from app.instant import installed_apps

    monkeypatch.setattr(installed_apps, "_windows_menus", lambda: [])
    monkeypatch.setattr(installed_apps, "_linux_menus", lambda: [])
    folder = tmp_path_factory.getbasetemp() / "installed-apps"
    monkeypatch.setattr(installed_apps, "index_path", lambda: folder / installed_apps.INDEX_FILE)
    monkeypatch.setattr(installed_apps, "_last_rescan", 0.0)


# DOCKER: NEVER THIS MACHINE'S (ADR-094)


@pytest.fixture(autouse=True)
def _docker_as_on_ci(monkeypatch):
    """
    Whether the sandbox tools are offered follows Docker (ADR-094). A test
    sees Docker installed and answering, as on CI, so no test depends on
    whether this machine has it; the tests of a PC without Docker
    (tests/desktop/test_desktop_without_docker.py) set their own. Python
    without Docker (ADR-095) is off unless a test turns it on
    (tests/desktop/test_desktop_python_without_docker.py), so no test
    depends on whether wasmtime is installed here.
    """
    from app.workers import sandbox, wasi_python

    monkeypatch.setattr(wasi_python, "enabled", lambda: False)
    monkeypatch.setattr(sandbox, "docker_cli", lambda: "docker")
    monkeypatch.setattr(sandbox, "_probe_daemon", lambda: True)
    sandbox.forget_docker_probe()
