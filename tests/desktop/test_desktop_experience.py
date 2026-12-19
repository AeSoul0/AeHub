"""
@file tests/desktop/test_desktop_experience.py
@description The desktop app as a person lives with it, on Windows and on
Linux: the real engine (`backend/desktop.py`), real PostgreSQL, a fake model.

1. Opening and closing, for days: first start, close, reopen; what was done
   is still there; a close that the shell cut short (killed after 30 s)
   does not block the next start; a second window on the same data is told
   ÆHub is already open; a folder name with spaces and Æ; nothing written
   in the folder the app was started from.
2. Quick to use: the data behind every page answers fast, and a command
   reaches its approval and its answer in a few seconds.
3. In a real Chromium (AEHUB_BROWSER_SMOKE=1): every page opens fast.

The times are measured, checked against budgets and written to
AEHUB_EXPERIENCE_REPORT (JSON) when set, so CI keeps them run after run.
The budgets are generous on purpose: they catch an app that became slow
(a page in 30 s, a start in minutes), not a busy CI machine.

Needs PostgreSQL with pgvector (AEHUB_TEST_PG_BIN or initdb on PATH).
"""

from __future__ import annotations

import json
import os
import statistics
import sys
import time
from pathlib import Path
from typing import Any, Dict, List

import desktop_harness as harness
import pytest

pytestmark = harness.requires_engine()

WINDOWS = sys.platform == "win32"

# Seconds. Windows CI machines start processes and Postgres more slowly.
BUDGET = {
    "first_start": 150 if WINDOWS else 90,
    "close": 30,
    "reopen": 60 if WINDOWS else 40,
    "after_kill": 90 if WINDOWS else 60,
    "page_data_p95": 1.5 if WINDOWS else 1.0,
    "to_approval": 20,
    "to_answer": 30,
    "page_open": 8 if WINDOWS else 5,
}

# What the pages read when they open (one call each, the heaviest ones).
PAGE_DATA = [
    "/api/settings",
    "/api/runs",
    "/api/runs/stats",
    "/api/approvals",
    "/api/memory",
    "/api/tools",
    "/api/system",
    "/api/desktop",
]

MEASURED: Dict[str, Any] = {"platform": sys.platform}


def _measure(name: str, seconds: float) -> float:
    MEASURED[name] = round(seconds, 3)
    return seconds


@pytest.fixture(scope="module", autouse=True)
def _report():
    yield
    target = os.getenv("AEHUB_EXPERIENCE_REPORT")
    if target:
        Path(target).write_text(json.dumps(MEASURED, indent=2, sort_keys=True), encoding="utf-8")
    print("\nDesktop experience:", json.dumps(MEASURED, sort_keys=True))


def _frontend(root: Path) -> Path:
    frontend = root / "out"
    frontend.mkdir(exist_ok=True)
    (frontend / "index.html").write_text("<!doctype html><title>ÆHub</title><p>desktop</p>", encoding="utf-8")
    return frontend


def _remember(client, text: str) -> None:
    stored = client.post("/api/memory", json={"content": text, "kind": "fact"})
    assert stored.status_code == 201, stored.text


def _remembered(client) -> List[str]:
    return [memory["content"] for memory in client.get("/api/memory").json()["memories"]]


# 1. OPENING AND CLOSING


def test_opening_and_closing_for_days_keeps_everything(tmp_path):
    """
    A week of use in one go: the first start, a day's work, a close; the
    next morning everything is there; one evening the close is cut short;
    the next start does not care; a second window is told ÆHub is open.
    """
    root = tmp_path / "Mio spazio Æ"
    started_in = tmp_path / "started here"
    started_in.mkdir()

    with harness.FakeModelServer() as model:
        engine = harness.Engine(root, model, _frontend(tmp_path), data_dir=root / "Dati di ÆHub", cwd=started_in)

        # --- Day 1: first start, onboarding, a memory, a command ----------
        with harness.running_engine(engine):
            assert _measure("first_start", engine.ready_seconds) < BUDGET["first_start"], engine.log_tail()
            assert len(engine.keyring["AEHUB_DESKTOP_DB_PASSWORD"]) >= 32

            with engine.client() as client:
                harness.configure_models(
                    lambda path, body: client.put(path, json=body).json(),
                    lambda path: client.post(path).json(),
                )
                _remember(client, "The spare key is under the blue pot.")
                run = harness.approved_run(client)
                assert run["status"] == "completed", run
                first_run = run["run_id"]

                # A second window on the same data: told ÆHub is open, and
                # the first one keeps working.
                second = engine.launch()
                assert second.stdout is not None
                refused = json.loads(second.stdout.readline())
                assert second.wait(timeout=60) == 1
                second.stdout.close()
                if second.stdin:
                    second.stdin.close()
                assert refused["event"] == "error" and "already open" in refused["message"], refused
                assert client.get("/api/settings").status_code == 200

        assert _measure("close", engine.close()) < BUDGET["close"]
        assert not harness.pg_ctl_status(engine.data_dir), "Postgres is still running after the window closed."

        # --- Day 2: everything is still there ----------------------------
        with harness.running_engine(engine):
            assert _measure("reopen", engine.ready_seconds) < BUDGET["reopen"], engine.log_tail()
            with engine.client() as client:
                settings = client.get("/api/settings").json()
                assert settings["ready"] is True, settings["issues"]
                assert settings["onboarding"]["completed"] is True
                assert "The spare key is under the blue pot." in _remembered(client)
                runs = client.get("/api/runs").json()["runs"]
                assert [run["status"] for run in runs if run["run_id"] == first_run] == ["completed"]

                _remember(client, "Written just before the close was cut short.")

            # --- The close is cut short: the shell kills the engine ------
            engine.kill()
            assert harness.pg_ctl_status(engine.data_dir), "The killed engine's Postgres should still be running."

        # --- Day 3: the next start stops the server left behind ----------
        with harness.running_engine(engine):
            assert _measure("after_kill", engine.ready_seconds) < BUDGET["after_kill"], engine.log_tail()
            assert "earlier ÆHub left" in engine.log.read_text(encoding="utf-8")
            with engine.client() as client:
                remembered = _remembered(client)
                assert "The spare key is under the blue pot." in remembered
                assert "Written just before the close was cut short." in remembered
                assert harness.approved_run(client)["status"] == "completed"

        assert not harness.pg_ctl_status(engine.data_dir)

    # Nothing was written where the app was started from: everything is in
    # the data folder, whatever its name.
    assert list(started_in.iterdir()) == []
    assert (engine.data_dir / "flight_recorder.jsonl").is_file()


# 2. QUICK TO USE


def test_the_pages_data_and_a_command_answer_quickly(tmp_path):
    with harness.FakeModelServer() as model:
        engine = harness.Engine(tmp_path, model, _frontend(tmp_path))

        with harness.running_engine(engine), engine.client() as client:
            harness.configure_models(
                lambda path, body: client.put(path, json=body).json(),
                lambda path: client.post(path).json(),
            )
            # Warm up: the first call of each route loads its code.
            for path in PAGE_DATA:
                assert client.get(path).status_code == 200, path

            slow: Dict[str, float] = {}
            for path in PAGE_DATA:
                times = []
                for _ in range(10):
                    started = time.perf_counter()
                    assert client.get(path).status_code == 200, path
                    times.append(time.perf_counter() - started)
                p95 = statistics.quantiles(times, n=20)[-1]
                _measure(f"data {path} p95", p95)
                if p95 > BUDGET["page_data_p95"]:
                    slow[path] = round(p95, 3)
            assert slow == {}, f"Slower than {BUDGET['page_data_p95']} s (p95): {slow}"

            run = harness.approved_run(client)
            assert run["status"] == "completed", run
            assert _measure("command_to_approval", run["to_approval"]) < BUDGET["to_approval"]
            assert _measure("approval_to_answer", run["to_end"]) < BUDGET["to_answer"]


# 3. IN A REAL BROWSER


PAGES = [
    "/",
    "/control-plane/",
    "/control-plane/approvals/",
    "/control-plane/runs/",
    "/control-plane/memory/",
    "/control-plane/documents/",
    "/control-plane/home/",
    "/control-plane/tools/",
    "/control-plane/skills/",
    "/control-plane/security/",
    "/control-plane/voice/",
    "/control-plane/settings/",
    "/control-plane/system/",
    "/control-plane/guide/",
]


@harness.requires_browser()
def test_browser_every_page_opens_quickly_and_a_command_gets_its_answer(tmp_path):
    from playwright.sync_api import expect, sync_playwright

    with harness.FakeModelServer() as model:
        engine = harness.Engine(tmp_path, model, harness.EXPORT)

        with harness.running_engine(engine), sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            context = browser.new_context(viewport={"width": 1280, "height": 860})
            context.add_init_script(harness.AGENT_ON)
            page = context.new_page()
            errors: List[str] = []
            page.on("pageerror", lambda error: errors.append(str(error)))

            try:
                page.goto(engine.launch_url)
                page.wait_for_url(f"{engine.origin}/control-plane**")
                harness.configure_models(
                    lambda path, body: context.request.put(f"{engine.origin}{path}", data=body).json(),
                    lambda path: context.request.post(f"{engine.origin}{path}").json(),
                )

                slow: Dict[str, float] = {}
                for path in PAGES:
                    started = time.perf_counter()
                    page.goto(f"{engine.origin}{path}")
                    page.wait_for_load_state("networkidle")
                    seconds = _measure(f"page {path}", time.perf_counter() - started)
                    if seconds > BUDGET["page_open"]:
                        slow[path] = round(seconds, 2)
                assert slow == {}, f"Pages slower than {BUDGET['page_open']} s: {slow}"

                # A command typed in the Nucleo, allowed there, answered.
                page.goto(f"{engine.origin}/")
                expect(page.get_by_test_id("engine-state").locator("[data-state='live']")).to_be_visible(timeout=30_000)
                started = time.perf_counter()
                command = page.get_by_role("textbox", name="Command")
                command.fill("Run echo hello in the sandbox shell.")
                command.press("Enter")
                allow = page.get_by_role("button", name="Allow", exact=True)
                expect(allow).to_be_visible(timeout=BUDGET["to_approval"] * 1000)
                _measure("browser command_to_approval", time.perf_counter() - started)
                started = time.perf_counter()
                allow.click()
                conversation = page.get_by_role("complementary", name="Conversation")
                expect(conversation.get_by_text(harness.ANSWER).first).to_be_visible(timeout=BUDGET["to_answer"] * 1000)
                _measure("browser approval_to_answer", time.perf_counter() - started)
            finally:
                context.close()
                browser.close()

            assert errors == []

    harness.wait_for(lambda: not harness.pg_ctl_status(engine.data_dir) or None, 30, "Postgres to stop")
