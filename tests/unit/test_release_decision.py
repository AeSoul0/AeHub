"""
@file tests/unit/test_release_decision.py
@description When main deserves a release, and which version (ADR-090).
"""

from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "release_decision.py"
_spec = importlib.util.spec_from_file_location("release_decision", SCRIPT)
rd = importlib.util.module_from_spec(_spec)  # type: ignore[arg-type]
sys.modules["release_decision"] = rd
_spec.loader.exec_module(rd)  # type: ignore[union-attr]


def _log(*commits: tuple) -> list:
    text = ""
    for subject, files in commits:
        text += f"@@{subject}\n" + "".join(f"{status}\t{path}\n" for status, path in files) + "\n"
    return rd.parse_log(text)


def test_only_docs_tests_and_ci_never_release():
    commits = _log(
        ("Docs in English", [("M", "docs/user/guide.md"), ("A", "docs/adr/ADR-091-X.md")]),
        ("Tests for the cache", [("M", "tests/unit/test_cache.py"), ("M", "frontend/tests/runs.test.tsx")]),
        ("CI: pin an action", [("M", ".github/workflows/ci.yml")]),
        ("Readme of the desktop", [("M", "desktop/README.md")]),
    )
    decision = rd.decide("v1.0.1", commits, days_since_last=30)
    assert decision.release is False and "nothing that ships" in decision.reason


def test_dev_only_dependency_bumps_do_not_ship():
    commits = _log(
        ("build(deps-dev): bump vitest from 5.1.1 to 5.1.2 in /frontend", [("M", "frontend/package-lock.json")])
    )
    assert rd.decide("v1.0.1", commits, 30).release is False
    runtime = _log(("build(deps): bump next in /frontend", [("M", "frontend/package-lock.json")]))
    assert rd.decide("v1.0.1", runtime, 30).release is True


def test_a_no_release_commit_waits_for_the_next_release():
    icon = ("Use the app's icon as the pages' favicon [No Release] (#254)", [("A", "frontend/src/app/favicon.ico")])
    assert rd.decide("v1.0.0", _log(icon), 30).release is False
    fix = ("Fix the voice timeout (#255)", [("M", "backend/app/voice/stt.py")])
    decision = rd.decide("v1.0.0", _log(icon, fix), 30)
    assert decision.release is True and decision.version == "1.0.1"
    assert "1 shipped change(s)" in decision.reason


def test_a_shipped_change_waits_for_the_cadence_unless_security_or_forced():
    commits = _log(("Style the dropdowns", [("M", "frontend/src/components/ui/Select.tsx")]))
    waiting = rd.decide("v1.0.1", commits, days_since_last=0.5)
    assert waiting.release is False and "wait" in waiting.reason

    due = rd.decide("v1.0.1", commits, days_since_last=rd.MIN_DAYS)
    assert (due.release, due.version) == (True, "1.0.2")

    assert rd.decide("v1.0.1", commits, 0.5, force=True).release is True

    fix = _log(("Fix a security hole in the MCP bridge", [("M", "backend/app/skills/mcp_bridge.py")]))
    urgent = rd.decide("v1.0.1", fix, 0.1)
    assert urgent.release is True and "security" in urgent.reason


def test_a_new_adr_makes_a_minor_and_the_config_can_choose_higher():
    commits = _log(("Device access (ADR-089)", [("M", "backend/app/api/auth.py"), ("A", "docs/adr/ADR-089-Remote.md")]))
    assert rd.decide("v1.0.1", commits, 5).version == "1.1.0"

    patch = _log(("Fix a label", [("M", "frontend/src/lib/i18n.tsx")]))
    assert rd.decide("v1.0.1", patch, 5).version == "1.0.2"
    # tauri.conf.json names a higher version: the owner's choice wins.
    assert rd.decide("v1.0.1", patch, 5, configured="2.0.0").version == "2.0.0"
    # A lower or equal one is ignored: a tag never goes backwards.
    assert rd.decide("v1.0.1", patch, 5, configured="1.0.1").version == "1.0.2"
    # An edited ADR is not a new decision.
    edited = _log(("Fix ADR typo", [("M", "docs/adr/ADR-089-Remote.md"), ("M", "backend/app/api/auth.py")]))
    assert rd.decide("v1.0.1", edited, 5).version == "1.0.2"
    # An ADR about CI or docs only, next to a small fix, is not a feature of the app.
    ci_adr = patch + _log(
        ("Automatic releases (ADR-090)", [("A", "docs/adr/ADR-090-X.md"), ("A", ".github/workflows/release.yml")])
    )
    assert rd.decide("v1.0.1", ci_adr, 5).version == "1.0.2"


def test_fixes_and_bumps_are_a_patch():
    commits = _log(
        ("Fix the voice switch", [("M", "frontend/src/components/nucleo/CommandDock.tsx")]),
        ("build(deps): bump next in /frontend", [("M", "frontend/package.json"), ("M", "frontend/package-lock.json")]),
        ("fix(api): reject an empty device name", [("M", "backend/app/api/access_devices.py")]),
    )
    decision = rd.decide("v1.4.2", commits, 5, size=300)
    assert decision.version == "1.4.3" and "patch" in decision.reason


def test_something_new_is_a_minor_and_says_why():
    new_things = {
        "feat(voice): wake word": [("M", "backend/app/voice/wake.py")],
        "Notifications inbox": [("A", "backend/alembic/versions/0009_inbox.py")],
        "Session API": [("A", "backend/app/api/session.py")],
        "Devices page": [("A", "frontend/src/app/control-plane/devices/page.tsx")],
        "Calendar skill": [("A", "backend/app/skills/calendar_skill.py")],
        "Polish the dropdowns [minor]": [("M", "frontend/src/components/ui/Select.tsx")],
    }
    for subject, files in new_things.items():
        decision = rd.decide("v1.0.4", _log((subject, files)), 5)
        assert decision.version == "1.1.0", subject
        assert "minor" in decision.reason, subject
    # A new file that is not a feature (a helper, a test) stays a patch.
    helper = _log(("Split a helper", [("A", "backend/app/core/text_utils.py"), ("A", "tests/unit/test_text.py")]))
    assert rd.decide("v1.0.4", helper, 5).version == "1.0.5"


def test_a_large_change_is_a_minor_and_lockfiles_do_not_count():
    commits = _log(("Rework the run view", [("M", "frontend/src/components/runs/RunView.tsx")]))
    numstat = (
        "1500\t700\tfrontend/src/components/runs/RunView.tsx\n"
        "9000\t9000\tfrontend/package-lock.json\n"
        "3000\t0\ttests/unit/test_runs.py\n"
        "800\t0\tdocs/user/guide.md\n"
        "-\t-\tfrontend/public/icon.png\n"
    )
    size = rd.parse_numstat(numstat)
    assert size == 2200
    large = rd.decide("v1.2.3", commits, 5, size=size)
    assert large.version == "1.3.0" and "2200 shipped lines" in large.reason
    assert rd.decide("v1.2.3", commits, 5, size=rd.MINOR_LINES - 1).version == "1.2.4"
    # Renames count by their new path.
    assert rd.parse_numstat("10\t5\tbackend/app/{old.py => new.py}\n4\t0\ttests/{a.py => b.py}\n") == 15


def test_a_major_only_when_asked():
    big = _log(
        ("feat: new engine [major]", [("M", "backend/app/core/orchestrator.py")]),
        ("Remove the old API", [("D", "backend/app/api/legacy.py")]),
    )
    assert rd.decide("v1.7.3", big, 5).version == "2.0.0"
    # Even a huge feature is a minor without the marker.
    huge = _log(("feat!: rewrite the engine", [("M", "backend/app/core/orchestrator.py")]))
    assert rd.decide("v1.7.3", huge, 5, size=50_000).version == "1.8.0"
    # The marker on a commit that ships nothing does not count.
    docs = _log(("Plan v2 [major]", [("M", "docs/roadmap.md")])) + _log(
        ("Fix a label", [("M", "frontend/src/lib/i18n.tsx")])
    )
    assert rd.decide("v1.7.3", docs, 5).version == "1.7.4"


def test_the_first_release_and_renames():
    commits = _log(("Move the engine", [("R100", "backend/app/old.py\tbackend/app/new.py")]))
    assert commits[0].files == [("R", "backend/app/new.py")]
    assert rd.decide(None, commits, 1e9).version == "0.0.1"


def test_the_command_line_writes_github_outputs(tmp_path):
    log = tmp_path / "changes.txt"
    log.write_text("@@Fix the voice switch\nM\tfrontend/src/components/nucleo/CommandDock.tsx\n", encoding="utf-8")
    config = tmp_path / "tauri.conf.json"
    config.write_text('{"version": "1.0.2"}', encoding="utf-8")
    out = subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "--last-tag",
            "v1.0.1",
            "--days",
            "3",
            "--log",
            str(log),
            "--tauri-config",
            str(config),
        ],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.splitlines()
    assert out[0] == "release=true" and out[1] == "version=1.0.2" and out[2].startswith("reason=")

    sizes = tmp_path / "sizes.txt"
    sizes.write_text("2400\t100\tfrontend/src/components/nucleo/CommandDock.tsx\n", encoding="utf-8")
    out = subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "--last-tag",
            "v1.0.1",
            "--days",
            "3",
            "--log",
            str(log),
            "--numstat",
            str(sizes),
        ],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.splitlines()
    assert out[1] == "version=1.1.0" and "2500 shipped lines" in out[2]
