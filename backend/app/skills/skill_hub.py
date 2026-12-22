"""
@file backend/app/skills/skill_hub.py
@description Browse, install and uninstall skills and plugins from GitHub
marketplaces (roadmap point 10, ADR-110).

A source is a GitHub repository. With `.claude-plugin/marketplace.json`
(the Claude Code plugin marketplace format) it lists plugins; without one,
the repository's SKILL.md files are one collection. A plugin's files are
read from GitHub only: raw.githubusercontent.com for files, the API's tree
for the list of paths. A plugin from another GitHub repository (sources
`github`, `url` or `git-subdir` on github.com) is read there; one from
anywhere else is listed and cannot be installed.

What a plugin can do is shown before it is installed: its skills with
their descriptions and warnings, and the parts ÆHub leaves out (commands,
agents, hooks, MCP servers, bundled files), because ÆHub imports only the
SKILL.md text and never runs a plugin's code (ADR-026).

Install is a job: every SKILL.md is downloaded and checked first, with
the progress (files and bytes); only then are they imported, all off,
through `imported_skills.import_skill` (audited). Cancelled or failed
before the end, nothing is imported. Uninstall removes the skills whose
source is one of the plugin's files.

The hosts are fixed (AEHUB_SKILL_HUB_RAW, AEHUB_SKILL_HUB_API, for a
mirror or a test); a redirect to any other host is refused.
"""

from __future__ import annotations

import asyncio
import json
import os
import posixpath
import re
import time
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple
from urllib.parse import quote, urlsplit

import httpx

from app.core.install_progress import InstallProgress
from app.core.runtime_config import config_value

from .skill_md import SkillFormatError, parse_skill_md

DEFAULT_SOURCES = ("anthropics/skills", "anthropics/claude-plugins-official")
SOURCES_SETTING = "AEHUB_SKILL_SOURCES"

REPO_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9-]{0,38}/[A-Za-z0-9._-]{1,100}$")
REF_PATTERN = re.compile(r"^[A-Za-z0-9._/-]{1,200}$")

MAX_JSON_BYTES = 5 * 1024 * 1024
MAX_TREE_BYTES = 20 * 1024 * 1024
MAX_SKILL_BYTES = 400_000
MAX_SKILLS = 200
MAX_PLUGINS = 1000
CACHE_SECONDS = 600.0
TIMEOUT_SECONDS = 20.0
PARALLEL = 4


class HubError(Exception):
    """Something the owner can read: the repository, GitHub or the plugin said no."""

    def __init__(self, message: str, status: int = 502) -> None:
        super().__init__(message)
        self.status = status


def raw_base() -> str:
    return (os.getenv("AEHUB_SKILL_HUB_RAW") or "https://raw.githubusercontent.com").rstrip("/")


def api_base() -> str:
    return (os.getenv("AEHUB_SKILL_HUB_API") or "https://api.github.com").rstrip("/")


def sources() -> List[str]:
    """The sources offered: ÆHub's two, then the owner's (AEHUB_SKILL_SOURCES)."""
    added = [item.strip() for item in (config_value(SOURCES_SETTING, "") or "").split(",")]
    listed: List[str] = []
    for repo in (*DEFAULT_SOURCES, *added):
        if repo and REPO_PATTERN.match(repo) and repo.lower() not in (item.lower() for item in listed):
            listed.append(repo)
    return listed


def check_repo(repo: str) -> Tuple[str, str]:
    repo = (repo or "").strip()
    if not REPO_PATTERN.match(repo):
        raise HubError("Write a GitHub repository as owner/name.", status=422)
    owner, name = repo.split("/", 1)
    return owner, name


def _clean(path: str) -> str:
    """A path inside the repository, without ./ or a way out of it."""
    path = (path or "").strip().replace("\\", "/")
    if ".." in path.split("/"):
        raise HubError("The plugin points outside its repository.")
    normal = posixpath.normpath("/" + path).lstrip("/")
    if normal in ("", "."):
        return ""
    if ".." in normal.split("/"):
        raise HubError("The plugin points outside its repository.")
    return normal


def _join(*parts: str) -> str:
    return _clean("/".join(part for part in parts if part))


@dataclass(frozen=True)
class Place:
    """Where a plugin's files are: a repository, a ref, a folder in it."""

    owner: str
    repo: str
    ref: str = "HEAD"
    root: str = ""

    @property
    def repository(self) -> str:
        return f"{self.owner}/{self.repo}"

    def raw(self, path: str) -> str:
        quoted = "/".join(quote(part) for part in [self.owner, self.repo, *self.ref.split("/"), *path.split("/")])
        return f"{raw_base()}/{quoted}"

    def inside(self, path: str) -> str:
        return _join(self.root, path)


def _github_repo(url: str) -> Optional[Tuple[str, str]]:
    parts = urlsplit(url or "")
    if parts.scheme != "https" or (parts.hostname or "").lower() not in ("github.com", "www.github.com"):
        return None
    segments = [segment for segment in parts.path.split("/") if segment]
    if len(segments) < 2:
        return None
    name = segments[1][:-4] if segments[1].endswith(".git") else segments[1]
    repo = f"{segments[0]}/{name}"
    return (segments[0], name) if REPO_PATTERN.match(repo) else None


def _ref(source: Dict[str, Any]) -> str:
    ref = str(source.get("sha") or source.get("ref") or "HEAD")
    return ref if REF_PATTERN.match(ref) and ".." not in ref else "HEAD"


def place_of(entry: Dict[str, Any], home: Place, plugin_root: str = "") -> Optional[Place]:
    """Where an entry of a marketplace lives; None when not on GitHub."""
    source = entry.get("source", "./")
    if isinstance(source, str):
        relative = source if source.startswith("./") or not plugin_root else _join(plugin_root, source)
        return Place(home.owner, home.repo, home.ref, _clean(relative))
    if not isinstance(source, dict):
        return None
    kind = source.get("source")
    if kind == "github":
        repo = str(source.get("repo") or "")
        if not REPO_PATTERN.match(repo):
            return None
        owner, name = repo.split("/", 1)
        return Place(owner, name, _ref(source), _clean(str(source.get("path") or "")))
    if kind in ("url", "git-subdir"):
        found = _github_repo(str(source.get("url") or ""))
        if found is None:
            return None
        return Place(found[0], found[1], _ref(source), _clean(str(source.get("path") or "")))
    return None


def _origin(entry: Dict[str, Any]) -> str:
    source = entry.get("source")
    if isinstance(source, dict):
        return str(source.get("repo") or source.get("url") or source.get("source") or "")
    return ""


# READING GITHUB


def _hosts() -> Set[str]:
    return {urlsplit(raw_base()).netloc.lower(), urlsplit(api_base()).netloc.lower()}


async def _only_hub_hosts(request: httpx.Request) -> None:
    if request.url.netloc.decode().lower() not in _hosts():
        raise HubError("GitHub sent the request to another site, so ÆHub stopped.")


def client(transport: Optional[httpx.AsyncBaseTransport] = None) -> httpx.AsyncClient:
    return httpx.AsyncClient(
        timeout=TIMEOUT_SECONDS,
        follow_redirects=True,
        max_redirects=3,
        event_hooks={"request": [_only_hub_hosts]},
        transport=transport,
        headers={"User-Agent": "AeHub-skill-browser"},
    )


async def fetch(
    http: httpx.AsyncClient, url: str, limit: int, progress: Optional[Any] = None, accept: str = "*/*"
) -> bytes:
    """A file, at most `limit` bytes; `progress(n)` is told of each piece."""
    try:
        async with http.stream("GET", url, headers={"Accept": accept}) as response:
            if response.status_code == 404:
                raise HubError("Not found on GitHub.", status=404)
            if response.status_code in (403, 429) and response.headers.get("x-ratelimit-remaining") == "0":
                raise HubError("GitHub's limit for reads without an account was reached: try again within an hour.")
            if response.status_code != 200:
                raise HubError(f"GitHub answered {response.status_code}.")
            body = bytearray()
            async for chunk in response.aiter_bytes():
                body.extend(chunk)
                if len(body) > limit:
                    raise HubError("The file is larger than ÆHub accepts.")
                if progress is not None:
                    progress(len(chunk))
            return bytes(body)
    except httpx.HTTPError as exc:
        raise HubError(f"GitHub cannot be reached ({type(exc).__name__}).") from exc


async def _json(http: httpx.AsyncClient, url: str, limit: int, accept: str = "application/json") -> Any:
    try:
        return json.loads(await fetch(http, url, limit, accept=accept))
    except ValueError as exc:
        raise HubError("GitHub sent something that is not JSON.") from exc


_cache: Dict[str, Tuple[float, Any]] = {}


def _cached(key: str) -> Any:
    hit = _cache.get(key)
    return hit[1] if hit and time.monotonic() - hit[0] < CACHE_SECONDS else None


def _keep(key: str, value: Any) -> Any:
    _cache[key] = (time.monotonic(), value)
    return value


def forget() -> None:
    _cache.clear()


async def _tree(http: httpx.AsyncClient, place: Place) -> Tuple[List[str], bool]:
    """Every file of the repository at the ref, and whether GitHub cut the list."""
    key = f"tree:{place.repository}@{place.ref}"
    hit = _cached(key)
    if hit is not None:
        return (list(hit[0]), bool(hit[1]))
    url = (
        f"{api_base()}/repos/{quote(place.owner)}/{quote(place.repo)}/git/trees/{quote(place.ref, safe='')}?recursive=1"
    )
    data = await _json(http, url, MAX_TREE_BYTES, accept="application/vnd.github+json")
    if not isinstance(data, dict) or not isinstance(data.get("tree"), list):
        raise HubError("GitHub's list of files has an unexpected shape.")
    paths = [str(item.get("path")) for item in data["tree"] if isinstance(item, dict) and item.get("type") == "blob"]
    _keep(key, (paths, bool(data.get("truncated"))))
    return paths, bool(data.get("truncated"))


async def _marketplace(http: httpx.AsyncClient, owner: str, name: str) -> Optional[Dict[str, Any]]:
    key = f"market:{owner}/{name}"
    hit = _cached(key)
    if isinstance(hit, dict):
        return hit or None
    try:
        data = await _json(http, Place(owner, name).raw(".claude-plugin/marketplace.json"), MAX_JSON_BYTES)
    except HubError as exc:
        if exc.status == 404:
            _keep(key, {})
            return None
        raise
    if not isinstance(data, dict) or not isinstance(data.get("plugins", []), list):
        raise HubError("The marketplace file has an unexpected shape.")
    _keep(key, data)
    return data


# PLUGINS


def _text(value: Any, limit: int) -> str:
    text = " ".join(str(value or "").split())
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


async def _entries(
    http: httpx.AsyncClient, repo: str
) -> Tuple[Dict[str, Any], List[Tuple[Dict[str, Any], Optional[Place]]]]:
    """The marketplace (or a collection) and each plugin with its place."""
    owner, name = check_repo(repo)
    home = Place(owner, name)
    market = await _marketplace(http, owner, name)
    if market is None:
        collection = {
            "name": name,
            "description": "Every SKILL.md of the repository.",
            "source": "./",
            "collection": True,
        }
        return {"name": repo, "metadata": {}}, [(collection, home)]
    metadata: Dict[str, Any] = market["metadata"] if isinstance(market.get("metadata"), dict) else {}
    plugin_root = str(metadata.get("pluginRoot") or "")
    entries: List[Tuple[Dict[str, Any], Optional[Place]]] = []
    for entry in market.get("plugins", [])[:MAX_PLUGINS]:
        if not isinstance(entry, dict) or not entry.get("name"):
            continue
        try:
            place = place_of(entry, home, plugin_root)
        except HubError:
            place = None
        entries.append((entry, place))
    return market, entries


def _listed_skills(entry: Dict[str, Any], manifest: Dict[str, Any]) -> Optional[List[str]]:
    for value in (entry.get("skills"), manifest.get("skills")):
        if isinstance(value, str):
            value = [value]
        if isinstance(value, list) and value:
            return [_clean(str(item)) for item in value if isinstance(item, str)]
    return None


def skill_paths(entry: Dict[str, Any], place: Place, paths: Iterable[str], manifest: Dict[str, Any]) -> List[str]:
    """The SKILL.md files a plugin brings, as paths in its repository."""
    present = set(paths)
    if entry.get("collection"):
        everywhere = [path for path in present if path == "SKILL.md" or path.endswith("/SKILL.md")]
        return sorted(everywhere)[:MAX_SKILLS]
    listed = _listed_skills(entry, manifest)
    found: List[str] = []
    if listed is not None:
        for folder in listed:
            for candidate in (place.inside(_join(folder, "SKILL.md")), place.inside(folder)):
                if candidate.endswith("SKILL.md") and candidate in present and candidate not in found:
                    found.append(candidate)
                    break
            else:
                # Folders holding skills: each child with a SKILL.md.
                prefix = place.inside(folder) + "/"
                found.extend(
                    path
                    for path in sorted(present)
                    if path.startswith(prefix)
                    and path.count("/") == prefix.count("/") + 1
                    and path.endswith("/SKILL.md")
                )
        return found[:MAX_SKILLS]
    own = place.inside("SKILL.md")
    if own in present:
        found.append(own)
    prefix = place.inside("skills") + "/"
    found.extend(
        path
        for path in sorted(present)
        if path.startswith(prefix) and path.count("/") == prefix.count("/") + 1 and path.endswith("/SKILL.md")
    )
    return found[:MAX_SKILLS]


def left_out(
    entry: Dict[str, Any], place: Place, paths: List[str], manifest: Dict[str, Any], skills: List[str]
) -> Dict[str, Any]:
    """The parts of a plugin ÆHub does not install, counted from its files."""
    prefix = place.inside("") + "/" if place.root else ""

    def under(folder: str) -> int:
        start = prefix + folder + "/"
        return sum(1 for path in paths if path.startswith(start) and path.endswith(".md"))

    folders = {path.rsplit("/", 1)[0] + "/" if "/" in path else "" for path in skills}
    bundled = sum(
        1
        for path in paths
        if not path.endswith("/SKILL.md")
        and path != "SKILL.md"
        and any(folder and path.startswith(folder) for folder in folders)
    )
    return {
        "commands": under("commands"),
        "agents": under("agents"),
        "hooks": (prefix + "hooks/hooks.json") in paths or bool(entry.get("hooks") or manifest.get("hooks")),
        "mcp_servers": (prefix + ".mcp.json") in paths or bool(entry.get("mcpServers") or manifest.get("mcpServers")),
        "bundled_files": bundled,
    }


def summary(entry: Dict[str, Any], place: Optional[Place], installed_sources: Set[str]) -> Dict[str, Any]:
    listed = _listed_skills(entry, {})
    installed = 0
    if place is not None:
        if listed is not None:
            urls = {place.raw(place.inside(_join(folder, "SKILL.md"))) for folder in listed}
            installed = len(urls & installed_sources)
        else:
            start = place.raw(place.inside("")) if place.root else place.raw("")
            installed = sum(1 for source in installed_sources if source.startswith(start))
    return {
        "name": _text(entry.get("name"), 100),
        "description": _text(entry.get("description"), 400),
        "category": _text(entry.get("category"), 40) or None,
        "available": place is not None,
        "origin": place.repository if place is not None else _text(_origin(entry), 200) or None,
        "listed_skills": len(listed) if listed is not None else None,
        "installed": installed,
    }


async def browse(
    repo: str, installed_sources: Set[str], transport: Optional[httpx.AsyncBaseTransport] = None
) -> Dict[str, Any]:
    async with client(transport) as http:
        market, entries = await _entries(http, repo)
    metadata: Dict[str, Any] = market["metadata"] if isinstance(market.get("metadata"), dict) else {}
    plugins = [summary(entry, place, installed_sources) for entry, place in entries]
    return {
        "repo": repo.strip(),
        "title": _text(market.get("name") or repo, 100),
        "description": _text(metadata.get("description"), 400) or None,
        "marketplace": not any(entry.get("collection") for entry, _ in entries),
        "plugins": sorted(plugins, key=lambda item: item["name"].lower()),
    }


async def _plugin(
    http: httpx.AsyncClient, repo: str, name: str
) -> Tuple[Dict[str, Any], Place, List[str], bool, Dict[str, Any]]:
    _, entries = await _entries(http, repo)
    found = next(((entry, place) for entry, place in entries if entry.get("name") == name), None)
    if found is None:
        raise HubError(f"No plugin called '{name[:100]}' in {repo}.", status=404)
    entry, place = found
    if place is None:
        raise HubError("This plugin is not on GitHub: ÆHub cannot read it.", status=422)
    paths, truncated = await _tree(http, place)
    manifest: Dict[str, Any] = {}
    manifest_path = place.inside(".claude-plugin/plugin.json")
    if manifest_path in paths:
        loaded = await _json(http, place.raw(manifest_path), MAX_JSON_BYTES)
        manifest = loaded if isinstance(loaded, dict) else {}
    return entry, place, paths, truncated, manifest


async def details(
    repo: str, name: str, installed_sources: Set[str], transport: Optional[httpx.AsyncBaseTransport] = None
) -> Dict[str, Any]:
    """A plugin before it is installed: each skill read and checked, the parts left out."""
    async with client(transport) as http:
        entry, place, paths, truncated, manifest = await _plugin(http, repo, name)
        skills = skill_paths(entry, place, paths, manifest)
        gate = asyncio.Semaphore(PARALLEL)

        async def read(path: str) -> Dict[str, Any]:
            url = place.raw(path)
            item: Dict[str, Any] = {
                "folder": path.rsplit("/", 2)[-2] if "/" in path else place.repo,
                "path": path,
                "name": None,
                "description": None,
                "warnings": [],
                "chars": None,
                "error": None,
                "installed": url in installed_sources,
            }
            try:
                async with gate:
                    body = await fetch(http, url, MAX_SKILL_BYTES)
                parsed = parse_skill_md(body.decode("utf-8"))
            except (HubError, SkillFormatError) as exc:
                item["error"] = str(exc)
            except UnicodeDecodeError:
                item["error"] = "The file is not UTF-8 text."
            else:
                item.update(
                    name=parsed.name,
                    description=_text(parsed.description, 400),
                    warnings=list(parsed.warnings),
                    chars=len(parsed.content),
                )
            return item

        read_skills = await asyncio.gather(*(read(path) for path in skills))

    return {
        **summary(entry, place, installed_sources),
        "skills": list(read_skills),
        "left_out": left_out(entry, place, paths, manifest, skills),
        "truncated": truncated,
    }


async def plugin_sources(repo: str, name: str, transport: Optional[httpx.AsyncBaseTransport] = None) -> List[str]:
    """The addresses a plugin's skills are imported from."""
    async with client(transport) as http:
        entry, place, paths, _, manifest = await _plugin(http, repo, name)
    return [place.raw(path) for path in skill_paths(entry, place, paths, manifest)]


# INSTALL


@dataclass
class Job(InstallProgress):
    repo: str
    plugin: str
    total: int = 0
    bytes: int = 0
    imported: List[str] = field(default_factory=list)
    unchanged: List[str] = field(default_factory=list)
    failed: List[Dict[str, str]] = field(default_factory=list)
    task: Optional["asyncio.Task[None]"] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            **super().to_dict(),
            "repo": self.repo,
            "plugin": self.plugin,
            "total": self.total,
            "bytes": self.bytes,
            "imported": list(self.imported),
            "unchanged": list(self.unchanged),
            "failed": list(self.failed),
        }


_job: Optional[Job] = None


def current() -> Optional[Job]:
    return _job


async def _run(job: Job, importer: Any, transport: Optional[httpx.AsyncBaseTransport]) -> None:
    try:
        async with client(transport) as http:
            entry, place, paths, _, manifest = await _plugin(http, job.repo, job.plugin)
            skills = skill_paths(entry, place, paths, manifest)
            if not skills:
                raise HubError("This plugin brings no skill ÆHub can install.")
            job.total = len(skills)
            ready: List[Tuple[Any, str]] = []

            def count(size: int) -> None:
                job.bytes += size

            for path in skills:
                job.current = path
                url = place.raw(path)
                try:
                    body = await fetch(http, url, MAX_SKILL_BYTES, progress=count)
                    ready.append((parse_skill_md(body.decode("utf-8")), url))
                except (HubError, SkillFormatError) as exc:
                    job.failed.append({"path": path, "reason": str(exc)})
                except UnicodeDecodeError:
                    job.failed.append({"path": path, "reason": "The file is not UTF-8 text."})
                job.done += 1
        # Everything is downloaded and checked: only now is anything kept.
        job.current = None
        job.saving = True
        for parsed, _url, changed in await asyncio.to_thread(importer, ready):
            (job.imported if changed else job.unchanged).append(parsed.name)
        if job.failed:
            said = HubError(f"{len(job.failed)} of {job.total} skills could not be read.")
            job.finish("partial" if ready else "failed", str(said))
        else:
            job.finish("done")
    except asyncio.CancelledError:
        job.finish("cancelled")
    except HubError as exc:
        job.finish("failed", str(exc))
    except Exception as exc:  # noqa: BLE001 - shown on the page, the job ends
        job.finish("failed", f"{type(exc).__name__}: {exc}"[:300])


def start(repo: str, plugin: str, importer: Any, transport: Optional[httpx.AsyncBaseTransport] = None) -> Job:
    """
    Start installing a plugin. `importer(list of (parsed, url))` keeps the
    skills and returns (parsed, url, changed) for each.
    """
    global _job
    check_repo(repo)
    if _job is not None and _job.state == "running":
        raise HubError("Another install is running: wait for it or cancel it.", status=409)
    _job = Job(repo=repo.strip(), plugin=plugin)
    _job.task = asyncio.create_task(_run(_job, importer, transport))
    return _job


def cancel() -> Optional[Job]:
    job = _job
    if job is not None and job.task is not None and job.cancel():
        job.task.cancel()
    return job


__all__ = [
    "DEFAULT_SOURCES",
    "HubError",
    "Job",
    "Place",
    "SOURCES_SETTING",
    "browse",
    "cancel",
    "check_repo",
    "client",
    "current",
    "details",
    "fetch",
    "forget",
    "left_out",
    "place_of",
    "plugin_sources",
    "skill_paths",
    "sources",
    "start",
    "summary",
]
