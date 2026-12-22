"""
@file scripts/screenshots.py
@description Z11 (ADR-083): the screenshots of the guide, taken from the
real pages with the real backend.

    python scripts/screenshots.py --url http://localhost:3000
    python scripts/screenshots.py --url http://localhost:3000 --out screenshots

The frontend is the production build (`npm run build`, then `next start`).
The backend is the real app, in this process, on an in-memory SQLite
database, signed in as the owner, with a few settings of an example
installation (no keys, no network): the browser's API requests are answered
by it, so a page shows exactly what it would show to a new user.

The pictures go to docs/images/ (the guide shows them). The CI takes them
again on every run and keeps them as an artifact, so a page that changed is
there to compare; to update the guide, run this script and commit the files.
"""

from __future__ import annotations

import argparse
import asyncio
import os
import sys
import tempfile
import threading
from pathlib import Path
from typing import Any, Dict, List, Tuple

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "docs" / "images"
API = "http://127.0.0.1:3002"

# Page -> file name, in the order the guide presents them. The Control Plane
# of a new installation opens on its first start.
PAGES: List[Tuple[str, str]] = [
    ("/", "nucleo.jpg"),
    ("/control-plane", "first-run.jpg"),
    ("/control-plane/settings", "settings.jpg"),
    ("/control-plane/voice", "voice.jpg"),
    ("/control-plane/documents", "documents.jpg"),
    ("/control-plane/runs", "runs.jpg"),
    ("/control-plane/tools", "tools.jpg"),
    ("/control-plane/security", "security.jpg"),
    ("/control-plane/system", "system.jpg"),
]

# The owner's other devices on SYSTEM (ADR-089): names only, no real key.
EXAMPLE_DEVICES = ("Phone", "Laptop")

# A page whose subject is below the first screen: the text to scroll to.
FOCUS = {"system.jpg": "DEVICES"}

# An example installation: models chosen, nothing secret.
EXAMPLE_SETTINGS = {
    "AEHUB_UI_LANGUAGE": "en",
    "OPENAI_MODEL": "gpt-5.5",
    "AEHUB_CHECKER_MODEL": "gpt-5.5-mini",
    "AEHUB_MODEL_EFFORT": "medium",
    "AEHUB_MONTHLY_BUDGET": "30",
}


LIVE_STREAM = """
window.EventSource = class {
    constructor(url) {
        this.url = url;
        this.readyState = 1;
        setTimeout(() => {
            if (this.onopen) this.onopen({});
            const opened = JSON.stringify({ type: "stream.open", data: { boot: "screenshots" } });
            if (this.onmessage) this.onmessage({ data: opened });
        }, 50);
    }
    close() { this.readyState = 2; }
    addEventListener() {}
    removeEventListener() {}
};
"""


def _backend(workspace: Path) -> Tuple[Any, str]:
    """The app on an in-memory database and an owner's session token."""
    defaults = {
        "AEHUB_SECRET_KEY": "screenshots-only-key",
        "POSTGRES_URL": "postgresql://screenshots@localhost:5432/none",
        "AEHUB_EVENT_BUS": "memory",
        "REDIS_URL": "memory://",
        "AEHUB_ALLOWED_HOSTS": "testserver",
        "AEHUB_ALLOWED_DIRS": str(workspace),
        "AEHUB_FLIGHT_RECORDER_PATH": str(workspace / "flight.jsonl"),
        "AEHUB_VOICE": "off",
        "AEHUB_MEMORY_ENABLED": "0",
        "AEHUB_EMBEDDER": "hash",
        "AEHUB_SKILL_INDEX_PATH": ":memory:",
        "AEHUB_TELEMETRY_CONSOLE": "0",
    }
    for name, value in defaults.items():
        os.environ.setdefault(name, value)
    sys.path.insert(0, str(ROOT / "backend"))

    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    import app.core.db as db_module
    import main  # noqa: F401 - the app, with every module imported
    from app.api import auth as auth_api
    from app.core import runtime_config
    from app.core.db import Base

    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    _stamp_newest_revision(engine)
    factory = sessionmaker(bind=engine, autoflush=False)
    original = db_module.SessionLocal
    for name, module in list(sys.modules.items()):
        if (name.startswith("app") or name == "main") and getattr(module, "SessionLocal", None) is original:
            module.SessionLocal = factory
    # SYSTEM probes the database through the engine: this one.
    db_module.engine = engine
    runtime_config._stored = dict(EXAMPLE_SETTINGS)

    # The skills the app loads at start (its lifespan does not run here), so
    # TOOLS shows the real catalogue.
    from app.skills.registry import skill_registry

    if not skill_registry.get_registered_skill_names():
        skill_registry.load_from_package()

    with factory() as db:
        token = auth_api.open_admin_session(db)
        _example_devices(db)
    client = TestClient(main.app, base_url="http://testserver", raise_server_exceptions=False)
    client.cookies.set("aehub_session_token", token)
    return client, factory


def _stamp_newest_revision(engine: Any) -> None:
    """The schema was created whole: mark it as the newest revision."""
    from alembic.runtime.migration import MigrationContext
    from alembic.script import ScriptDirectory

    from app.core.migrations import alembic_config, head_revision

    with engine.begin() as connection:
        MigrationContext.configure(connection).stamp(ScriptDirectory.from_config(alembic_config()), head_revision())


def _finish_first_run(factory: Any) -> None:
    """
    After its picture, the first run counts as done, so the other pages show
    no reminder of it. Marked directly: completing it through the API would
    want a model provider's key, and these pictures use none.
    """
    from app.core.clock import utc_now
    from app.core.settings_service import ONBOARDING_KEY
    from app.domain.models.settings import AppSetting

    with _ONE_AT_A_TIME, factory() as db:
        db.add(AppSetting(key=ONBOARDING_KEY, value=utc_now().isoformat(), updated_by="screenshots"))
        db.commit()


def _example_devices(db: Any) -> None:
    """Two enrolled devices, one used an hour ago, so SYSTEM shows the list."""
    import secrets
    from datetime import timedelta

    from app.core.clock import utc_now
    from app.core.security import hash_session_token
    from app.domain.models.identity import DeviceCredential, Session

    owner = db.query(Session).first()
    for number, name in enumerate(EXAMPLE_DEVICES):
        db.add(
            DeviceCredential(
                id=secrets.token_urlsafe(16),
                user_id=owner.user_id,
                workspace_id=owner.workspace_id,
                name=name,
                token_hash=hash_session_token(secrets.token_urlsafe(32)),
                last_used_at=utc_now() - timedelta(hours=1) if number == 0 else None,
            )
        )
    db.commit()


# One request at a time: the in-memory database is a single SQLite
# connection, which two threads must not use together.
_ONE_AT_A_TIME = threading.Lock()


def _answer(
    client: Any, method: str, url: str, body: bytes | None, headers: Dict[str, str]
) -> Tuple[int, Dict[str, str], bytes]:
    with _ONE_AT_A_TIME:
        return _forward(client, method, url, body, headers)


def _forward(
    client: Any, method: str, url: str, body: bytes | None, headers: Dict[str, str]
) -> Tuple[int, Dict[str, str], bytes]:
    path = url[len(API) :] or "/"
    if path.startswith("/api/events"):
        # The live stream: its first event, then the browser reconnects.
        return 200, {"content-type": "text/event-stream"}, b'event: stream.open\ndata: {"boot": "screenshots"}\n\n'
    forwarded = {key: value for key, value in headers.items() if key.lower() in ("content-type", "accept")}
    reply = client.request(method, path, content=body, headers=forwarded)
    return reply.status_code, {"content-type": reply.headers.get("content-type", "application/json")}, reply.content


async def take(url: str, out: Path, chromium: str | None) -> List[Path]:
    from playwright.async_api import async_playwright

    out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as folder:
        # The work folder the pages show: a readable name, not a random one.
        workspace = Path(tempfile.gettempdir()) / "aehub-workspace"
        workspace.mkdir(exist_ok=True)
        os.environ["AEHUB_FLIGHT_RECORDER_PATH"] = str(Path(folder) / "flight.jsonl")
        client, factory = _backend(workspace)
        written: List[Path] = []
        async with async_playwright() as playwright:
            browser = (
                await playwright.chromium.launch(executable_path=chromium)
                if chromium
                else await playwright.chromium.launch()
            )
            context = await browser.new_context(
                viewport={"width": 1440, "height": 900}, locale="en-US", reduced_motion="reduce"
            )
            # The page paints its first screen in the language it remembers.
            await context.add_init_script("try { localStorage.setItem('aehub.language', 'en'); } catch (e) {}")
            # The live stream stays open, as with a running backend: a
            # request answered once would show the pages as offline.
            await context.add_init_script(LIVE_STREAM)

            async def route(handled: Any) -> None:
                request = handled.request
                status, headers, body = await asyncio.to_thread(
                    _answer, client, request.method, request.url, request.post_data_buffer, request.headers
                )
                origin = url.rstrip("/")
                headers.update({"access-control-allow-origin": origin, "access-control-allow-credentials": "true"})
                await handled.fulfill(status=status, headers=headers, body=body)

            await context.route(f"{API}/**", route)
            for path, name in PAGES:
                page = await context.new_page()
                await page.goto(url.rstrip("/") + path, wait_until="networkidle")
                # The sky and the sphere settle; the data arrives.
                await page.wait_for_timeout(1200)
                if name in FOCUS:
                    await page.get_by_text(FOCUS[name], exact=True).first.scroll_into_view_if_needed()
                    await page.wait_for_timeout(300)
                target = out / name
                await page.screenshot(path=str(target), type="jpeg", quality=80)
                written.append(target)
                await page.close()
                if name == "first-run.jpg":
                    await asyncio.to_thread(_finish_first_run, factory)
            await browser.close()
    return written


def main(argv: List[str]) -> int:
    parser = argparse.ArgumentParser(description="The guide's screenshots, from the real pages (Z11).")
    parser.add_argument("--url", default="http://localhost:3000", help="the running production build")
    parser.add_argument("--out", default=str(OUT), help="where the pictures go (docs/images by default)")
    parser.add_argument(
        "--chromium", default=os.getenv("AEHUB_CHROMIUM"), help="a Chromium to use instead of Playwright's"
    )
    args = parser.parse_args(argv)
    for target in asyncio.run(take(args.url, Path(args.out), args.chromium)):
        print(f"wrote {target.relative_to(ROOT) if target.is_relative_to(ROOT) else target}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
