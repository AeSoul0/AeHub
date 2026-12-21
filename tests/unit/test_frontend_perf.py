"""
@file tests/unit/test_frontend_perf.py
@description Z9 (ADR-077): the frontend weight check reads what each
prerendered page loads at once, gzip-compressed, and fails a page over a
ceiling or one that names the ONNX runtime's .wasm at load.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("check_frontend_perf", ROOT / "scripts" / "check_frontend_perf.py")
check = importlib.util.module_from_spec(spec)
spec.loader.exec_module(check)


def _build(tmp_path: Path, page_html: str, script_bytes: bytes) -> Path:
    next_dir = tmp_path / ".next"
    (next_dir / "server" / "app" / "control-plane").mkdir(parents=True)
    (next_dir / "static" / "chunks").mkdir(parents=True)
    (next_dir / "static" / "chunks" / "a.js").write_bytes(script_bytes)
    (next_dir / "static" / "chunks" / "s.css").write_bytes(bytes(range(256)) * 20)
    (next_dir / "server" / "app" / "control-plane" / "runs.html").write_text(page_html, encoding="utf-8")
    (next_dir / "server" / "app" / "_global-error.html").write_text("", encoding="utf-8")
    return next_dir


def test_a_page_is_weighed_as_the_browser_receives_it(tmp_path):
    html = '<link href="/_next/static/chunks/s.css"><script src="/_next/static/chunks/a.js"></script>'
    pages = check.bundle_report(_build(tmp_path, html, b"x" * 50_000))

    assert list(pages) == ["control-plane/runs"]
    # 50 KB of one letter compress to almost nothing: the gzip size counts.
    assert pages["control-plane/runs"]["js_kb"] < 1 and pages["control-plane/runs"]["css_kb"] > 0
    assert check.bundle_problems(pages) == []


def test_a_heavy_page_or_a_wasm_at_load_fails(tmp_path):
    html = '<script src="/_next/static/chunks/a.js"></script><link rel="preload" href="/x/ort.wasm">'
    pages = check.bundle_report(_build(tmp_path, html, bytes(range(256)) * 2000))
    pages["control-plane/runs"]["js_kb"] = check.JS_CEILING_KB + 1

    problems = check.bundle_problems(pages)

    assert any("of JavaScript at load" in problem for problem in problems)
    assert any(".wasm" in problem for problem in problems)
    assert check.bundle_problems({}) == ["no prerendered page found: run npm run build first"]


def test_the_phone_is_the_same_on_a_slower_machine():
    # Lighthouse's own calibration (docs/throttling.md): a fast desktop is
    # slowed 4 times, a low-end one about 2, and never below 1.
    assert check.cpu_slowdown(1800) == 4.0
    assert check.cpu_slowdown(1000) == 2.2
    assert check.cpu_slowdown(300) == 1.0
