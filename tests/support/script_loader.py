"""
@file tests/support/script_loader.py
@description Load fresh project scripts in tests without adding their directories to sys.path.
"""

import importlib.util
import sys
from pathlib import Path
from types import ModuleType

ROOT = Path(__file__).resolve().parents[2]


def load_script(path: Path, *, name: str | None = None, register: bool = False) -> ModuleType:
    """Use a separate module per call. Some dataclasses need the module registered during execution."""
    spec = importlib.util.spec_from_file_location(name or path.stem, path)
    if spec is None or spec.loader is None:
        raise ImportError(f"Cannot load script {path}")
    module = importlib.util.module_from_spec(spec)
    if register:
        sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def release_manifest() -> ModuleType:
    return load_script(ROOT / "desktop" / "scripts" / "release_manifest.py")
