"""
@file tests/support/update_shell.py
@description Shared paths, Rust source checks and standalone probes for the desktop update window.
"""

import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SHELL = ROOT / "desktop" / "src-tauri"
MODULE = SHELL / "src" / "update_progress.rs"
MAIN = SHELL / "src" / "main.rs"
CONF = SHELL / "tauri.conf.json"
UI = ROOT / "desktop" / "ui"
PAGE = UI / "update.html"
SCRIPT = UI / "update.js"
EXE = ".exe" if os.name == "nt" else ""


def rust_function(source: str, name: str) -> str:
    """Stop before the next top-level function or its documentation."""
    start = source.index(f"fn {name}(")
    ends = [source.find(marker, start + 1) for marker in ("\nfn ", "\n///")]
    return source[start : min((pos for pos in ends if pos >= 0), default=len(source))]


def _rustc(*, required: bool = False) -> str:
    compiler = shutil.which("rustc")
    if compiler:
        return compiler
    if required:
        pytest.fail("rustc is not installed")
    pytest.skip("rustc is not installed")


def _compile(compiler: str, source: Path, binary: Path, *flags: str) -> None:
    build = subprocess.run(
        [compiler, "--edition", "2021", *flags, str(source), "-o", str(binary)],
        capture_output=True,
        check=False,
        text=True,
        timeout=300,
    )
    assert build.returncode == 0, build.stderr


def run_update_tests(folder: Path) -> str:
    binary = folder / f"update_progress_tests{EXE}"
    _compile(_rustc(), MODULE, binary, "--test")
    run = subprocess.run([str(binary)], capture_output=True, text=True, timeout=120, check=False)
    assert run.returncode == 0, run.stdout + run.stderr
    return run.stdout


def probe_lines(tmp_path_factory, name: str, program: str, *, required: bool = False) -> list[str]:
    """Compile the real module into a small program and keep each UTF-8 payload on its own line."""
    compiler = _rustc(required=required)
    folder = tmp_path_factory.mktemp(name)
    source = folder / "probe.rs"
    source.write_text(program.format(module=MODULE.as_posix()), encoding="utf-8")
    binary = folder / f"probe{EXE}"
    _compile(compiler, source, binary)
    run = subprocess.run([str(binary)], capture_output=True, timeout=60, check=False)
    assert run.returncode == 0, run.stderr
    return run.stdout.decode("utf-8").splitlines()
