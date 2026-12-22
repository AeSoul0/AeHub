"""
@file backend/app/skills/mcp_catalog.py
@description The MCP services ÆHub knows how to connect to with one click
(ADR-097).

Each entry is a hosted MCP server over Streamable HTTP whose own site signs
the owner in (OAuth: discovery, client registration, PKCE; ADR-086). The
list only saves typing an address: a service is reached only after the
owner presses "Connect", which adds it to AEHUB_MCP_ALLOWED_SERVERS, and
every tool keeps the risk rules of ADR-033 and ADR-091 (high until the owner
lowers it, never below its floor).

Checked on 2026-12-13: each address answers 401 with protected-resource
metadata and an authorization server that registers clients
(`registration_endpoint`), except Hugging Face, which answers without a
sign-in. A service that changes its address is fixed here, by a release.

**Google** (Gmail, Drive, Calendar, Docs, Sheets, Tasks) has official MCP
servers (`/mcp/v1self`: the endpoint for clients without form elicitation,
which ÆHub's is), but its authorization server registers no client by itself: the
MCP specification's "pre-registration". The owner creates one OAuth client
in Google Cloud, once, and pastes its id and secret on the Tools page; it
serves every Google service. It is kept in the keyring or the vault
(`AEHUB_MCP_GOOGLE_CLIENT`), else the GOOGLE_CLIENT_ID and
GOOGLE_CLIENT_SECRET keys of ADR-046 are used.
"""

from __future__ import annotations

import json
import logging
import os
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

from app.core import split_secret

logger = logging.getLogger(__name__)

GOOGLE = "google"
GOOGLE_CLIENT_SECRET_NAME = "AEHUB_MCP_GOOGLE_CLIENT"  # nosec B105 - the name of the secret
# Google gives a refresh token only when asked for offline access.
GOOGLE_ISSUER = "https://accounts.google.com/"
GOOGLE_AUTHORIZE_PARAMS = {"access_type": "offline", "prompt": "consent"}
# Google's one-page setup of a personal client: it enables the Workspace APIs
# and MCP services and creates the client. The desktop app's address changes
# port at every start, which only a "Desktop app" client accepts (any
# loopback port); elsewhere the address is fixed and a web client is used.
GOOGLE_SETUP = (
    "https://console.cloud.google.com/auth/overview/personal?apis=ws,wsmcp,tasksmcp&clientType={kind}&isAgent=true"
)


@dataclass(frozen=True)
class Service:
    id: str
    name: str
    url: str
    # Who registers the OAuth client: "" (the server itself, or no sign-in)
    # or "google" (the owner's client, pasted once).
    client: str = ""
    # The authorization server a pre-registered client belongs to: the SDK
    # never presents it to another (MCP 2026-07-28, SEP-2352).
    issuer: str = ""


CATALOG: Tuple[Service, ...] = (
    Service("notion", "Notion", "https://mcp.notion.com/mcp"),
    Service("linear", "Linear", "https://mcp.linear.app/mcp"),
    Service("atlassian", "Atlassian (Jira, Confluence)", "https://mcp.atlassian.com/v1/mcp"),
    Service("sentry", "Sentry", "https://mcp.sentry.dev/mcp"),
    Service("canva", "Canva", "https://mcp.canva.com/mcp"),
    Service("miro", "Miro", "https://mcp.miro.com/"),
    Service("vercel", "Vercel", "https://mcp.vercel.com"),
    Service("supabase", "Supabase", "https://mcp.supabase.com/mcp"),
    Service("stripe", "Stripe", "https://mcp.stripe.com"),
    Service("huggingface", "Hugging Face", "https://huggingface.co/mcp"),
    Service("gmail", "Gmail", "https://gmailmcp.googleapis.com/mcp/v1self", GOOGLE, GOOGLE_ISSUER),
    Service("google-drive", "Google Drive", "https://drivemcp.googleapis.com/mcp/v1self", GOOGLE, GOOGLE_ISSUER),
    Service(
        "google-calendar", "Google Calendar", "https://calendarmcp.googleapis.com/mcp/v1self", GOOGLE, GOOGLE_ISSUER
    ),
    Service("google-docs", "Google Docs", "https://docsmcp.googleapis.com/mcp/v1self", GOOGLE, GOOGLE_ISSUER),
    Service("google-sheets", "Google Sheets", "https://sheetsmcp.googleapis.com/mcp/v1self", GOOGLE, GOOGLE_ISSUER),
    Service("google-tasks", "Google Tasks", "https://tasksmcp.googleapis.com/mcp/v1self", GOOGLE, GOOGLE_ISSUER),
)

_BY_ID: Dict[str, Service] = {service.id: service for service in CATALOG}


def _key(url: str) -> str:
    from .mcp_servers import _normalize_server_url

    return _normalize_server_url(url)


def service(service_id: str) -> Optional[Service]:
    return _BY_ID.get(service_id)


def service_for_url(url: str) -> Optional[Service]:
    key = _key(url)
    for entry in CATALOG:
        if _key(entry.url) == key:
            return entry
    return None


def client_kind(url: str) -> str:
    """The `client` of the catalog entry of `url`; "" for any other server."""
    known = service_for_url(url)
    return known.client if known else ""


# THE OWNER'S GOOGLE CLIENT


def google_client() -> Optional[Tuple[str, str]]:
    """The Google OAuth client's id and secret, or None when there is none."""
    try:
        raw = split_secret.read_secret(GOOGLE_CLIENT_SECRET_NAME)
        stored = json.loads(raw) if raw else {}
    except Exception as exc:  # noqa: BLE001 - unreadable: as if not set, logged without its content
        logger.warning("The Google client for MCP cannot be read: %s", type(exc).__name__)
        stored = {}
    if isinstance(stored, dict) and stored.get("id") and stored.get("secret"):
        return str(stored["id"]), str(stored["secret"])
    client_id = (os.getenv("GOOGLE_CLIENT_ID") or "").strip()
    secret = (os.getenv("GOOGLE_CLIENT_SECRET") or "").strip()
    return (client_id, secret) if client_id and secret else None


def google_client_source() -> str:
    """Where the Google client comes from: stored, keys (ADR-046) or none."""
    try:
        if split_secret.read_secret(GOOGLE_CLIENT_SECRET_NAME):
            return "stored"
    except Exception:  # noqa: BLE001 - unreadable counts as not stored
        pass
    return "keys" if google_client() else "none"


def google_setup_url() -> str:
    return GOOGLE_SETUP.format(kind="desktop" if os.getenv("ENVIRONMENT") == "desktop" else "web")


def set_google_client(client_id: str, secret: Optional[str]) -> None:
    """Keep the owner's Google client; None forgets it."""
    value = json.dumps({"id": client_id, "secret": secret}, separators=(",", ":")) if secret else None
    split_secret.write_secret(GOOGLE_CLIENT_SECRET_NAME, value)


def preregistered_client(url: str, redirect_uri: str) -> Optional[Dict[str, object]]:
    """
    The client information to give the MCP SDK for a server that registers
    no client by itself (the MCP specification's pre-registration), or None.
    """
    known = service_for_url(url)
    if known is None or known.client != GOOGLE:
        return None
    client = google_client()
    if client is None:
        return None
    return {
        "issuer": known.issuer or None,
        "client_id": client[0],
        "client_secret": client[1],
        "redirect_uris": [redirect_uri],
        "grant_types": ["authorization_code", "refresh_token"],
        "response_types": ["code"],
        "token_endpoint_auth_method": "client_secret_post",
    }


def authorize_params(url: str) -> Dict[str, str]:
    """What the sign-in page of this server needs added to its address."""
    return dict(GOOGLE_AUTHORIZE_PARAMS) if client_kind(url) == GOOGLE else {}


def with_server(servers: List[str], url: str) -> str:
    """The allowlist value with `url` added (once, keeping the order)."""
    key = _key(url)
    kept = [entry for entry in servers if entry.strip()]
    if all(_key(entry) != key for entry in kept):
        kept.append(url.strip())
    return ",".join(kept)


def without_server(servers: List[str], url: str) -> str:
    """The allowlist value with `url` taken out, however it is spelled."""
    key = _key(url)
    return ",".join(entry for entry in servers if entry.strip() and _key(entry) != key)


__all__ = [
    "CATALOG",
    "GOOGLE",
    "Service",
    "authorize_params",
    "client_kind",
    "google_client",
    "google_client_source",
    "google_setup_url",
    "preregistered_client",
    "service",
    "service_for_url",
    "set_google_client",
    "with_server",
    "without_server",
]
