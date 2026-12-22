"""
@file desktop/scripts/release_manifest.py
@description Create latest.json for the Windows, Fedora and Ubuntu/Debian Tauri installers.

The installed app reads it from the latest GitHub Release and accepts the
installer only if its minisign signature (the .sig next to it, made with the
updater's private key in CI) matches the public key in tauri.conf.json.
Only the standard library is used.

The notes the app shows before it asks to install come from
`docs/releases/<version>.md` when the release has one (`--notes`): its
bullet points, as plain text, without the install table. Without it, the
notes are just "ÆHub v1.2.3" and the app shows none.
"""

from __future__ import annotations

import argparse
import base64
import json
import re
import subprocess  # nosec B404 - invokes minisign on the CI artifacts
import sys
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import quote

REPOSITORY = "AeSoul0/-Hub"
# What the update dialog has room for; the rest is on the release page.
NOTES_LINES = 12
NOTES_CHARS = 1200
# Sections of the release notes that are not news: how to install.
NOT_NEWS = {"install", "installation", "installazione", "checksums"}


def signed_installer(tag: str, bundle: Path, pattern: str, public_key: str | None) -> dict[str, str]:
    installers = sorted(bundle.glob(pattern))

    if len(installers) != 1:
        raise SystemExit(f"Expected one {pattern} in {bundle}, found {[path.name for path in installers]}")

    installer = installers[0]
    signature = installer.with_name(installer.name + ".sig")

    value = signature.read_text(encoding="utf-8").strip() if signature.is_file() else ""
    if not value:
        raise SystemExit(f"{signature.name} is missing or empty: build with the updater's signing key")

    if public_key is not None:
        with tempfile.TemporaryDirectory() as folder:
            key_file = Path(folder) / "key.pub"
            sig_file = Path(folder) / "package.minisig"
            key_file.write_bytes(base64.b64decode(public_key, validate=True))
            sig_file.write_bytes(base64.b64decode(value, validate=True))
            subprocess.run(  # nosec B603, B607 - minisign from the CI runner
                ["minisign", "-Vm", str(installer), "-p", str(key_file), "-x", str(sig_file)], check=True
            )

    return {
        "signature": value,
        "url": f"https://github.com/{REPOSITORY}/releases/download/{tag}/{quote(installer.name)}",
    }


def plain_notes(markdown: str, lines: int = NOTES_LINES, chars: int = NOTES_CHARS) -> str:
    """
    The release notes' bullet points as plain text for the update dialog:
    no Markdown marks, no pull request numbers, no install section; at most
    `lines` points and `chars` characters, ending in "…" when cut.
    """
    points: list[str] = []
    section = ""
    for raw in markdown.splitlines():
        line = raw.strip()
        heading = re.match(r"#{1,6}\s+(.*)", line)
        if heading:
            section = heading.group(1).strip().lower()
            continue
        if section in NOT_NEWS:
            continue
        bullet = re.match(r"[*+-]\s+(.*)", line)
        if not bullet:
            continue
        text = bullet.group(1)
        text = re.sub(r"\s*\((?:#\d+(?:,\s*)?)+\)\s*$", "", text)  # " (#273)" or " (#1, #2)"
        text = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", text)  # [text](link) -> text
        text = re.sub(r"(\*\*|__|`)", "", text)
        text = re.sub(r"\s+", " ", text).strip()
        if text:
            points.append(f"• {text}")

    kept: list[str] = []
    for point in points[:lines]:
        if len("\n".join([*kept, point])) > chars:
            break
        kept.append(point)
    if not kept and points:
        # One point longer than the room: cut it, at a word.
        kept = [points[0][: chars - 1].rsplit(" ", 1)[0]]
    more = len(kept) < len(points) or (bool(kept) and kept[0] != points[0])
    return "\n".join(kept) + ("\n…" if more else "")


def manifest(
    tag: str, bundle: Path, linux_bundle: Path | None = None, public_key: str | None = None, notes: Path | None = None
) -> dict:
    if not re.fullmatch(r"v[0-9]+\.[0-9]+\.[0-9]+", tag):
        raise SystemExit(f"Expected a release tag like v1.0.0, got {tag!r}")

    platforms = {"windows-x86_64": signed_installer(tag, bundle, "*-setup.exe", public_key)}
    if linux_bundle is not None:
        platforms["linux-x86_64-rpm"] = signed_installer(tag, linux_bundle, "*.rpm", public_key)
        # The .deb since 1.0.2 (ADR-095): an older bundle without one has only the RPM.
        if list(linux_bundle.glob("*.deb")):
            platforms["linux-x86_64-deb"] = signed_installer(tag, linux_bundle, "*.deb", public_key)

    return {
        "version": tag[1:],
        "notes": (plain_notes(notes.read_text(encoding="utf-8")) if notes and notes.is_file() else "") or f"ÆHub {tag}",
        "pub_date": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "platforms": platforms,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Write latest.json for the Tauri updater")
    parser.add_argument("--tag", required=True)
    parser.add_argument("--bundle", required=True)
    parser.add_argument("--linux-bundle", type=Path, required=True)
    parser.add_argument("--tauri-config", type=Path, required=True)
    parser.add_argument("--notes", type=Path, help="the release notes (docs/releases/<version>.md), if any")
    parser.add_argument("--out", default="latest.json")
    args = parser.parse_args()

    config = json.loads(args.tauri_config.read_text(encoding="utf-8"))
    update = manifest(
        args.tag, Path(args.bundle), args.linux_bundle, config["plugins"]["updater"]["pubkey"], args.notes
    )
    Path(args.out).write_text(json.dumps(update, indent=2) + "\n", encoding="utf-8")
    print(f"wrote {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
