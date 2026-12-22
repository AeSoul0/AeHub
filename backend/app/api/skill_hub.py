"""
@file backend/app/api/skill_hub.py
@description Browse, install and uninstall skills and plugins from GitHub
marketplaces (roadmap point 10, ADR-110). Admin only: every route reads
the internet or changes the skills.

GET    /api/skill-hub                 a source's plugins (?repo=owner/name).
GET    /api/skill-hub/plugin          a plugin before installing: its skills
                                      read and checked, the parts left out.
DELETE /api/skill-hub/plugin          uninstall: remove its skills (audited).
GET    /api/skill-hub/install         the install job, if any.
POST   /api/skill-hub/install         start installing a plugin.
DELETE /api/skill-hub/install         cancel it: nothing is imported.

The sources are ÆHub's two and the owner's (AEHUB_SKILL_SOURCES, saved
through PUT /api/settings).
"""

from __future__ import annotations

from typing import Any, Callable, Dict, List, Literal, Optional, Set, Tuple

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field

from app.api.guards import http_errors, require_admin
from app.api.shapes import Shape
from app.core.messages import translate
from app.core.security import Principal, resolve_principal
from app.skills import skill_hub

router = APIRouter(prefix="/api/skill-hub", tags=["skills"])
_ADMIN_ONLY = "Only an admin can browse and install skills."


class HubPlugin(Shape):
    name: str
    description: str
    category: Optional[str]
    # False: the plugin is not on GitHub, ÆHub cannot read it.
    available: bool
    # The repository its files are in, or where it says it comes from.
    origin: Optional[str]
    # The skills the marketplace lists; None when they are found in its files.
    listed_skills: Optional[int]
    # Its skills already imported.
    installed: int


class HubSource(Shape):
    repo: str
    title: str
    description: Optional[str]
    # False: a repository of SKILL.md files without a marketplace, one collection.
    marketplace: bool
    plugins: List[HubPlugin]
    sources: List[str]


class HubSkill(Shape):
    folder: str
    path: str
    name: Optional[str]
    description: Optional[str]
    warnings: List[str]
    chars: Optional[int]
    # Why the file cannot be imported; None when it can.
    error: Optional[str]
    installed: bool


class LeftOut(Shape):
    """What ÆHub does not install: only the SKILL.md text is imported."""

    commands: int
    agents: int
    hooks: bool
    mcp_servers: bool
    bundled_files: int


class HubPluginDetail(HubPlugin):
    skills: List[HubSkill]
    left_out: LeftOut
    # GitHub cut the list of files: some may be missing.
    truncated: bool


class HubFailedFile(Shape):
    path: str
    reason: str


class InstallJob(Shape):
    state: Literal["idle", "running", "done", "partial", "failed", "cancelled"]
    id: Optional[str] = None
    repo: Optional[str] = None
    plugin: Optional[str] = None
    total: int = 0
    done: int = 0
    bytes: int = 0
    current: Optional[str] = None
    imported: List[str] = []
    unchanged: List[str] = []
    failed: List[HubFailedFile] = []
    error: Optional[str] = None
    started_at: Optional[float] = None
    finished_at: Optional[float] = None


class InstallRequest(BaseModel):
    repo: str = Field(max_length=150)
    plugin: str = Field(max_length=200)


class Uninstalled(Shape):
    removed: List[str]


def _job_view(job: Optional[skill_hub.Job]) -> Dict[str, Any]:
    """The job, its reasons in the interface's language."""
    if job is None:
        return {"state": "idle"}
    view = job.to_dict()
    view["error"] = translate(view["error"])
    view["failed"] = [{**item, "reason": translate(item["reason"])} for item in view["failed"]]
    return view


def installed_sources() -> Set[str]:
    from app.core.db import SessionLocal
    from app.domain.models.skills import ImportedSkill

    with SessionLocal() as db:
        return {row[0] for row in db.query(ImportedSkill.source).all() if row[0]}


def import_all(principal: Principal) -> Callable[[List[Tuple[Any, str]]], List[Tuple[Any, str, bool]]]:
    """The job's importer: every skill off, audited, in one session."""

    def run(ready: List[Tuple[Any, str]]) -> List[Tuple[Any, str, bool]]:
        from app.core.db import SessionLocal
        from app.skills import imported_skills

        kept: List[Tuple[Any, str, bool]] = []
        with SessionLocal() as db:
            for parsed, url in ready:
                _, _, changed = imported_skills.import_skill(
                    db, parsed, source=url, principal_id=principal.id, workspace_id=principal.workspace_id
                )
                kept.append((parsed, url, changed))
        return kept

    return run


@router.get("", response_model=HubSource)
async def browse(
    repo: str = Query(default="", max_length=150), principal: Principal = Depends(resolve_principal)
) -> Dict[str, Any]:
    require_admin(principal, _ADMIN_ONLY)
    offered = skill_hub.sources()
    with http_errors(skill_hub.HubError):
        found = await skill_hub.browse(repo or offered[0], installed_sources())
    return {**found, "sources": offered}


@router.get("/plugin", response_model=HubPluginDetail)
async def plugin(
    repo: str = Query(max_length=150),
    name: str = Query(max_length=200),
    principal: Principal = Depends(resolve_principal),
) -> Dict[str, Any]:
    require_admin(principal, _ADMIN_ONLY)
    with http_errors(skill_hub.HubError):
        found = await skill_hub.details(repo, name, installed_sources())
    for item in found["skills"]:
        item["error"] = translate(item["error"])
    return found


@router.delete("/plugin", response_model=Uninstalled)
async def uninstall(
    repo: str = Query(max_length=150),
    name: str = Query(max_length=200),
    principal: Principal = Depends(resolve_principal),
) -> Dict[str, Any]:
    from app.core.db import SessionLocal
    from app.domain.models.skills import ImportedSkill
    from app.skills.imported_skills import delete_skill

    require_admin(principal, _ADMIN_ONLY)
    with http_errors(skill_hub.HubError):
        urls = set(await skill_hub.plugin_sources(repo, name))
    removed: List[str] = []
    with SessionLocal() as db:
        rows = db.query(ImportedSkill).filter(ImportedSkill.source.in_(urls)).all() if urls else []
        for row in rows:
            if delete_skill(db, row.id, principal_id=principal.id, workspace_id=principal.workspace_id):
                removed.append(row.name)
    return {"removed": sorted(removed)}


@router.get("/install", response_model=InstallJob)
async def install_state(principal: Principal = Depends(resolve_principal)) -> Dict[str, Any]:
    require_admin(principal, _ADMIN_ONLY)
    return _job_view(skill_hub.current())


@router.post("/install", response_model=InstallJob)
async def install(request: InstallRequest, principal: Principal = Depends(resolve_principal)) -> Dict[str, Any]:
    require_admin(principal, _ADMIN_ONLY)
    with http_errors(skill_hub.HubError):
        return _job_view(skill_hub.start(request.repo, request.plugin, import_all(principal)))


@router.delete("/install", response_model=InstallJob)
async def cancel_install(principal: Principal = Depends(resolve_principal)) -> Dict[str, Any]:
    require_admin(principal, _ADMIN_ONLY)
    return _job_view(skill_hub.cancel())
