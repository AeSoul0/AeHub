"""
@file tests/unit/test_perf.py
@description Z9 (ADR-076): the performance measure. ÆHub's own time stays
within its share of each Z1 promise, alone and with 10 commands together,
the first command after start loads no local model, the memory is under
its ceiling; the gate catches each kind of breach; the launcher's `perf`
reads the containers and the real commands' times.
"""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from pathlib import Path

from app.evaluation import perf

ROOT = Path(__file__).resolve().parents[2]


def run_in_own_process(folder: Path, concurrent: int) -> dict:
    """The measure as the CI gate runs it: `evals/run_perf.py` in a process of
    its own. Inside pytest the memory would be the whole suite's (every module
    the earlier tests imported), which grew past the ceiling with the suite
    and not with ÆHub."""
    report = folder / "perf.json"
    finished = subprocess.run(
        [sys.executable, str(ROOT / "evals" / "run_perf.py"), "--concurrent", str(concurrent), "--report", str(report)],
        cwd=ROOT / "backend",
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=600,
    )
    assert report.is_file(), finished.stdout + finished.stderr
    return json.loads(report.read_text(encoding="utf-8"))


def test_a_short_measure_keeps_every_promise(tmp_path):
    # As many runs of each class as the CI gate (CI-002): with 2, the "95th
    # percentile" was the slower of two samples, and one slow moment of a
    # shared Windows runner (1.04 s against 1.0 s) failed the test. The
    # promise is unchanged; only the statistic is the gate's.
    report = run_in_own_process(tmp_path, concurrent=4)

    assert perf.verdict(report) == []
    assert set(report["times"]["alone"]) == {"instant", "simple", "tools", "agentic"}
    assert report["times"]["under_load"]["commands"] == 4
    assert report["cold_start"]["models_loaded"] == []
    assert report["memory"]["rss_mb"] > 0 and report["cpu"]["per_command_ms"] > 0
    assert "cold start" in perf.format_report(report)
    # Every timer the measure set is gone (each instant sample checks it set
    # one): none fills the places of the owner's reminders.
    assert report["timers_left"] == 0


def test_the_measure_s_database_file_does_not_flush_at_every_commit():
    """
    The commands at the same time share a SQLite file: in WAL mode, without a
    flush to the disk at every commit, which on Windows cost an agentic run
    about a second of what the measure called ÆHub's own time (CI-002).
    """
    from sqlalchemy import text

    from app.core import db
    from app.evaluation.engine import EvalSkill, eval_environment

    with eval_environment(EvalSkill({}), concurrent=True):
        with db.SessionLocal() as session:
            assert session.execute(text("PRAGMA journal_mode")).scalar() == "wal"
            # 1 is NORMAL (2 is FULL, the default).
            assert session.execute(text("PRAGMA synchronous")).scalar() == 1


def test_the_gate_catches_each_breach():
    fine = {"median": 0.01, "p95": 0.01, "max": 0.01, "count": 1}
    report = {
        "times": {
            "alone": {"instant": fine, "simple": {**fine, "p95": 0.5}, "tools": fine, "agentic": fine},
            "under_load": {"commands": 10, "classes": {"agentic": {**fine, "max": 6.0}}},
        },
        "cold_start": {"first_command_seconds": 2.0, "models_loaded": ["whisper base"]},
        "memory": {"rss_mb": 900.0, "growth_mb": 200.0},
    }

    problems = perf.verdict(report)

    assert any(problem.startswith("simple: ÆHub's own time 0.5 s") for problem in problems)
    assert any(problem.startswith("agentic under load") for problem in problems)
    assert any("first command after start" in problem for problem in problems)
    assert any("whisper base" in problem for problem in problems)
    assert any("over the ceiling" in problem for problem in problems)
    assert any("grew 200.0 MB" in problem for problem in problems)
    # An instant command has no model: all of its promise is ÆHub's.
    assert perf.own_budget("instant") == 0.3 and perf.own_budget("simple") == 0.3


def _launcher():
    spec = importlib.util.spec_from_file_location("aehub_launcher_perf", ROOT / "scripts" / "aehub.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_launcher_reads_the_containers_and_the_real_times(monkeypatch):
    aehub = _launcher()

    def run(command, **kwargs):
        if command[:3] == ["docker", "compose", "ps"]:
            return subprocess.CompletedProcess(command, 0, stdout="abc\ndef\n")
        assert command[:3] == ["docker", "stats", "--no-stream"] and command[-2:] == ["abc", "def"]
        return subprocess.CompletedProcess(command, 0, stdout="aehub-backend-1\t310MiB / 7.7GiB\t2.5%\n")

    monkeypatch.setattr(aehub.subprocess, "run", run)
    assert aehub.container_usage() == ["  aehub-backend-1              RAM 310MiB / 7.7GiB          CPU 2.5%"]

    calls = []

    def api(path, cookie="", body=None):
        calls.append((path, cookie, body))
        if path == "/api/auth/login":
            return {"status": "ok"}, "aehub_session_token=t"
        classes = {
            "instant": {"count": 0},
            "simple": {"count": 3, "total_p95": 2.1, "visible_p95": 0.9, "within": True},
            "tools": {"count": 1, "total_p95": 7.0, "visible_p95": 3.0, "within": False},
            "agentic": {"count": 0},
        }
        return {"commands": 4, "classes": classes, "voice": {"count": 2, "p95": 1.8}}, ""

    monkeypatch.setattr(aehub, "_api", api)
    lines = aehub.live_timings("the-key")

    assert calls[0] == ("/api/auth/login", "", {"key": "the-key"})
    assert calls[1] == ("/api/system/timings", "aehub_session_token=t", None)
    assert "within the promise" in lines[2] and "OVER the promise" in lines[3]
    assert lines[1] == "  instant   no commands yet" and "first word p95 1.8 s" in lines[-1]
    # The key is sent, never printed.
    assert not any("the-key" in line for line in lines)
