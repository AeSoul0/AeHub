"""
@file tests/security/test_compose_hardening.py
@description Z5 (ADR-063): Docker Compose after the external audit.

- the database and Redis only on a network with no way out, shared only
  with the backend; the frontend never reaches them;
- Redis asks for a password, and the backend's URL carries it;
- the backend image runs as a user that is not root.
"""

from __future__ import annotations

from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]


def _compose():
    return yaml.safe_load((ROOT / "docker-compose.yaml").read_text(encoding="utf-8"))


def _members(services, network):
    return sorted(name for name, service in services.items() if network in service.get("networks", []))


def test_the_database_and_redis_sit_on_a_closed_network_with_the_backend_only():
    compose = _compose()
    services = compose["services"]
    assert compose["networks"]["aehub-data"]["internal"] is True
    assert _members(services, "aehub-data") == ["backend", "postgres", "redis"]
    assert services["postgres"]["networks"] == ["aehub-data"]
    assert services["redis"]["networks"] == ["aehub-data"]
    assert "aehub-data" not in services["frontend"]["networks"]
    for name in ("postgres", "redis"):
        assert "ports" not in services[name], f"{name} is published on the host"


def test_redis_asks_for_the_password_the_backend_sends():
    services = _compose()["services"]
    command = " ".join(services["redis"]["command"])
    assert "--requirepass ${REDIS_PASSWORD:?" in command
    redis_url = next(item for item in services["backend"]["environment"] if item.startswith("REDIS_URL="))
    assert redis_url.startswith("REDIS_URL=redis://:${REDIS_PASSWORD:?") and redis_url.endswith("@redis:6379/0")


def test_the_backend_image_does_not_run_as_root():
    lines = [line.strip() for line in (ROOT / "backend" / "dockerfile").read_text(encoding="utf-8").splitlines()]
    users = [line.split()[1] for line in lines if line.startswith("USER ")]
    assert users and users[-1] == "aehub"
    assert lines.index(f"USER {users[-1]}") > max(i for i, line in enumerate(lines) if line.startswith("COPY "))
    assert any("AEHUB_FLIGHT_RECORDER_PATH=/app/state/" in line for line in lines)


def test_every_service_has_a_memory_ceiling():
    """ADR-082: a process that grows stops in its own container, not the whole PC."""
    services = _compose()["services"]
    for name, service in services.items():
        assert service.get("mem_limit"), name
        # No swap beyond the ceiling: the limit is the limit.
        assert service.get("memswap_limit") == service["mem_limit"], name
    # Under pressure the backend goes before the database.
    assert services["backend"]["oom_score_adj"] > services["postgres"]["oom_score_adj"]
    # Redis keeps only the bus and short caches, and drops the least used.
    assert "allkeys-lru" in services["redis"]["command"]
    assert any(str(part).startswith("--requirepass") for part in services["redis"]["command"])
    # PostgreSQL is sized for an 8 GB PC.
    assert "shared_buffers=256MB" in services["postgres"]["command"]
