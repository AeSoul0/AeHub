"""
@file backend/app/instant/installed_apps.py
@description The apps installed on this computer, found by name for the owner's own commands (ADR-093).

"apri spotify" opens Spotify even when it is not in the owner's app list
(AEHUB_APPS): the instant command looks the name up here. The agent's
open_app tool does not: the model opens only the apps the owner listed, so an
instruction hidden in a web page cannot start any program on the computer.

Where apps are found, the way the system's own menus find them:
- Windows: the Start menu shortcuts (.lnk) of the user and of all users,
  then the Microsoft Store apps (Calculator, WhatsApp, Photos), which have
  no shortcut: Get-StartApps lists them and they open as
  shell:AppsFolder followed by their AppID;
- Linux: the .desktop entries of the applications folders (XDG, Flatpak,
  Snap), without the hidden ones.

The index is a small JSON file next to the other data (AEHUB_DATA_DIR, else
~/.cache/aehub), read when a name is looked up and nothing is kept in memory.
It is rebuilt when it is older than a day or when a name is not in it, so an
app installed a minute ago is found too. A scan reads only folder listings
and the .desktop files: well under a second.
"""

from __future__ import annotations

import configparser
import hashlib
import json
import os
import re
import subprocess  # nosec B404 - one fixed PowerShell command, never a shell
import sys
import time
import unicodedata
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Callable, Dict, Iterable, List, Optional, Tuple

from app.instant.apps import LaunchError, in_container, launch_desktop_entry
from app.memory.retrieval import VectorCache, hybrid_rank

INDEX_FILE = "installed_apps.json"
INDEX_VERSION = 3
MAX_AGE_SECONDS = 24 * 3600
MAX_APPS = 2000
MAX_DETAILS_CHARS = 500
MAX_AMBIGUOUS_CANDIDATES = 4
# The metadata and meaning search looks for an app the words describe ("the
# messaging app", "photo editor"): a few words. A longer phrase after "run" or
# "open" is a task ("run echo hello in the sandbox shell"), and the search
# would find "shell" in a terminal's description and ask which app was meant.
MAX_HYBRID_WORDS = 4

# Categories that describe toolkit/packaging rather than what the app does.
_IGNORED_CATEGORIES = frozenset(
    {"application", "gtk", "qt", "gnome", "kde", "xfce", "utility", "x-gnome-networksettings"}
)
_IGNORED_ID_PARTS = frozenset({"app", "com", "desktop", "github", "io", "net", "org"})
_VECTOR_CACHE = VectorCache()

# Start menu entries that are not apps to open.
_NOT_APPS = re.compile(
    r"\b(uninstall|disinstalla|remove|readme|read me|leggimi|help|guida|manual|license|licenza|"
    r"release notes|changelog|website|sito web|documentation|documentazione)\b",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class InstalledApp:
    name: str  # as the menu shows it: "Spotify", "Visual Studio Code"
    target: str  # the shortcut or .desktop file that opens it
    details: str = ""  # GenericName, Comment, Keywords, Categories for hybrid lookup


@dataclass(frozen=True)
class AppMatch:
    """Outcome of looking up an installed app: exact/clear match, doubt, or none."""

    app: Optional[InstalledApp] = None
    candidates: Tuple[InstalledApp, ...] = ()
    ambiguous: bool = False


def spoken(name: str) -> str:
    """A name as it is said: lowercase, no accents, letters and digits only."""
    text = unicodedata.normalize("NFKD", name.lower())
    text = "".join(char for char in text if not unicodedata.combining(char))
    return re.sub(r"[^a-z0-9]+", " ", text).strip()


# FINDING THE APPS


def _windows_menus() -> List[Path]:
    folders = []
    for variable in ("APPDATA", "PROGRAMDATA"):
        root = os.environ.get(variable)
        if root:
            folders.append(Path(root) / "Microsoft" / "Windows" / "Start Menu" / "Programs")
    return folders


def _linux_menus() -> List[Path]:
    home = Path.home()
    data_home = Path(os.environ.get("XDG_DATA_HOME") or home / ".local" / "share")
    data_dirs = [
        Path(part) for part in (os.environ.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share").split(":") if part
    ]
    folders = [data_home / "applications"] + [folder / "applications" for folder in data_dirs]
    folders += [
        data_home / "flatpak" / "exports" / "share" / "applications",
        Path("/var/lib/flatpak/exports/share/applications"),
        Path("/var/lib/snapd/desktop/applications"),
    ]
    unique: List[Path] = []
    for folder in folders:
        if folder not in unique:
            unique.append(folder)
    return unique


def _split_camel(text: str) -> str:
    return re.sub(r"([a-z])([A-Z])", r"\1 \2", text)


def _merge_details(parts: Iterable[str]) -> str:
    """Deduplicated metadata string for hybrid search, capped in size."""
    seen: set[str] = set()
    kept: List[str] = []
    total = 0
    for raw in parts:
        cleaned = " ".join(raw.split()).strip()
        if not cleaned:
            continue
        key = spoken(cleaned)
        if not key or key in seen:
            continue
        seen.add(key)
        if total + len(cleaned) + 1 > MAX_DETAILS_CHARS:
            break
        kept.append(cleaned)
        total += len(cleaned) + 1
    return " ".join(kept)


def _desktop_entry_info(path: Path) -> Optional[Tuple[str, str]]:
    """The display name and searchable metadata of a .desktop file, or None."""
    parser = configparser.RawConfigParser(interpolation=None, strict=False)
    try:
        parser.read(path, encoding="utf-8")
    except (configparser.Error, UnicodeDecodeError, OSError):
        return None
    if not parser.has_section("Desktop Entry"):
        return None
    entry = parser["Desktop Entry"]
    if entry.get("Type", "Application") != "Application":
        return None
    if entry.get("NoDisplay", "false").lower() == "true" or entry.get("Hidden", "false").lower() == "true":
        return None
    name = entry.get("Name", "").strip()
    if not name:
        return None

    parts: List[str] = []
    for key, value in entry.items():
        lowered = key.lower()
        if lowered == "genericname" or lowered.startswith("genericname["):
            parts.append(value)
        elif lowered == "comment" or lowered.startswith("comment["):
            parts.append(value)
        elif lowered == "keywords" or lowered.startswith("keywords["):
            parts.extend(item for item in value.split(";") if item.strip())
        elif lowered == "categories":
            for category in value.split(";"):
                cat = category.strip()
                if cat and cat.lower() not in _IGNORED_CATEGORIES:
                    parts.append(_split_camel(cat))
        elif lowered == "startupwmclass":
            parts.append(value)

    for segment in re.split(r"[._-]+", path.stem):
        if len(segment) >= 3 and segment.lower() not in _IGNORED_ID_PARTS:
            parts.append(segment)

    return name, _merge_details(parts)


STORE_PREFIX = "shell:AppsFolder\\"
# A packaged app's id: "Microsoft.WindowsCalculator_8wekyb3d8bbwe!App".
_STORE_ID = re.compile(r"^[\w.-]{1,200}![\w.-]{1,100}$")


def store_apps() -> List[Tuple[str, str]]:
    """(name, AppID) of the Microsoft Store apps of this Windows user; none when PowerShell does not answer."""
    command = ["powershell", "-NoProfile", "-NonInteractive", "-Command", "Get-StartApps | ConvertTo-Json -Compress"]
    try:
        done = subprocess.run(command, capture_output=True, timeout=15, check=True)  # nosec B603 - fixed list
        data = json.loads(done.stdout.decode("utf-8", errors="replace") or "[]")
    except (OSError, subprocess.SubprocessError, ValueError):
        return []
    items = data if isinstance(data, list) else [data]
    return [
        (str(item.get("Name", "")), str(item.get("AppID", "")))
        for item in items
        if isinstance(item, dict) and _STORE_ID.fullmatch(str(item.get("AppID", "")))
    ]


def scan(
    menus: Optional[Iterable[Path]] = None,
    platform: Optional[str] = None,
    store: Optional[Callable[[], List[Tuple[str, str]]]] = None,
) -> List[InstalledApp]:
    """The apps the system's menus list, one per name, sorted."""
    platform = platform or sys.platform
    windows = platform == "win32"
    folders = list(menus) if menus is not None else (_windows_menus() if windows else _linux_menus())
    if store is None and windows and menus is None:
        store = store_apps
    found: Dict[str, InstalledApp] = {}

    for folder in folders:
        if not folder.is_dir():
            continue
        pattern = "*.lnk" if windows else "*.desktop"
        try:
            entries = sorted(folder.rglob(pattern))
        except OSError:
            continue
        for path in entries:
            if not path.is_file():  # a broken link left by an uninstaller
                continue
            if windows:
                name = path.stem
                try:
                    parent_parts = path.relative_to(folder).parts[:-1]
                except ValueError:
                    parent_parts = ()
                details = _merge_details(parent_parts)
            else:
                info = _desktop_entry_info(path)
                if info is None:
                    continue
                name, details = info
            if not name or _NOT_APPS.search(name):
                continue
            key = spoken(name)
            # The user's own entry wins: its folder comes first.
            if key and key not in found:
                found[key] = InstalledApp(name=name, target=str(path), details=details)
            if len(found) >= MAX_APPS:
                break

    # A Store app with a shortcut too is opened by its shortcut, found first.
    for name, app_id in store() if store is not None else []:
        key = spoken(name)
        if key and key not in found and not _NOT_APPS.search(name) and len(found) < MAX_APPS:
            found[key] = InstalledApp(name=name, target=STORE_PREFIX + app_id, details="Microsoft Store")

    return sorted(found.values(), key=lambda app: app.name.lower())


# THE INDEX ON DISK


def index_path() -> Path:
    data_dir = os.environ.get("AEHUB_DATA_DIR")
    folder = Path(data_dir) if data_dir else Path.home() / ".cache" / "aehub"
    return folder / INDEX_FILE


def _read(path: Path) -> Optional[List[InstalledApp]]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if data.get("version") != INDEX_VERSION:
            return None
        return [
            InstalledApp(name=str(item["name"]), target=str(item["target"]), details=str(item.get("details", "")))
            for item in data["apps"]
        ]
    except (OSError, ValueError, KeyError, TypeError):
        return None


def rebuild(path: Optional[Path] = None) -> List[InstalledApp]:
    """Scan the menus again and save the index."""
    path = path or index_path()
    apps = scan()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix(".tmp")
        temporary.write_text(
            json.dumps(
                {"version": INDEX_VERSION, "built": time.time(), "apps": [asdict(app) for app in apps]},
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        temporary.replace(path)
    except OSError:
        pass  # the scan still answers this time
    return apps


def installed(path: Optional[Path] = None, fresh: bool = False) -> List[InstalledApp]:
    """The indexed apps; scanned again when asked, missing, broken or a day old."""
    if in_container():
        return []
    path = path or index_path()
    if not fresh:
        try:
            recent = time.time() - path.stat().st_mtime < MAX_AGE_SECONDS
        except OSError:
            recent = False
        apps = _read(path) if recent else None
        if apps is not None:
            return apps
    return rebuild(path)


def _best(apps: List[InstalledApp], words: str) -> Optional[InstalledApp]:
    """
    The app these words name: the exact name, else the one app whose name
    starts with them, else the one app that has them as whole words
    ("word" -> "Microsoft Word"). Two candidates: none, the engine asks.
    """
    if not words:
        return None
    exact = [app for app in apps if spoken(app.name) == words]
    if exact:
        return exact[0]
    for test in (lambda name: name.startswith(words + " "), lambda name: f" {words} " in f" {name} "):
        candidates = [app for app in apps if test(spoken(app.name))]
        if len(candidates) == 1:
            return candidates[0]
        if candidates:
            return None
    return None


def _direct_candidates(apps: List[InstalledApp], words: str) -> List[InstalledApp]:
    """Candidates when multiple app names share the spoken words as prefix or whole words."""
    if not words:
        return []
    for test in (lambda name: name.startswith(words + " "), lambda name: f" {words} " in f" {name} "):
        candidates = [app for app in apps if test(spoken(app.name))]
        if len(candidates) > 1:
            return candidates
    return []


def _app_document(app: InstalledApp) -> str:
    return f"{app.name}. {app.details}".strip() if app.details else app.name


def _hybrid_resolve(apps: List[InstalledApp], words: str) -> AppMatch:
    """
    Hybrid BM25 + semantic lookup over app names and desktop metadata.
    Runs only when the fast name check did not find a single match.
    """
    if not apps or len(words) < 2 or len(words.split()) > MAX_HYBRID_WORDS:
        return AppMatch()

    documents = {str(index): _app_document(app) for index, app in enumerate(apps)}
    signature = hashlib.sha256(json.dumps(documents, sort_keys=True).encode("utf-8")).hexdigest()
    hits = hybrid_rank(
        words,
        documents,
        min_term_length=2,
        min_similarity=0.36,
        hash_min_similarity=0.25,
        cache=_VECTOR_CACHE,
        cache_signature=signature,
    )
    if not hits:
        return AppMatch()

    top = hits[0]
    runner_up = hits[1] if len(hits) > 1 else None

    if top.lexical_score > 0:
        if runner_up is None or runner_up.lexical_score == 0.0 or top.lexical_score >= runner_up.lexical_score * 1.4:
            return AppMatch(app=apps[int(top.id)])
        close = [
            apps[int(hit.id)] for hit in hits[:MAX_AMBIGUOUS_CANDIDATES] if hit.lexical_score >= top.lexical_score * 0.7
        ]
        if len(close) > 1:
            return AppMatch(candidates=tuple(close), ambiguous=True)
        return AppMatch(app=apps[int(top.id)])

    # Semantic-only match (no exact keyword/comment overlap).
    if top.semantic_score >= 0.50 and (runner_up is None or top.semantic_score - runner_up.semantic_score >= 0.08):
        return AppMatch(app=apps[int(top.id)])
    if top.semantic_score >= 0.38:
        close = [
            apps[int(hit.id)]
            for hit in hits[:MAX_AMBIGUOUS_CANDIDATES]
            if hit.semantic_score >= max(0.36, top.semantic_score - 0.08)
        ]
        if close:
            return AppMatch(candidates=tuple(close), ambiguous=True)
    return AppMatch()


# When a name was last missed and the menus scanned again: not more than
# once a minute, so sentences that only start like a command stay quick.
_last_rescan = 0.0
RESCAN_SECONDS = 60


def resolve(name: str, path: Optional[Path] = None) -> AppMatch:
    """
    Resolve an app by name, using exact/prefix/whole-word matching first and
    hybrid metadata + semantic search when needed or ambiguous.
    """
    global _last_rescan
    words = spoken(name)
    if not words:
        return AppMatch()

    current = installed(path)
    found = _best(current, words)
    if found is not None:
        return AppMatch(app=found)

    direct = _direct_candidates(current, words)
    if len(direct) > 1:
        return AppMatch(candidates=tuple(direct[:MAX_AMBIGUOUS_CANDIDATES]), ambiguous=True)

    if time.monotonic() - _last_rescan > RESCAN_SECONDS:
        _last_rescan = time.monotonic()
        current = installed(path, fresh=True)
        found = _best(current, words)
        if found is not None:
            return AppMatch(app=found)
        direct = _direct_candidates(current, words)
        if len(direct) > 1:
            return AppMatch(candidates=tuple(direct[:MAX_AMBIGUOUS_CANDIDATES]), ambiguous=True)

    return _hybrid_resolve(current, words)


def find(name: str, path: Optional[Path] = None) -> Optional[InstalledApp]:
    """The installed app with this name, scanning again when it is not known (once a minute at most)."""
    return resolve(name, path).app


# OPENING ONE


def open_installed(app: InstalledApp) -> None:
    """Open an app found in the system's menus. Raises LaunchError."""
    if in_container():
        raise LaunchError("ÆHub runs in a container here: it can open apps only when it runs on your computer.")
    if app.target.startswith(STORE_PREFIX):
        if not _STORE_ID.fullmatch(app.target[len(STORE_PREFIX) :]):
            raise LaunchError(f"{app.name} is not an app of this computer.")
        if sys.platform == "win32":
            try:
                os.startfile(app.target)  # type: ignore[attr-defined]  # noqa: S606 - a Store app's own id
            except OSError as exc:
                raise LaunchError(f"{app.name} could not start: {exc.strerror or exc}.") from exc
            return
        raise LaunchError(f"{app.name} is a Windows app: it does not open on this system.")
    target = Path(app.target)
    if not target.is_file():
        raise LaunchError(f"{app.name} is no longer installed.")
    try:
        if sys.platform == "win32":
            os.startfile(str(target))  # type: ignore[attr-defined]  # noqa: S606 - a Start menu shortcut
            return
        launch_desktop_entry(target)
    except OSError as exc:
        raise LaunchError(f"{app.name} could not start: {exc.strerror or exc}.") from exc


__all__ = [
    "STORE_PREFIX",
    "AppMatch",
    "InstalledApp",
    "find",
    "index_path",
    "installed",
    "open_installed",
    "rebuild",
    "resolve",
    "scan",
    "spoken",
    "store_apps",
]
