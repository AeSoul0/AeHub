"""
@file backend/app/skills/mcp_servers.py
@description Which MCP servers the bridge may talk to, what each is called,
and the owner's per-tool risk settings (ADR-033). Split from `mcp_bridge.py`
alongside `mcp_connection.py` (the HTTP transport of one connection).

- **Allowlist**: only the URLs in AEHUB_MCP_ALLOWED_SERVERS, editable in the
  Control Plane. Empty means no MCP server is allowed. URLs are compared in
  a canonical form (scheme and host lowercased, no trailing slash).
- **Transport rule**: a token must never cross the network in clear, so a
  server is https, or http only to this computer (loopback).
- **Names**: a short name per server from its host, and
  `mcp_<server>_<tool>` per tool, safe for every provider's 64-character
  tool-name rules.
- **Tokens**: a bearer token per server host, from the OS keyring through
  AEHUB_MCP_TOKENS (`host=token,...`, or a JSON object for a token holding
  a comma, MCP-004). It is sent only to that host (see `mcp_connection`).
- **Risk**: what a server's tool does cannot be known, so every MCP tool is
  HIGH risk until the owner lowers it per tool (AEHUB_MCP_TOOL_RISK,
  `tool=low|medium|high`); the `mcp` skill applies the floor (ADR-091).
"""

from __future__ import annotations

import ipaddress
import json
import logging
import os
import re
from typing import Dict, List, Optional, Set
from urllib.parse import urlsplit

from app.core.runtime_config import config_value

from .base import RiskLevel

logger = logging.getLogger(__name__)

TOKENS_SECRET = "AEHUB_MCP_TOKENS"
RISK_SETTING = "AEHUB_MCP_TOOL_RISK"

# OpenAI, Anthropic and Gemini accept tool names up to 64 characters.
MAX_TOOL_NAME = 64

_NAME_UNSAFE = re.compile(r"[^a-z0-9_]+")
_GENERIC_LABELS = {"mcp", "api", "www", "server", "servers", "app"}


# ALLOWLIST


def _normalize_server_url(url: str) -> str:
    """
    Canonical form used to compare a server URL with the allowlist.
    """
    parts = urlsplit(url.strip())
    return f"{parts.scheme.lower()}://{parts.netloc.lower()}{parts.path.rstrip('/')}"


def allowed_mcp_servers() -> Set[str]:
    """
    MCP servers the bridge may connect to (AEHUB_MCP_ALLOWED_SERVERS,
    comma-separated URLs, editable in the Control Plane since F5). Empty
    means no MCP server is allowed.
    """
    return {_normalize_server_url(entry) for entry in configured_mcp_servers()}


def configured_mcp_servers() -> List[str]:
    """
    The allowlist as written, for the Control Plane.
    """
    configured = config_value("AEHUB_MCP_ALLOWED_SERVERS", "") or ""
    return [entry.strip() for entry in configured.split(",") if entry.strip()]


def is_mcp_server_allowed(server_url: str) -> bool:
    return _normalize_server_url(server_url) in allowed_mcp_servers()


def _is_loopback(host: str) -> bool:
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def transport_problem(server_url: str) -> Optional[str]:
    """
    Why the client will not connect to this URL, or None. A token must never
    cross the network in clear: plain http only to this computer.
    """
    parts = urlsplit(server_url.strip())
    host = (parts.hostname or "").lower()

    if parts.scheme == "https":
        return None
    if parts.scheme == "http" and _is_loopback(host):
        return None
    return "Only https, or http to this computer (localhost)."


# NAMES


def server_name(server_url: str) -> str:
    """
    A short name for a server, from its host: https://mcp.notion.com/mcp ->
    notion, http://127.0.0.1:9000/mcp -> local9000.
    """
    parts = urlsplit(server_url.strip())
    host = (parts.hostname or "").lower()

    if _is_loopback(host):
        return f"local{parts.port or ''}"

    labels = host.split(".")
    if len(labels) > 1:
        labels = labels[:-1]
    meaningful = [label for label in labels if label not in _GENERIC_LABELS]
    name = _NAME_UNSAFE.sub("_", (meaningful or labels or ["server"])[-1]).strip("_")
    return name or "server"


def tool_name(server: str, remote_name: str) -> str:
    """
    `mcp_<server>_<tool>`, safe for every provider's tool-name rules.
    """
    remote = _NAME_UNSAFE.sub("_", remote_name.lower()).strip("_") or "tool"
    return f"mcp_{server}_{remote}"[:MAX_TOOL_NAME]


# TOKENS


def server_tokens() -> Dict[str, str]:
    """
    host -> bearer token, from AEHUB_MCP_TOKENS (the launcher injects it
    from the OS keyring). Hosts are compared lowercased, port included.

    Two forms: `host=token,host=token`, or a JSON object {"host": "token"}
    for a token that holds a comma (MCP-004). A JSON value that cannot be
    read gives no token, logged without its content.
    """
    raw = (os.getenv(TOKENS_SECRET, "") or "").strip()
    tokens: Dict[str, str] = {}

    if raw.startswith("{"):
        try:
            document = json.loads(raw)
        except ValueError:
            logger.warning("%s is not valid JSON: no MCP token is used.", TOKENS_SECRET)
            return {}
        if not isinstance(document, dict):
            return {}
        for host, token in document.items():
            if isinstance(host, str) and isinstance(token, str) and host.strip() and token.strip():
                tokens[host.strip().lower()] = token.strip()
        return tokens

    for entry in raw.split(","):
        host, separator, token = entry.strip().partition("=")
        if separator and host.strip() and token.strip():
            tokens[host.strip().lower()] = token.strip()

    return tokens


def token_for(server_url: str) -> Optional[str]:
    return server_tokens().get(urlsplit(server_url.strip()).netloc.lower())


# RISK


RISK_ORDER = {RiskLevel.LOW: 0, RiskLevel.MEDIUM: 1, RiskLevel.HIGH: 2}


def parse_risks(raw: str) -> Dict[str, RiskLevel]:
    overrides: Dict[str, RiskLevel] = {}

    for entry in raw.split(","):
        name, separator, level = entry.strip().partition("=")
        if not separator:
            continue
        try:
            overrides[name.strip()] = RiskLevel(level.strip().lower())
        except ValueError:
            continue

    return overrides


def risk_overrides() -> Dict[str, RiskLevel]:
    return parse_risks(config_value(RISK_SETTING, "") or "")


__all__ = [
    "MAX_TOOL_NAME",
    "RISK_ORDER",
    "RISK_SETTING",
    "TOKENS_SECRET",
    "allowed_mcp_servers",
    "configured_mcp_servers",
    "is_mcp_server_allowed",
    "parse_risks",
    "risk_overrides",
    "server_name",
    "server_tokens",
    "token_for",
    "tool_name",
    "transport_problem",
]
