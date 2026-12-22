"""
@file tests/unit/test_ci_workflow.py
@description How ci.yml and the workflows it calls fit together. ci.yml
keeps the triggers, the cancellation of superseded runs and every condition;
the jobs live in smaller called workflows (ci-*.yml, desktop-*.yml). The
release path (ADR-090): on a version tag the four test jobs are skipped and
`tested` checks them instead; GitHub skips by default every job with a
skipped job anywhere above it, so each job after them must say when it runs
(`!cancelled()`), or the release is silently never published. These jobs run
only on a tag, which no pull request exercises: this reads the workflows.
"""

from __future__ import annotations

from pathlib import Path
from typing import Dict, Set

import yaml
from script_loader import ROOT, load_script

WORKFLOWS = ROOT / ".github" / "workflows"


def _load(name: str) -> dict:
    return yaml.safe_load((WORKFLOWS / name).read_text(encoding="utf-8"))


def _triggers(workflow: dict) -> dict:
    # YAML 1.1 reads the key `on` as True.
    triggers = workflow.get("on", workflow.get(True))
    return {triggers: None} if isinstance(triggers, str) else dict(triggers)


CI = _load("ci.yml")
JOBS: Dict[str, dict] = CI["jobs"]
# The four test jobs, as ci.yml calls them (on a tag they are skipped).
TESTS = {"build-and-test", "docker-images", "windows"}
RELEASE = {"tested", "desktop-windows", "linux-installer", "publish"}
# Each caller job of ci.yml and the jobs of the workflow it calls.
CALLED: Dict[str, Dict[str, dict]] = {
    name: _load(Path(job["uses"]).name)["jobs"] for name, job in JOBS.items() if "uses" in job
}
# Every job that runs, by its own name, wherever it is defined.
ALL_JOBS: Dict[str, dict] = {name: job for name, job in JOBS.items() if "uses" not in job}
for called in CALLED.values():
    ALL_JOBS.update(called)


def _needs(name: str) -> Set[str]:
    needs = JOBS[name].get("needs", [])
    return {needs} if isinstance(needs, str) else set(needs)


def _above(name: str) -> Set[str]:
    seen: Set[str] = set()
    todo = list(_needs(name))
    while todo:
        job = todo.pop()
        if job not in seen:
            seen.add(job)
            todo.extend(_needs(job))
    return seen


def _steps(job: str) -> Dict[str, dict]:
    return {step.get("name"): step for step in ALL_JOBS[job]["steps"]}


def test_the_release_jobs_exist():
    assert RELEASE <= set(JOBS)
    assert {"updater-manifest", "desktop-release"} <= set(CALLED["publish"])


def test_ci_yml_stays_small():
    """The point of the split: ci.yml is the order of things, not the steps."""
    assert len((WORKFLOWS / "ci.yml").read_text(encoding="utf-8").splitlines()) < 200
    for name, job in JOBS.items():
        assert "uses" in job or name == "tested", f"{name}: put its steps in a called workflow"


def test_every_called_workflow_is_only_called_from_ci():
    """A called workflow with its own trigger or concurrency would run twice or cancel ci.yml."""
    for caller, job in JOBS.items():
        if "uses" not in job:
            continue
        path = job["uses"]
        assert path.startswith("./.github/workflows/"), caller
        workflow = _load(Path(path).name)
        assert set(_triggers(workflow)) == {"workflow_call"}, path
        assert "concurrency" not in workflow, path
        for name, called in workflow["jobs"].items():
            assert "concurrency" not in called, f"{path}: {name}"
            assert called.get("timeout-minutes"), f"{path}: {name} needs a timeout"


def test_the_gate_and_the_test_jobs_agree():
    """`tested` and release.yml check exactly the test jobs ci.yml runs."""
    test_jobs = set().union(*(CALLED[name] for name in TESTS))
    assert test_jobs == set(load_script(ROOT / "scripts" / "ci_tested.py").REQUIRED)
    assert "scripts/ci_tested.py" in _steps("tested")["The four test jobs succeeded on this commit"]["run"]
    release = _load("release.yml")["jobs"]["decide"]["steps"]
    green = next(step for step in release if step.get("id") == "green")
    assert "scripts/ci_tested.py" in green["run"]


def test_check_names_are_short_and_the_gate_knows_them():
    """
    GitHub names a called job's check "<name in ci.yml> / <name there>".
    Each side has its own short name ("linux / test"), never the same word
    twice, and the release gate accepts exactly the names the test jobs get.
    """
    checks = {}
    for caller, called in CALLED.items():
        for job_id, job in called.items():
            outer, inner = JOBS[caller]["name"], job["name"]
            assert outer != inner and outer not in inner and inner not in outer, (caller, job_id)
            checks[job_id] = f"{outer} / {inner}"
    gate = load_script(ROOT / "scripts" / "ci_tested.py")
    for job_id in gate.REQUIRED:
        assert checks[job_id] == gate.CHECK_NAMES[job_id]
        assert gate.job_of(checks[job_id]) == job_id
    assert len(set(checks.values())) == len(checks), "two checks with the same name"


def test_every_gate_is_still_a_step_of_its_own():
    """
    Splitting the file must not drop a check, nor fold one into another
    step where a failure would no longer say which gate failed.
    """
    gates = {
        "build-and-test": {
            "Dependency Audit (pip-audit)",
            "Static Security Analysis (bandit)",
            "Check the Pinned Embedding Model",
            "Run Ruff Linter & Formatter Check",
            "Type Check (mypy)",
            "Source Headers (R1)",
            "Frontend File Sizes (Z2)",
            "Run Unit and E2E Tests (M16 Gates)",
            "Prompt-Injection Gate (M3)",
            "API Schema and Generated Types (Z3)",
            "Lint Frontend (ESLint)",
            "Frontend Format (Prettier, Z2)",
            "Frontend Unit Tests and Coverage (Vitest)",
            "Audit Frontend Dependencies",
            "Build Frontend",
            "Frontend Weight and Lighthouse",
            "Guide Screenshots (Z11)",
            "Build Frontend (static export for the desktop app)",
            "Browser Smoke (Playwright)",
            "Container Scanning (Trivy)",
            "Secret Scanning (TruffleHog)",
            "Agent Evaluation Gate",
            "Retrieval Benchmark Gate",
            "Tool Choice Benchmark Gate",
            "Performance Gate",
        },
        "docker-images": {
            "Validate Compose Configuration",
            "Build Backend Image",
            "Migrate a Database From Inside the Backend Image",
            "Load Skills Inside the Backend Image",
            "Check the Backend Image Ships No Torch",
            "Check the Browser Skill Follows the Image",
            "Run Code Through the Sandbox Service Image",
            "Build Frontend Image",
            "Start the Frontend Image",
        },
        "windows-launcher": {
            "Parse start.ps1 in Windows PowerShell and PowerShell 7",
            "The help of start.ps1 and the double-click wrapper",
        },
        "backend-windows": {"Run the Backend Tests on Windows", "Desktop Experience on Windows"},
    }
    for job, names in gates.items():
        missing = names - set(_steps(job))
        assert not missing, f"{job} lost {sorted(missing)}"
    # The coverage floor and the services the backend tests need.
    assert "--cov-fail-under=85" in _steps("build-and-test")["Run Unit and E2E Tests (M16 Gates)"]["run"]
    assert {"postgres", "redis"} <= set(ALL_JOBS["build-and-test"]["services"])


def test_the_tests_are_skipped_on_a_tag_and_checked_by_tested():
    for job in TESTS:
        assert "refs/tags/v" in str(JOBS[job].get("if", "")), job
        for name, called in CALLED[job].items():
            assert "if" not in called, f"{name}: ci.yml decides when it runs"
    assert "refs/tags/v" in str(JOBS["tested"]["if"])


def test_every_job_after_a_skipped_one_says_when_it_runs():
    """A job below the skipped tests without !cancelled() is skipped too."""
    for name, job in JOBS.items():
        above = _above(name)
        if not above & (TESTS | {"tested"}):
            continue
        condition = str(job.get("if", ""))
        assert "!cancelled()" in condition or "always()" in condition, (
            f"{name} depends on jobs a tag skips: without !cancelled() GitHub skips it as well"
        )


def test_the_installers_wait_for_every_test_job():
    for name in ("desktop-windows", "linux-installer"):
        assert _needs(name) == TESTS | {"tested"}, name


def test_publishing_needs_both_installers_and_the_manifest_to_succeed():
    condition = JOBS["publish"]["if"]
    assert "needs.desktop-windows.result == 'success'" in condition
    assert "needs.linux-installer.result == 'success'" in condition
    assert "startsWith(github.ref, 'refs/tags/v')" in condition
    # Inside the called workflow: no manifest, no release.
    assert CALLED["publish"]["desktop-release"]["needs"] == ["updater-manifest"]


def test_only_the_publishing_job_can_write():
    assert CI["permissions"] == {"contents": "read"}
    for name, job in JOBS.items():
        granted = job.get("permissions", {})
        assert "write" not in granted.values() or name == "publish", name
    for caller, called in CALLED.items():
        for name, job in called.items():
            granted = job.get("permissions", {})
            assert "write" not in granted.values() or name == "desktop-release", f"{caller}: {name}"
    assert CALLED["publish"]["updater-manifest"]["permissions"] == {"contents": "read"}
    assert CALLED["publish"]["desktop-release"]["permissions"] == {"contents": "write"}
    # desktop-release runs no code from the repository: it never checks it out.
    assert not any("checkout" in str(step.get("uses", "")) for step in ALL_JOBS["desktop-release"]["steps"])


def test_a_new_push_cancels_only_the_superseded_pull_request_run():
    concurrency = CI["concurrency"]
    assert "github.event.pull_request.number" in concurrency["group"]
    assert "github.run_id" in concurrency["group"]
    assert concurrency["cancel-in-progress"] == "${{ github.event_name == 'pull_request' }}"


def test_the_workflows_that_start_ci_still_find_it():
    """desktop-build-label.yml and release.yml start ci.yml by its file name."""
    assert {"push", "pull_request", "workflow_dispatch"} <= set(_triggers(CI))
    for name in ("desktop-build-label.yml", "release.yml"):
        assert "gh workflow run ci.yml" in (WORKFLOWS / name).read_text(encoding="utf-8"), name


def test_windows_shows_the_ae_name_and_the_installer_is_tried():
    """
    Windows shows ÆHub while the files keep "AEHub" (GitHub renames release
    assets with Æ, and the install folder and registry keys must not move
    under an update): the installer hooks rename what the owner sees, and
    the Windows job installs and uninstalls the built installer to check it.
    """
    import json

    config = json.loads((ROOT / "desktop" / "src-tauri" / "tauri.conf.json").read_text(encoding="utf-8"))
    assert config["productName"] == "AEHub"
    hooks = ROOT / "desktop" / "src-tauri" / config["bundle"]["windows"]["nsis"]["installerHooks"]
    text = hooks.read_text(encoding="utf-8")
    assert '!define AEHUB_SHOWN_NAME "ÆHub"' in text
    assert "NSIS_HOOK_POSTINSTALL" in text and "NSIS_HOOK_PREUNINSTALL" in text

    tried = _steps("desktop-windows")["Install and Uninstall the Installer"]["run"]
    assert "0x00C6" in tried and "uninstall.exe" in tried


def test_the_installer_and_the_release_page_say_aehub_with_the_ae():
    """
    The installer's title and pages say ÆHub: Tauri's NSIS template, copied
    for the bundler the pinned CLI uses, with Name changed. A CLI update must
    bring the new template, so the pin is checked here. On the release page
    the files are labelled ÆHub; their names stay ASCII.
    """
    import json

    desktop = ROOT / "desktop"
    config = json.loads((desktop / "src-tauri" / "tauri.conf.json").read_text(encoding="utf-8"))
    nsis = config["bundle"]["windows"]["nsis"]
    template = (desktop / "src-tauri" / nsis["template"]).read_text(encoding="utf-8")
    assert template.startswith("Unicode true\n")
    assert 'Name "${AEHUB_SHOWN_NAME}"' in template
    assert 'Name "${PRODUCTNAME}"' not in template
    # The hooks, which define the name, are included before it is used.
    assert template.index('!include "{{installer_hooks}}"') < template.index('Name "${AEHUB_SHOWN_NAME}"')
    assert "tauri-bundler 2.10.2" in template

    package = json.loads((desktop / "package.json").read_text(encoding="utf-8"))
    assert package["devDependencies"]["@tauri-apps/cli"] == "2.12.2", (
        "A new Tauri CLI may use a new NSIS template: copy it into windows/installer.nsi, "
        "mark the ÆHub lines again, then update this pin."
    )

    publish = _steps("desktop-release")["Publish to the GitHub Release"]
    assert '"$setup#ÆHub $TAG for Windows' in publish["run"] and '"$rpm#ÆHub $TAG for Fedora' in publish["run"]
