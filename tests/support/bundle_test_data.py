"""
@file tests/support/bundle_test_data.py
@description Installer paths and isolated Python checks for the packaged engine and manual.
"""

import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path
from types import ModuleType

ROOT = Path(__file__).resolve().parents[2]
BUNDLE_SCRIPT = ROOT / "desktop" / "scripts" / "bundle.py"
# The per-user Windows install with a 20-character user name.
WINDOWS_RESOURCES = "C:\\Users\\" + "u" * 20 + "\\AppData\\Local\\AEHub\\resources\\"
WINDOWS_MAX_PATH = 260


def bundle_module() -> ModuleType:
    spec = importlib.util.spec_from_file_location("desktop_bundle", BUNDLE_SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def run_in_bundle(backend: Path, cwd: Path, script: str, *, clear_docs: bool = False) -> dict:
    """Run only the installed sources and read the last line as ASCII-safe JSON on Windows."""
    script = f"import importlib, json, sys\nsys.path.insert(0, {str(backend)!r})\n{script}"
    environment = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}
    environment.pop("PYTHONPATH", None)
    if clear_docs:
        environment.pop("AEHUB_DOCS_DIR", None)
    done = subprocess.run(  # noqa: S603 - the test's own interpreter
        [sys.executable, "-I", "-c", script],
        cwd=cwd,
        env=environment,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=180,
        check=False,
    )
    assert done.returncode == 0, done.stderr[-2000:]
    return json.loads(done.stdout.strip().splitlines()[-1])
