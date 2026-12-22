"""
@file desktop/scripts/bundle.py
@description Assemble the resources the desktop installer ships (M14, ADR-020).

    python desktop/scripts/bundle.py --pg-root "C:/Program Files/PostgreSQL/17"

Output, in desktop/src-tauri/resources/ (gitignored):

    python/     the CPython interpreter running this script, with a clean
                site-packages holding only backend/requirements-desktop.txt
    backend/    app/, alembic/ and alembic.ini, main.py, desktop.py, acp.py (the
                editors' agent, ADR-098) with the app's version.json, and the
                keyring code of scripts/aehub.py (as aehub_launcher.py)
    frontend/   the static export (frontend/out, AEHUB_STATIC_EXPORT=1)
    docs/       the .md pages of docs/ and the pictures they show, read by
                the in-app documentation and the model's docs tools (ADR-115)
    postgres/   bin/, lib/, share/ of the PostgreSQL install, which must
                already hold pgvector (vector.control)

On Linux, build with Python 3.12 and omit --pg-root. The RPM uses Python and
PostgreSQL 16 from Fedora and includes the backend's Python packages.

Only the standard library is used.
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess  # nosec B404 - runs the bundled interpreter only
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "desktop" / "src-tauri" / "resources"

# Parts of a CPython or PostgreSQL install the app never uses.
SKIP_ALWAYS = {"__pycache__", "*.pyc", "*.pdb"}
SKIP_PYTHON = {"Doc", "include", "libs", "tcl", "Tools", "test", "idlelib", "tkinter", "turtledemo"}
SKIP_POSTGRES = {"doc", "include", "symbols", "pgAdmin 4", "StackBuilder", "*.lib"}


def ignore(names_to_skip: set):
    return shutil.ignore_patterns(*(SKIP_ALWAYS | names_to_skip))


def folder_size(path: Path) -> str:
    total = sum(item.stat().st_size for item in path.rglob("*") if item.is_file())
    return f"{total / 1_000_000:.0f} MB"


def bundle_python(out: Path) -> Path:
    if sys.platform == "linux":
        target = out / "python-packages"
        subprocess.run(  # nosec B603 - runs the build interpreter only
            [
                sys.executable,
                "-I",
                "-m",
                "pip",
                "install",
                "--disable-pip-version-check",
                "--target",
                str(target),
                "-r",
                str(ROOT / "backend" / "requirements-desktop.txt"),
                "keyring==25.7.0",
            ],
            check=True,
        )
        return target

    home = Path(sys.base_prefix)
    target = out / "python"
    shutil.copytree(home, target, ignore=ignore(SKIP_PYTHON))

    # Whatever the build machine installed stays behind: a fresh pip, then
    # exactly the desktop requirements.
    site_packages = target / "Lib" / "site-packages"
    shutil.rmtree(site_packages, ignore_errors=True)
    site_packages.mkdir(parents=True)

    python = target / ("python.exe" if sys.platform == "win32" else "bin/python3")
    run = [str(python), "-I", "-m"]
    subprocess.run([*run, "ensurepip", "--upgrade"], check=True)  # nosec B603
    subprocess.run(  # nosec B603
        [
            *run,
            "pip",
            "install",
            "--no-warn-script-location",
            "--disable-pip-version-check",
            "-r",
            str(ROOT / "backend" / "requirements-desktop.txt"),
        ],
        check=True,
    )
    return target


def bundle_backend(out: Path) -> Path:
    target = out / "backend"
    shutil.copytree(ROOT / "backend" / "app", target / "app", ignore=ignore(set()))
    # The schema revisions: the engine runs `alembic upgrade head` at every
    # start, so an update keeps the user's data (D1, ADR-031).
    shutil.copytree(ROOT / "backend" / "alembic", target / "alembic", ignore=ignore(set()))

    for name in ("main.py", "desktop.py", "acp.py", "requirements-desktop.txt", "alembic.ini"):
        shutil.copy2(ROOT / "backend" / name, target / name)

    # The version acp.py tells an editor (agentInfo): tauri.conf.json is not shipped.
    conf = json.loads((ROOT / "desktop" / "src-tauri" / "tauri.conf.json").read_text(encoding="utf-8"))
    (target / "version.json").write_text(json.dumps({"version": conf["version"]}), encoding="utf-8")

    shutil.copy2(ROOT / "scripts" / "aehub.py", target / "aehub_launcher.py")
    return target


# What the in-app documentation reads (app/manual/library.py); nothing else of docs/.
DOC_SUFFIXES = {".md", ".png", ".jpg", ".jpeg", ".gif", ".webp"}


def bundle_docs(out: Path) -> Path:
    """docs/ beside backend/: library.root() finds it at resources/docs."""
    source = ROOT / "docs"
    target = out / "docs"
    for path in sorted(source.rglob("*")):
        if path.is_file() and not path.is_symlink() and path.suffix.lower() in DOC_SUFFIXES:
            destination = target / path.relative_to(source)
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, destination)
    return target


def bundle_frontend(out: Path) -> Path:
    source = ROOT / "frontend" / "out"

    if not (source / "index.html").is_file():
        raise SystemExit("frontend/out is missing: build it with AEHUB_STATIC_EXPORT=1 npm run build")

    target = out / "frontend"
    shutil.copytree(source, target)
    return target


def bundle_postgres(out: Path, pg_root: Path) -> Path:
    if not list((pg_root / "share").rglob("vector.control")):
        raise SystemExit(f"pgvector is not installed in {pg_root}: build it first (nmake /F Makefile.win install)")

    target = out / "postgres"

    for part in ("bin", "lib", "share"):
        shutil.copytree(pg_root / part, target / part, ignore=ignore(SKIP_POSTGRES))

    return target


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--pg-root", help="Windows PostgreSQL install with pgvector")
    parser.add_argument("--out", default=str(OUT))
    args = parser.parse_args()
    if sys.platform == "win32" and not args.pg_root:
        parser.error("--pg-root is required on Windows")
    if sys.platform == "linux" and sys.version_info[:2] != (3, 12):
        parser.error("the Linux RPM requires Python 3.12")

    out = Path(args.out)
    shutil.rmtree(out, ignore_errors=True)
    out.mkdir(parents=True)

    bundled = {
        "frontend": bundle_frontend(out),
        "backend": bundle_backend(out),
        "docs": bundle_docs(out),
        "python": bundle_python(out),
    }
    if args.pg_root:
        bundled["postgres"] = bundle_postgres(out, Path(args.pg_root))

    for name, built in bundled.items():
        print(f"{name:9} {folder_size(built):>8}  {built}")

    print(f"{'total':9} {folder_size(out):>8}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
