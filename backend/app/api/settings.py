"""
@file backend/app/api/settings.py
@description Settings and first-run setup for the Control Plane (M12).

GET  /api/settings             model roles, prices and limits with where each
                               value comes from; which secrets are set (never
                               their values); configuration issues; whether
                               the first-run setup is done.
PUT  /api/settings             change settings without a restart (admin).
                               Invalid values are refused as a whole (422).
POST /api/settings/onboarding  mark the first-run setup done (admin). Refused
                               (409) while an error would stop every run.
GET  /api/settings/provider-models/{provider}
                               the models openai, openrouter or local offer,
                               for the role editor (F4); OpenRouter with
                               prices. Suggestions: nothing is saved.
GET  /api/settings/provider-limits
                               what is left of each provider in use: the
                               ChatGPT plan's windows, OpenRouter's key
                               credit, Anthropic's rate limits, or "not
                               available" (ADR-099). ?refresh=true asks again.

Secrets are not editable here: the launcher keeps them in the OS keyring.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any, Dict, List, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.api.guards import require_admin
from app.api.shapes import Shape
from app.core.runtime_config import ATTACHMENT_SETTINGS, SettingGroup, SettingKind, Source
from app.core.security import Principal, resolve_principal
from app.core.settings_service import Severity

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/settings", tags=["settings"])
_ADMIN_ONLY = "Only an admin can change settings."


class SettingsUpdate(BaseModel):
    # Setting name -> new value; null or "" goes back to the environment.
    values: Dict[str, Optional[str]] = Field(default_factory=dict, max_length=64)
    confirm_mcp_downgrade: bool = False


class SettingField(Shape):
    """One editable setting, its value and where the value comes from."""

    name: str
    group: SettingGroup
    label: str
    kind: SettingKind
    help: str
    default: str
    value: str
    source: Source
    # The accepted values of a "choice" setting.
    options: List[str]


class SecretStatus(Shape):
    """A secret: whether it is set, never its value."""

    name: str
    label: str
    used_for: str
    configured: bool


class ConfigIssue(Shape):
    code: str
    severity: Severity
    # English, for the log; the pages say it from code and params.
    message: str
    setting: Optional[str]
    # The values inside the message (provider, folder, packages, ...).
    params: Dict[str, str]


class PriceInUse(Shape):
    """The price a model is charged at now, USD per 1M tokens (point 8)."""

    input: Optional[float]
    output: Optional[float]
    # manual (AEHUB_MODEL_PRICES) | litellm (published) | plan | null: unknown
    source: Optional[str]


class RoutedModel(Shape):
    model: str
    providers: List[str]
    roles: List[str]
    # A price of the owner's (or a plan): AEHUB_MODEL_PRICES has it.
    priced: bool
    catalog_price: Optional[Dict[str, float]] = None
    price: Optional[PriceInUse] = None


class RoleChain(Shape):
    """A role's chain as the engine uses it now; custom when set in AEHUB_MODEL_ROLES."""

    chain: List[str]
    custom: bool


class RoleChains(Shape):
    architect: RoleChain
    research: RoleChain
    critic: RoleChain
    fast_worker: RoleChain
    triage: RoleChain


class ProviderState(Shape):
    key: bool
    needs_key: bool


class LocalProviderState(ProviderState):
    base_url: str


class ProviderStates(Shape):
    openai: ProviderState
    openrouter: ProviderState
    groq: ProviderState
    anthropic: ProviderState
    google: ProviderState
    local: LocalProviderState
    chatgpt: ProviderState
    claude_code: ProviderState
    mistral: ProviderState
    vibe: ProviderState
    gemini_plan: ProviderState


class Workspace(Shape):
    path: str
    exists: bool


class Onboarding(Shape):
    completed: bool
    completed_at: Optional[str]


class SettingsView(Shape):
    """What the settings pages read: never a secret's value."""

    models: List[RoutedModel]
    roles: RoleChains
    providers: ProviderStates
    workspace: Workspace
    settings: List[SettingField]
    secrets: List[SecretStatus]
    issues: List[ConfigIssue]
    ready: bool
    onboarding: Onboarding


class ModelPrice(Shape):
    # USD per 1M tokens.
    input: float
    output: float


class ProviderModel(Shape):
    """One model a provider offers, for the role editor (F4)."""

    id: str
    name: str
    context: Optional[int]
    # When the provider publishes it (OpenRouter).
    price: Optional[ModelPrice]
    # Whether it reads images, where the provider says so (roadmap point 4b).
    images: Optional[bool] = None


class ProviderModels(Shape):
    provider: str
    models: List[ProviderModel]


class LimitWindow(Shape):
    name: str
    model: Optional[str] = None
    used_percent: Optional[float]
    limit: Optional[float]
    remaining: Optional[float]
    window_minutes: Optional[int]
    resets_in_seconds: Optional[int]
    resets_at: Optional[str]


class LimitBalance(Shape):
    currency: str
    remaining: Optional[float]
    limit: Optional[float]
    used: Optional[float]
    used_month: Optional[float]
    resets: Optional[str]


class ProviderLimit(Shape):
    """What can be known of one provider's limits (ADR-099)."""

    provider: str
    # plan | credit
    kind: str
    # ok | unavailable | offline | unauthorized | signed_out | limited | unexpected
    state: str
    reason: str
    balance: Optional[LimitBalance]
    windows: List[LimitWindow]
    at: Optional[float]
    source: str
    manage_url: Optional[str]


class ProviderLimits(Shape):
    providers: List[ProviderLimit]


@router.get("", response_model=SettingsView)
async def get_settings(principal: Principal = Depends(resolve_principal)) -> Dict[str, Any]:
    from app.core.db import SessionLocal
    from app.core.settings_service import settings_view

    del principal

    with SessionLocal() as db:
        return settings_view(db)


@router.put("", response_model=SettingsView)
async def update_settings(update: SettingsUpdate, principal: Principal = Depends(resolve_principal)) -> Dict[str, Any]:
    from app.core.db import SessionLocal
    from app.core.settings_service import SettingsValidationError, save_settings, settings_view, validate_changes

    require_admin(principal, _ADMIN_ONLY)

    with SessionLocal() as db:
        try:
            if "AEHUB_MCP_TOOL_RISK" in update.values:
                from app.core.runtime_config import candidate_values
                from app.skills.base import RiskLevel
                from app.skills.mcp_bridge import get_skill, risk_overrides
                from app.skills.mcp_servers import RISK_ORDER

                before = risk_overrides()
                with candidate_values(validate_changes(update.values)):
                    after = risk_overrides()
                for name, level in after.items():
                    if RISK_ORDER[level] >= RISK_ORDER[before.get(name, RiskLevel.HIGH)]:
                        continue
                    if RISK_ORDER[level] < RISK_ORDER[get_skill().risk_floor(name)]:
                        raise SettingsValidationError(
                            {"AEHUB_MCP_TOOL_RISK": f"{name} must keep its minimum risk level."}
                        )
                    if not update.confirm_mcp_downgrade:
                        raise SettingsValidationError(
                            {"AEHUB_MCP_TOOL_RISK": "Confirm the MCP risk downgrade explicitly."}
                        )
            # A synchronous transaction with its audit record: off the event loop.
            await asyncio.to_thread(
                save_settings, db, update.values, principal_id=principal.id, workspace_id=principal.workspace_id
            )
        except SettingsValidationError as exc:
            raise HTTPException(
                status_code=422, detail={"message": "Settings not saved.", "errors": exc.errors}
            ) from exc

        _apply_mcp_changes(update.values)
        _apply_app_changes(update.values)
        await _announce_interface(update.values, principal)

        return settings_view(db)


INTERFACE_SETTINGS = {
    *ATTACHMENT_SETTINGS,
    "AEHUB_UI_LANGUAGE",
    "AEHUB_VOICE_LANGUAGE_WARNING",
    "AEHUB_VOICE",
    "AEHUB_TTS_ENGINE",
    "AEHUB_TTS_VOICE",
    "AEHUB_ELEVENLABS_VOICE",
    "AEHUB_SPACEXAI_VOICE",
    "AEHUB_SPACEXAI_LANGUAGE",
    "AEHUB_WAKE_WORD",
    "AEHUB_WAKE_SENSITIVITY",
    "AEHUB_BARGE_IN",
    "AEHUB_BUSY_MESSAGES",
}


async def _announce_interface(changes: Dict[str, Any], principal: Principal) -> None:
    """
    The language, the voice or the notice changed: every open page switches
    at once (ADR-034).
    """
    if not INTERFACE_SETTINGS.intersection(changes):
        return

    from app.core.event_bus import event_bus
    from app.core.interface import interface_state

    try:
        await event_bus.publish(
            "control-plane", "interface.changed", interface_state(), workspace_id=principal.workspace_id
        )
    except Exception as exc:  # noqa: BLE001 - the setting is saved; the pages read it again on their next load
        logger.warning("interface.changed not sent: %s", exc)


def _apply_app_changes(changes: Dict[str, Any]) -> None:
    """
    The app list decides which tools the apps skill offers (ADR-035): the
    next run sees the new list.
    """
    if "AEHUB_APPS" not in changes:
        return

    from app.skills.registry import skill_registry

    if skill_registry.get_skill("apps") is not None:
        skill_registry.refresh_skill("apps")


_mcp_refreshes: set[asyncio.Task[Any]] = set()


def _apply_mcp_changes(changes: Dict[str, Any]) -> None:
    """
    A new risk applies to the next run; a new allowlist reconnects in the
    background (ADR-033), so the save does not wait for the servers.
    """
    from app.skills.mcp_bridge import refresh_mcp_risks, refresh_mcp_servers

    if "AEHUB_MCP_TOOL_RISK" in changes or "AEHUB_MCP_ALLOWED_SERVERS" in changes:
        refresh_mcp_risks()

    if "AEHUB_MCP_ALLOWED_SERVERS" in changes:
        task = asyncio.create_task(refresh_mcp_servers())
        _mcp_refreshes.add(task)
        task.add_done_callback(_mcp_refreshes.discard)


@router.get("/provider-models/{provider}", response_model=ProviderModels)
async def list_provider_models(
    provider: Literal[
        "openai",
        "openrouter",
        "local",
        "groq",
        "anthropic",
        "google",
        "chatgpt",
        "claude_code",
        "mistral",
        "vibe",
        "gemini_plan",
    ],
    principal: Principal = Depends(resolve_principal),
) -> Dict[str, Any]:
    import asyncio

    from app.agent_engine.catalog import CatalogUnavailable, provider_models

    del principal

    if provider == "chatgpt":
        # The models the signed-in plan lists (ADR-092).
        from app.llm_config import chatgpt_plan

        try:
            return {"provider": provider, "models": await chatgpt_plan.models()}
        except chatgpt_plan.NotSignedIn as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        except Exception as exc:  # noqa: BLE001 - OpenAI unreachable or refusing: told without the token
            kind = type(exc).__name__
            raise HTTPException(
                status_code=503, detail=f"The ChatGPT plan's models cannot be listed ({kind})."
            ) from exc

    try:
        models = await asyncio.to_thread(provider_models, provider)
    except CatalogUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc

    return {"provider": provider, "models": models}


@router.get("/provider-limits", response_model=ProviderLimits)
async def list_provider_limits(
    refresh: bool = False, principal: Principal = Depends(resolve_principal)
) -> Dict[str, Any]:
    from app.llm_config import provider_limits

    del principal
    return {"providers": await provider_limits.limits(refresh=refresh)}


class PriceCatalog(Shape):
    """The providers' prices from LiteLLM (roadmap point 8, ADR-107)."""

    enabled: bool
    # ok | never | offline | unexpected | off
    state: str
    # When the copy on disk was downloaded (seconds since the epoch).
    updated_at: Optional[float]
    models: int
    source_url: str


@router.get("/prices", response_model=PriceCatalog)
async def get_price_catalog(principal: Principal = Depends(resolve_principal)) -> Dict[str, Any]:
    from app.llm_config import price_catalog

    del principal
    return await asyncio.to_thread(price_catalog.status_dict)


@router.post("/prices/refresh", response_model=PriceCatalog)
async def refresh_price_catalog(principal: Principal = Depends(resolve_principal)) -> Dict[str, Any]:
    """Download LiteLLM's prices now; the copy on disk changes only if the new one is right."""
    from dataclasses import asdict

    from app.llm_config import price_catalog

    require_admin(principal, _ADMIN_ONLY)
    return asdict(await asyncio.to_thread(price_catalog.refresh))


@router.post("/onboarding", response_model=SettingsView)
async def finish_onboarding(principal: Principal = Depends(resolve_principal)) -> Dict[str, Any]:
    from app.core.db import SessionLocal
    from app.core.settings_service import SettingsValidationError, complete_onboarding, settings_view

    require_admin(principal, _ADMIN_ONLY)

    with SessionLocal() as db:
        try:
            complete_onboarding(db, principal.id)
        except SettingsValidationError as exc:
            raise HTTPException(
                status_code=409, detail={"message": "Fix the configuration errors first.", "errors": exc.errors}
            ) from exc

        return settings_view(db)
