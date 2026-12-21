"""
@file tests/desktop/test_desktop_edge_cases.py
@description The installed desktop app at the edges, on the system it runs on (Windows and Linux).

The real engine (`backend/desktop.py`) on real PostgreSQL, as the app
starts it, where ordinary use goes wrong:

- the window closed while ÆHub is still starting;
- the window closed while Aurora is still thinking;
- the database stopping under a running app;
- a crash and a restart of the computer: postmaster.pid naming a process
  number another program now has (never stopped, never "already open");
- a fixed port already taken, no keyring, a data folder it may not write;
- two installations (two users) side by side;
- text in any script, kept across a restart.

Each failure must end in a sentence the window can show, never in a hang
or in Postgres left running. Needs PostgreSQL with pgvector, like the
experience suite.
"""

from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any, Dict

import desktop_harness as harness
import httpx
import pytest

pytestmark = harness.requires_engine()

# A close may take the API's graceful shutdown (10 s) and Postgres's fast stop.
CLOSE_SECONDS = 30


def _frontend(root: Path) -> Path:
    frontend = root / "out"
    frontend.mkdir(parents=True, exist_ok=True)
    (frontend / "index.html").write_text("<!doctype html><title>ÆHub</title>", encoding="utf-8")
    return frontend


def _refused(engine: harness.Engine) -> Dict[str, Any]:
    """Start an engine that must refuse: its one JSON line, exit code 1."""
    process = engine.launch()
    assert process.stdout is not None
    try:
        line = harness.read_line(process.stdout, 120)
        assert process.wait(timeout=60) == 1, line
    finally:
        for pipe in (process.stdin, process.stdout):
            if pipe:
                pipe.close()
    assert line["event"] == "error", line
    return line


# CLOSING AT THE WRONG MOMENT


def test_the_window_closed_while_starting_leaves_nothing_running(tmp_path):
    with harness.FakeModelServer() as model:
        engine = harness.Engine(tmp_path, model, _frontend(tmp_path))
        engine.process = engine.launch()
        # The owner closes the window at once: the engine finishes starting,
        # sees its stdin closed and stops everything, without a word.
        assert engine.close(timeout=180) < 180
        assert not harness.pg_ctl_status(engine.data_dir), "Postgres is still running."

        # The next start is an ordinary one.
        with harness.running_engine(engine), engine.client() as client:
            assert client.get("/api/settings").status_code == 200


def test_the_window_closed_while_aurora_is_thinking(tmp_path):
    with harness.FakeModelServer() as model:
        engine = harness.Engine(tmp_path, model, _frontend(tmp_path))
        with harness.running_engine(engine):
            with engine.client() as client:
                harness.onboard_client(client)
                # The model takes two minutes: the command is still waiting on it.
                model.delay = 120
                asked = threading.Thread(target=_ask_quietly, args=(client,), daemon=True)
                asked.start()
                harness.wait_for(lambda: model.requests or None, 60, "the model to be asked")

                seconds = engine.close(timeout=CLOSE_SECONDS + 30)
                assert seconds < CLOSE_SECONDS, f"Closing took {seconds:.1f} s while a command was running."
                assert not harness.pg_ctl_status(engine.data_dir)
                model.delay = 0
                asked.join(timeout=30)

        # Reopened, the interrupted command is not left "running" for ever.
        with harness.running_engine(engine), engine.client() as client:
            runs = client.get("/api/runs").json()["runs"]
            assert all(run["status"] not in ("running", "waiting_approval") for run in runs), runs


def _ask_quietly(client: httpx.Client) -> None:
    try:
        client.post("/api/orchestrator/ask", data={"text": harness.COMMAND}, timeout=180)
    except httpx.HTTPError:
        pass  # the engine went away under it: expected


def test_the_database_stopping_under_a_running_app(tmp_path):
    with harness.FakeModelServer() as model:
        engine = harness.Engine(tmp_path, model, _frontend(tmp_path))
        with harness.running_engine(engine):
            with engine.client() as client:
                harness.onboard_client(client)
                assert client.post("/api/memory", json={"content": "Kept through a database crash."}).status_code == 201

                # Postgres dies (a crash, an antivirus, the owner in Task Manager).
                stop = subprocess.run(
                    [
                        str(harness.PG_BIN / ("pg_ctl.exe" if sys.platform == "win32" else "pg_ctl")),
                        "stop",
                        "-D",
                        str(engine.data_dir / "pgdata"),
                        "-m",
                        "immediate",
                        "-w",
                    ],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                assert stop.returncode == 0, stop.stderr

                # The app answers at once, with a sentence the page can show,
                # instead of cutting the connection or hanging.
                started = time.monotonic()
                answer = client.get("/api/memory", timeout=60)
                assert answer.status_code == 503, answer.text
                assert "database is not reachable" in answer.json()["detail"]
                assert time.monotonic() - started < 30

            assert engine.close() < CLOSE_SECONDS

        # Next start: Postgres recovers from its log; nothing written is lost.
        with harness.running_engine(engine), engine.client() as client:
            memories = [item["content"] for item in client.get("/api/memory").json()["memories"]]
            assert "Kept through a database crash." in memories


# THE COMPUTER RESTARTED AFTER A CRASH


def test_a_pid_file_naming_another_program_after_a_restart(tmp_path):
    """
    The computer went down with ÆHub open; after the restart the number in
    postmaster.pid belongs to some other program (here: this test). The app
    must start, and must not stop that program.
    """
    with harness.FakeModelServer() as model:
        engine = harness.Engine(tmp_path, model, _frontend(tmp_path))
        with harness.running_engine(engine):
            pass
        pid_file = engine.data_dir / "pgdata" / "postmaster.pid"
        pid_file.write_text(f"{os.getpid()}\n{engine.data_dir / 'pgdata'}\n", encoding="utf-8")

        with harness.running_engine(engine), engine.client() as client:
            assert client.get("/api/settings").status_code == 200
        # Still alive: nothing signalled this process.
        assert harness.pg_ctl_status(engine.data_dir) is False


# WHAT THE SYSTEM DOES NOT GIVE


def test_a_fixed_port_already_taken_is_said(tmp_path):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as taken:
        taken.bind(("127.0.0.1", 0))
        taken.listen(1)
        port = taken.getsockname()[1]
        with harness.FakeModelServer() as model:
            engine = harness.Engine(tmp_path, model, _frontend(tmp_path), env={"AEHUB_DESKTOP_PORT": str(port)})
            refused = _refused(engine)
    assert f"Port {port}" in refused["message"] and "already in use" in refused["message"]
    assert not harness.pg_ctl_status(engine.data_dir)


NO_KEYRING = harness.FAKE_LAUNCHER.replace(
    "def open_store():\n    return FileStore()",
    "def open_store():\n    raise RuntimeError('No system keyring is available: install or unlock it, then open ÆHub again.')",
)


def test_no_keyring_is_said(tmp_path):
    assert NO_KEYRING != harness.FAKE_LAUNCHER
    with harness.FakeModelServer() as model:
        refused = _refused(harness.Engine(tmp_path, model, _frontend(tmp_path), launcher=NO_KEYRING))
    assert "keyring" in refused["message"]


@pytest.mark.skipif(sys.platform == "win32" or os.geteuid() == 0, reason="POSIX permissions, as a normal user")
def test_a_data_folder_it_may_not_write_is_said(tmp_path):
    locked = tmp_path / "locked"
    locked.mkdir()
    locked.chmod(0o500)
    try:
        with harness.FakeModelServer() as model:
            refused = _refused(harness.Engine(tmp_path, model, _frontend(tmp_path), data_dir=locked / "data"))
        assert "ermission" in refused["message"] or "denied" in refused["message"], refused
    finally:
        locked.chmod(0o700)


# SIDE BY SIDE, AND ANY SCRIPT


def test_two_installations_side_by_side(tmp_path):
    """Two users of one computer: two engines, two clusters, two ports, each its own data."""
    with harness.FakeModelServer() as model:
        first = harness.Engine(tmp_path / "anna", model, _frontend(tmp_path))
        second = harness.Engine(tmp_path / "luca", model, _frontend(tmp_path))
        with harness.running_engine(first), harness.running_engine(second):
            assert first.origin != second.origin
            with first.client() as anna, second.client() as luca:
                harness.onboard_client(anna)
                harness.onboard_client(luca)
                assert anna.post("/api/memory", json={"content": "Anna's note."}).status_code == 201
                assert luca.post("/api/memory", json={"content": "Luca's note."}).status_code == 201
                assert [m["content"] for m in anna.get("/api/memory").json()["memories"]] == ["Anna's note."]
                assert [m["content"] for m in luca.get("/api/memory").json()["memories"]] == ["Luca's note."]


def test_text_in_any_script_survives_a_restart(tmp_path):
    text = "Ægir è già qui 😀 — 中文 · ελληνικά · עברית · emoji 🧪"
    with harness.FakeModelServer() as model:
        engine = harness.Engine(tmp_path / "Utente d'Æ", model, _frontend(tmp_path))
        with harness.running_engine(engine), engine.client() as client:
            harness.onboard_client(client)
            assert client.post("/api/memory", json={"content": text}).status_code == 201
        with harness.running_engine(engine), engine.client() as client:
            memories = [item["content"] for item in client.get("/api/memory").json()["memories"]]
            assert memories == [text]
        # The log, written in UTF-8 everywhere, reads back.
        engine.log.read_text(encoding="utf-8")


def test_the_launch_line_is_one_json_object(tmp_path):
    """The window reads exactly one line before it opens: nothing printed by the app may come first."""
    with harness.FakeModelServer() as model:
        engine = harness.Engine(tmp_path, model, _frontend(tmp_path))
        with harness.running_engine(engine):
            assert set(engine.announced) >= {"event", "url", "port", "frontend"}
            json.dumps(engine.announced)
