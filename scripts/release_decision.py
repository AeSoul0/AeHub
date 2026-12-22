"""
@file scripts/release_decision.py
@description Whether main deserves a release now, and which version (ADR-090).

The daily release workflow asks this script. A release is worth it when:
- something that ships changed since the last tag: the backend's code and
  requirements, the frontend's sources, the desktop app, the launcher, the
  Compose file. Documentation, tests, evals and CI alone do not ship, and
  neither do development-only dependency bumps (`build(deps-dev)`). A
  commit whose subject says `[no release]` (a cosmetic change) does not
  start a release either: it goes out with the next one;
- the last release is at least MIN_DAYS old, so a busy week gives one
  release, not ten; a security fix does not wait.

The version follows the size of what ships (scope):
- patch (1.0.1 -> 1.0.2): fixes, dependency bumps, small changes;
- minor (1.0.x -> 1.1.0): something new, or a lot of change. A shipped
  commit adds a feature (`feat:` subject, a new ADR, a new migration, a new
  API module, a new page, a new skill), or the shipped code changed by at
  least MINOR_LINES lines since the last tag (lockfiles do not count);
- major (1.x -> 2.0.0): never guessed, only when a shipped commit's subject
  says `[major]`. `[minor]` asks for a minor the same way.
When desktop/src-tauri/tauri.conf.json already names a higher version, that
one wins: the owner can always choose.

Usage (the workflow):
    python scripts/release_decision.py --last-tag v1.0.1 --days 3.5 \
        --tauri-config desktop/src-tauri/tauri.conf.json --log changes.txt
        --numstat sizes.txt
where changes.txt is `git log --name-status --format='@@%s' v1.0.1..HEAD`
and sizes.txt is `git diff --numstat v1.0.1..HEAD` (optional).
It prints `release=true|false`, `version=…` and `reason=…` lines for
$GITHUB_OUTPUT.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional, Sequence, Tuple

MIN_DAYS = 2.0

# What ends up in the installed app or the Docker images.
SHIPPED = (
    "backend/app/",
    "backend/alembic/",
    "backend/main.py",
    "backend/desktop.py",
    "backend/acp.py",
    "backend/requirements",
    "backend/dockerfile",
    "backend/sandbox.dockerfile",
    "frontend/src/",
    "frontend/public/",
    "frontend/package.json",
    "frontend/package-lock.json",
    "frontend/next.config",
    "frontend/dockerfile",
    "desktop/",
    "docker-compose.yaml",
    "scripts/aehub.py",
)
# Inside a shipped folder, still not shipped.
NOT_SHIPPED = ("desktop/scripts/smoke", "desktop/README", ".md")

DEV_ONLY = re.compile(r"^build\(deps-dev\)", re.IGNORECASE)
NO_RELEASE = re.compile(r"\[no release\]", re.IGNORECASE)
SECURITY = re.compile(r"\bsecurity\b|\bCVE-\d{4}-\d+|\bGHSA-", re.IGNORECASE)
NEW_ADR = re.compile(r"^docs/adr/ADR-\d+.*\.md$")

# Scope: what makes a release a minor rather than a patch.
MINOR_LINES = 2000
FEATURE_SUBJECT = re.compile(r"^feat(\([^)]*\))?!?:", re.IGNORECASE)
MINOR_MARK = re.compile(r"\[minor\]", re.IGNORECASE)
MAJOR_MARK = re.compile(r"\[major\]", re.IGNORECASE)
# A file added here is something new for the user.
NEW_FEATURE_FILES = (
    ("a new migration", re.compile(r"^backend/alembic/versions/[^/]+\.py$")),
    ("a new API module", re.compile(r"^backend/app/api/[^/]+\.py$")),
    ("a new page", re.compile(r"^frontend/src/app/(.+/)?page\.tsx$")),
    ("a new skill", re.compile(r"^backend/app/skills/[^/]+_skill\.py$")),
)
# Generated, so their size says nothing about the change.
NOT_SIZED = ("package-lock.json", "Cargo.lock")
SEMVER = re.compile(r"^v?(\d+)\.(\d+)\.(\d+)$")


@dataclass
class Commit:
    subject: str
    files: List[Tuple[str, str]] = field(default_factory=list)  # (status, path)


@dataclass
class Decision:
    release: bool
    version: str
    reason: str


def parse_log(text: str) -> List[Commit]:
    """`git log --name-status --format='@@%s'`: a subject line, then its files."""
    commits: List[Commit] = []
    for line in text.splitlines():
        if line.startswith("@@"):
            commits.append(Commit(subject=line[2:].strip()))
        elif line.strip() and commits:
            parts = line.split("\t")
            if len(parts) >= 2:
                # A rename (R100 old new) counts by its new path.
                commits[-1].files.append((parts[0][:1], parts[-1]))
    return commits


def ships(path: str) -> bool:
    return path.startswith(SHIPPED) and not any(part in path for part in NOT_SHIPPED)


def version_of(text: Optional[str]) -> Optional[Tuple[int, int, int]]:
    match = SEMVER.match((text or "").strip())
    return (int(match[1]), int(match[2]), int(match[3])) if match else None


def decide(
    last_tag: Optional[str],
    commits: Sequence[Commit],
    days_since_last: float,
    configured: Optional[str] = None,
    force: bool = False,
    size: int = 0,
) -> Decision:
    last = version_of(last_tag) or (0, 0, 0)
    shipped = [
        c
        for c in commits
        if not DEV_ONLY.match(c.subject)
        and not NO_RELEASE.search(c.subject)
        and any(ships(path) for _, path in c.files)
    ]
    if not shipped:
        return Decision(False, "", "nothing that ships changed since the last release")

    urgent = [c for c in shipped if SECURITY.search(c.subject)]
    if not urgent and not force and days_since_last < MIN_DAYS:
        return Decision(
            False,
            "",
            f"{len(shipped)} shipped change(s) wait: the last release is {days_since_last:.1f} days old, "
            f"under {MIN_DAYS:g}",
        )

    kind, why_kind = scope(shipped, size)
    if kind == "major":
        proposed = (last[0] + 1, 0, 0)
    elif kind == "minor":
        proposed = (last[0], last[1] + 1, 0)
    else:
        proposed = (last[0], last[1], last[2] + 1)
    chosen = version_of(configured)
    if chosen and chosen > proposed:
        proposed = chosen
        why_kind = f"{why_kind}; tauri.conf.json asks for {configured}"
    version = "{}.{}.{}".format(*proposed)

    why = (
        "a security fix"
        if urgent
        else "forced by hand"
        if force and days_since_last < MIN_DAYS
        else (f"{len(shipped)} shipped change(s)")
    )
    return Decision(True, version, f"{why} since {last_tag or 'the start'}; {kind} ({why_kind})")


def parse_numstat(text: str) -> int:
    """Lines changed in shipped files, from `git diff --numstat`; binaries and lockfiles do not count."""
    total = 0
    for line in text.splitlines():
        parts = line.split("\t")
        if len(parts) < 3 or not parts[0].isdigit() or not parts[1].isdigit():
            continue
        path = parts[-1]
        if " => " in path:  # a rename: {old => new} or old => new
            path = re.sub(r"\{[^}]* => ([^}]*)\}", r"\1", path).split(" => ")[-1].replace("//", "/")
        if ships(path) and not path.endswith(NOT_SIZED):
            total += int(parts[0]) + int(parts[1])
    return total


def scope(shipped: Sequence[Commit], size: int) -> Tuple[str, str]:
    """patch, minor or major, and why: only shipped commits count."""
    if any(MAJOR_MARK.search(c.subject) for c in shipped):
        return "major", "a commit asks for [major]"
    reasons: List[str] = []
    if any(MINOR_MARK.search(c.subject) for c in shipped):
        reasons.append("a commit asks for [minor]")
    if any(FEATURE_SUBJECT.match(c.subject) for c in shipped):
        reasons.append("a feat: commit")
    for commit in shipped:
        for status, path in commit.files:
            if status != "A":
                continue
            if NEW_ADR.match(path):
                reasons.append(f"a new ADR ({path.rsplit('/', 1)[-1]})")
            for label, pattern in NEW_FEATURE_FILES:
                if pattern.match(path):
                    reasons.append(f"{label} ({path})")
    if size >= MINOR_LINES:
        reasons.append(f"{size} shipped lines changed, at least {MINOR_LINES}")
    if reasons:
        return "minor", ", ".join(dict.fromkeys(reasons))
    return "patch", "fixes and small changes" + (f", {size} shipped lines" if size else "")


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[2] if __doc__ else None)
    parser.add_argument("--last-tag", default="")
    parser.add_argument("--days", type=float, default=1e9, help="days since the last release")
    parser.add_argument("--log", required=True, help="git log --name-status --format='@@%%s' since the last tag")
    parser.add_argument("--numstat", default="", help="git diff --numstat since the last tag (the size of the change)")
    parser.add_argument("--tauri-config", default="")
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args(argv)

    configured = None
    if args.tauri_config and Path(args.tauri_config).is_file():
        configured = json.loads(Path(args.tauri_config).read_text(encoding="utf-8")).get("version")

    decision = decide(
        args.last_tag or None,
        parse_log(Path(args.log).read_text(encoding="utf-8")),
        args.days,
        configured,
        args.force,
        parse_numstat(Path(args.numstat).read_text(encoding="utf-8")) if args.numstat else 0,
    )
    print(f"release={'true' if decision.release else 'false'}")
    print(f"version={decision.version}")
    print(f"reason={decision.reason}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
