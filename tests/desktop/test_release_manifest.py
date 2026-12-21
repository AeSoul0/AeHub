"""
@file tests/desktop/test_release_manifest.py
@description M15: latest.json, the manifest installed apps poll for updates.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from script_loader import release_manifest

CONF = Path(__file__).resolve().parents[2] / "desktop" / "src-tauri" / "tauri.conf.json"


def test_manifest_points_to_the_signed_installer(tmp_path):
    (tmp_path / "AEHub_1.0.0_x64-setup.exe").write_bytes(b"MZ")
    (tmp_path / "AEHub_1.0.0_x64-setup.exe.sig").write_text("c2lnbmF0dXJl\n", encoding="utf-8")

    manifest = release_manifest().manifest("v1.0.0", tmp_path)

    assert manifest["version"] == "1.0.0"
    windows = manifest["platforms"]["windows-x86_64"]
    assert windows["signature"] == "c2lnbmF0dXJl"
    assert windows["url"] == "https://github.com/AeSoul0/-Hub/releases/download/v1.0.0/AEHub_1.0.0_x64-setup.exe"


def test_unsigned_installer_is_refused(tmp_path):
    (tmp_path / "AEHub_1.0.0_x64-setup.exe").write_bytes(b"MZ")

    with pytest.raises(SystemExit, match="signing key"):
        release_manifest().manifest("v1.0.0", tmp_path)


def test_manifest_routes_fedora_to_the_signed_rpm(tmp_path):
    (tmp_path / "AEHub_1.0.1_x64-setup.exe").touch()
    (tmp_path / "AEHub_1.0.1_x64-setup.exe.sig").write_text("windows-signature", encoding="utf-8")
    (tmp_path / "AEHub-1.0.1-1.x86_64.rpm").touch()
    signature = tmp_path / "AEHub-1.0.1-1.x86_64.rpm.sig"
    signature.write_text("fedora-signature", encoding="utf-8")

    platforms = release_manifest().manifest("v1.0.1", tmp_path, tmp_path)["platforms"]
    assert platforms["windows-x86_64"]["signature"] == "windows-signature"
    assert platforms["linux-x86_64-rpm"] == {
        "signature": "fedora-signature",
        "url": "https://github.com/AeSoul0/-Hub/releases/download/v1.0.1/AEHub-1.0.1-1.x86_64.rpm",
    }

    signature.unlink()
    with pytest.raises(SystemExit, match="signing key"):
        release_manifest().manifest("v1.0.1", tmp_path, tmp_path)


def test_manifest_routes_ubuntu_to_the_signed_deb(tmp_path):
    for name, signature in (
        ("AEHub_1.0.2_x64-setup.exe", "windows-signature"),
        ("AEHub-1.0.2-1.x86_64.rpm", "fedora-signature"),
        ("AEHub_1.0.2_amd64.deb", "ubuntu-signature"),
    ):
        (tmp_path / name).touch()
        (tmp_path / f"{name}.sig").write_text(signature, encoding="utf-8")

    platforms = release_manifest().manifest("v1.0.2", tmp_path, tmp_path)["platforms"]

    assert platforms["linux-x86_64-deb"] == {
        "signature": "ubuntu-signature",
        "url": "https://github.com/AeSoul0/-Hub/releases/download/v1.0.2/AEHub_1.0.2_amd64.deb",
    }
    assert platforms["linux-x86_64-rpm"]["signature"] == "fedora-signature"

    # An unsigned .deb is refused like an unsigned RPM: no app would accept it.
    (tmp_path / "AEHub_1.0.2_amd64.deb.sig").unlink()
    with pytest.raises(SystemExit, match="signing key"):
        release_manifest().manifest("v1.0.2", tmp_path, tmp_path)


def test_an_older_linux_bundle_without_a_deb_still_has_its_rpm(tmp_path):
    for name in ("AEHub_1.0.1_x64-setup.exe", "AEHub-1.0.1-1.x86_64.rpm"):
        (tmp_path / name).touch()
        (tmp_path / f"{name}.sig").write_text("signature", encoding="utf-8")

    platforms = release_manifest().manifest("v1.0.1", tmp_path, tmp_path)["platforms"]

    assert set(platforms) == {"windows-x86_64", "linux-x86_64-rpm"}


def test_the_app_checks_updates_against_a_pinned_key():
    conf = json.loads(CONF.read_text(encoding="utf-8"))
    updater = conf["plugins"]["updater"]

    assert updater["pubkey"].strip()
    assert updater["requireSignedVersion"] is True
    assert updater["endpoints"] == ["https://github.com/AeSoul0/-Hub/releases/latest/download/latest.json"]
    # Never a plain-HTTP endpoint.
    assert all(endpoint.startswith("https://") for endpoint in updater["endpoints"])
