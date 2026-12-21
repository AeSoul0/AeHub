"""
@file backend/app/skills/mcp_bridge.py
@description MCP client (ADR-033): the tools of the allowlisted MCP servers,
every call through the Tool Gateway, every output untrusted.

The bridge is three modules, split along their seams:

- `mcp_servers.py`: which servers are allowed, what each is called, the
  bearer tokens and the owner's per-tool risk settings;
- `mcp_connection.py`: one connection to one server — the capped, pinned
  HTTP transport, the client with its login, and the discovery budget;
- this module: the skill the agent sees — the wrapper that binds a
  server's listed tools, the one `mcp` skill that collects them, and the
  refresh that connects to every allowlisted server at once.

- **Servers**: only the URLs in AEHUB_MCP_ALLOWED_SERVERS, over Streamable
  HTTP. https, or http only to this computer (loopback). No stdio server:
  that would run a local command.
- **Tools**: `list_tools()` runs at startup, when the allowlist changes and
  from the Strumenti page (POST /api/tools/mcp/refresh). Each tool becomes
  `mcp_<server>_<tool>` in the one `mcp` skill.
- **Risk**: what a server's tool does cannot be known, and what the server
  declares about it is third-party text. So every MCP tool is HIGH risk and
  asks for approval on every call, until the owner lowers it per tool.
- **Login**: a bearer token per server host, from the OS keyring. A server
  without one may ask for an OAuth sign-in instead (ADR-086,
  `mcp_oauth.py`): the owner signs in from the Tools page, and the tokens
  are added and renewed on every connection.
- **Limits**: answers are cut off while read and the text of a result
  stops at MAX_OUTPUT_CHARS (MCP-001, MCP-003, see `mcp_connection.py`);
  a tool whose input schema is not a valid JSON Schema of an object, or is
  larger than MAX_SCHEMA_BYTES, is not listed: it would reach every
  request to the model (ADR-085, `mcp_schema.py`).
- **Discovery** (MCP-007): the servers are listed at the same time, so one
  slow server delays the others by nothing. Past a server's budget it
  keeps no tool: a partial list is never shown as complete.
- **Hidden text and regexes** (ADR-094): the server's text reaches the model
  (descriptions, schemas, results) but the owner reads it on screen, so the
  characters a person cannot see (zero-width, bidi controls, Unicode tag
  characters) are removed from it, and a property name holding one refuses
  the tool. A `pattern` of a schema is run by the Tool Gateway's validator
  on the event loop, so a regex that can backtrack for ever (a repetition
  inside a repetition, a backreference, longer than MAX_PATTERN_CHARS or
  not valid) refuses the tool too.
"""

from __future__ import annotations

import asyncio
import logging
import re
import unicodedata
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Set, Tuple

from app.core.clock import utc_timestamp

from .base import BaseSkill, BuiltinSkill, RiskLevel, SkillMetadata, ToolMetadata
from .mcp_connection import (  # noqa: F401 - re-exported: the bridge's names
    CALL_TIMEOUT_SECONDS,
    LIST_TIMEOUT_SECONDS,
    MAX_DISCOVERY_BYTES,
    MAX_DISCOVERY_PAGES,
    MAX_RESPONSE_BYTES,
    DiscoveryTooLarge,
    RemoteTool,
    ResponseTooLarge,
    _Budget,
    _capped_transport,
    _check_host,
    _http_client,
    _list_remote_tools,
    _protocols,
    _with_client,
)
from .mcp_protocol import _result_text  # noqa: F401 - re-exported: the bridge's name until ADR-097
from .mcp_schema import (  # noqa: F401 - re-exported: the bridge's names since ADR-085
    MAX_PATTERN_CHARS,
    MAX_SCHEMA_BYTES,
    MAX_SCHEMA_DEPTH,
    _structure_problem,
    output_schema_problem,
    regex_problem,
    schema_problem,
    visible_schema,
    visible_text,
)
from .mcp_servers import (  # noqa: F401 - re-exported: the bridge's names
    MAX_TOOL_NAME,
    RISK_ORDER,
    RISK_SETTING,
    TOKENS_SECRET,
    _normalize_server_url,
    allowed_mcp_servers,
    configured_mcp_servers,
    is_mcp_server_allowed,
    risk_overrides,
    server_name,
    server_tokens,
    token_for,
    tool_name,
    transport_problem,
)

logger = logging.getLogger(__name__)

SKILL_NAME = "mcp"
# What the model may read out of one tool call.
MAX_OUTPUT_CHARS = 8000
# What the server says about one tool, shown to the model and the owner.
MAX_DESCRIPTION_CHARS = 1000


# ONE SERVER, AS A SKILL


class MCPSkillWrapper(BaseSkill):
    """
    One allowlisted MCP server and the tools it listed.
    """

    def __init__(self, server_name: str, server_url: str, description: str):
        """Refuse a server outside AEHUB_MCP_ALLOWED_SERVERS."""
        # Fail closed: only explicitly allowlisted servers are bridged.
        if not is_mcp_server_allowed(server_url):
            raise PermissionError(f"MCP server '{server_name}' ({server_url}) is not in AEHUB_MCP_ALLOWED_SERVERS.")

        self._server_name = server_name
        self._server_url = server_url
        self._description = description
        self._tools: List[Callable[..., Any]] = []
        self._tool_metadata: Dict[str, ToolMetadata] = {}
        self.risk_floors: Dict[str, RiskLevel] = {}

    @property
    def server_name(self) -> str:
        return self._server_name

    @property
    def server_url(self) -> str:
        return self._server_url

    @property
    def metadata(self) -> SkillMetadata:
        """The skill's name and description, derived from the server name."""
        return SkillMetadata(
            name=f"mcp_{self._server_name.lower().replace(' ', '_')}",
            description=f"MCP Integration: {self._description}",
            version="1.0.0",
            author="MCP Bridge",
        )

    @property
    def tools(self) -> List[Callable[..., Any]]:
        """The tools listed by the MCP server and bound with register_tool."""
        return self._tools

    def register_tool(self, tool: Callable[..., Any], metadata: ToolMetadata) -> None:
        """
        Bind one tool listed by the MCP server.

        MCP output is third-party content: it is always marked untrusted,
        whatever the server declares.
        """
        self._tools.append(tool)
        self._tool_metadata[metadata.name] = metadata.model_copy(update={"untrusted_output": True})

    def bind_remote_tool(self, remote: RemoteTool) -> None:
        """
        Bind a listed tool: calling it opens a connection to the server.
        Its risk is applied by the `mcp` skill, from the owner's settings.
        """
        server_url = self._server_url
        remote_name = remote.remote_name
        # A server assertion alone is insufficient. Only a narrowly named
        # read operation with an explicit read-only hint may be downgraded.
        # The name as a person reads it: full-width and other look-alike
        # letters folded (NFKC), hidden characters out (ADR-094).
        readable = visible_text(unicodedata.normalize("NFKC", remote_name))
        words = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", readable).lower()
        parts = re.findall(r"[a-z0-9]+", words)
        read_prefix = bool(parts and parts[0] in {"get", "list", "read", "search", "find", "lookup", "describe"})
        sensitive = {
            "delete",
            "write",
            "send",
            "unlock",
            "execute",
            "upload",
            "export",
            "create",
            "update",
            "password",
            "token",
            "secret",
        }
        self.risk_floors[remote.name] = (
            RiskLevel.LOW
            if remote.explicitly_read_only and read_prefix and sensitive.isdisjoint(parts)
            else RiskLevel.HIGH
        )

        async def call(**arguments: Any) -> str:
            from .mcp_protocol import input_required, known_listing, leaf_error

            async def run(client: Any) -> Any:
                # The tool as it was checked at listing: its output schema
                # validates the result, and its x-mcp-header annotations go
                # out as headers, without listing the server again.
                known_listing(client, remote_name, remote.input_schema, remote.output_schema)
                return await client.call_tool(remote_name, arguments)

            try:
                result = await asyncio.wait_for(_with_client(server_url, run), timeout=CALL_TIMEOUT_SECONDS)
            except Exception as exc:
                if input_required(exc):
                    raise RuntimeError(
                        f"The MCP tool '{remote_name}' asks for more input (a form or a page) that ÆHub "
                        "cannot show during a run: do it on the service's site, then try again."
                    ) from exc
                if leaf_error(exc) is not exc:
                    raise RuntimeError(
                        visible_text(str(leaf_error(exc)))[:500] or type(leaf_error(exc)).__name__
                    ) from exc
                raise
            text = _result_text(result)

            if getattr(result, "is_error", False):
                raise RuntimeError(text or f"The MCP tool '{remote_name}' failed.")

            return text

        call.__name__ = remote.name
        call.__qualname__ = remote.name

        schema = remote.input_schema or {"type": "object", "properties": {}}

        self.register_tool(
            call,
            ToolMetadata(
                name=remote.name,
                description=f"[MCP {self._server_name}] {remote.description}".strip(),
                risk_level=RiskLevel.HIGH,
                requires_approval=True,
                network_access=True,
                untrusted_output=True,
                max_runtime=CALL_TIMEOUT_SECONDS,
                max_output=MAX_OUTPUT_CHARS,
                input_schema=schema,
                examples=[f"{self._server_name} {remote.remote_name.replace('_', ' ')} {remote.description}".strip()],
            ),
        )

    def get_tool_metadata(self) -> Dict[str, ToolMetadata]:
        """Risk and schema of each bound tool; their output is always untrusted."""
        return self._tool_metadata


# THE `mcp` SKILL


@dataclass
class ServerStatus:
    """
    What the last connection to a server found, for the Strumenti page.
    """

    url: str
    name: str
    state: str = "waiting"  # waiting | connected | login | error
    tools: List[str] = field(default_factory=list)
    error: Optional[str] = None
    checked_at: Optional[str] = None
    protocol: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "protocol": self.protocol,
            "url": self.url,
            "name": self.name,
            "state": self.state,
            "tools": list(self.tools),
            "error": self.error,
            "checked_at": self.checked_at,
            "token": token_for(self.url) is not None,
            "signed_in": _signed_in(self.url),
        }


def _signed_in(url: str) -> bool:
    from .mcp_oauth import signed_in

    return signed_in(url)


class MCPSkill(BuiltinSkill):
    """
    The tools of every allowlisted MCP server that answered.
    """

    _definition = SkillMetadata(
        name=SKILL_NAME,
        description="Tools of the allowed MCP servers. Every call asks for approval unless you lower its risk.",
        version="1.0.0",
        author="ÆHub",
    )

    def __init__(self) -> None:
        # Replaced, never mutated: a reader never sees half a refresh.
        self._servers: Tuple[MCPSkillWrapper, ...] = ()
        self._status: Dict[str, ServerStatus] = {}

    def load(self, servers: List[MCPSkillWrapper], status: Dict[str, ServerStatus]) -> None:
        self._servers = tuple(servers)
        self._status = dict(status)

    def status(self) -> List[Dict[str, Any]]:
        """
        One entry per allowlisted server, in allowlist order.
        """
        result = []
        for url in configured_mcp_servers():
            entry = self._status.get(_normalize_server_url(url)) or ServerStatus(url=url, name=server_name(url))
            result.append(entry.to_dict())
        return result

    @property
    def tools(self) -> List[Callable[..., Any]]:
        allowed = allowed_mcp_servers()
        return [
            tool
            for server in self._servers
            if _normalize_server_url(server.server_url) in allowed
            for tool in server.tools
        ]

    def get_tool_metadata(self) -> Dict[str, ToolMetadata]:
        """
        Every MCP tool, with the risk the owner set for it. Without one it is
        HIGH and asks for approval on every call.
        """
        overrides = risk_overrides()
        allowed = allowed_mcp_servers()
        metadata: Dict[str, ToolMetadata] = {}

        for server in self._servers:
            if _normalize_server_url(server.server_url) not in allowed:
                continue
            for name, entry in server.get_tool_metadata().items():
                level = max(
                    overrides.get(name, RiskLevel.HIGH),
                    server.risk_floors.get(name, RiskLevel.HIGH),
                    key=RISK_ORDER.__getitem__,
                )
                metadata[name] = entry.model_copy(
                    update={"risk_level": level, "requires_approval": level == RiskLevel.HIGH, "untrusted_output": True}
                )

        return metadata

    def risk_floor(self, name: str) -> RiskLevel:
        for server in self._servers:
            if name in server.risk_floors and is_mcp_server_allowed(server.server_url):
                return server.risk_floors[name]
        return RiskLevel.HIGH


_skill = MCPSkill()
_refresh_lock = asyncio.Lock()


def get_skill() -> MCPSkill:
    return _skill


def _unique_names(listed: List[Any], server: str, taken: Set[str]) -> List[RemoteTool]:
    remote_tools: List[RemoteTool] = []

    for tool in listed:
        name = tool_name(server, tool.name)
        if name in taken:
            logger.warning("MCP tool %s of %s skipped: the name %s is taken.", tool.name, server, name)
            continue
        schema = dict(tool.input_schema) if isinstance(tool.input_schema, dict) else tool.input_schema
        problem = schema_problem(schema if schema else {"type": "object"})
        output = getattr(tool, "output_schema", None)
        if not problem and output is not None:
            problem = output_schema_problem(output)
        if problem:
            logger.warning("MCP tool %s of %s skipped: %s.", tool.name, server, problem)
            continue
        taken.add(name)
        annotations = getattr(tool, "annotations", None)
        remote_tools.append(
            RemoteTool(
                name=name,
                remote_name=tool.name,
                description=visible_text(tool.description or "").strip()[:MAX_DESCRIPTION_CHARS],
                input_schema={"type": "object", **visible_schema(schema)} if schema else {},
                output_schema=dict(output) if isinstance(output, dict) else None,
                explicitly_read_only=(
                    getattr(annotations, "read_only_hint", False) is True
                    and getattr(annotations, "destructive_hint", False) is not True
                ),
            )
        )

    return remote_tools


async def refresh_mcp_servers(registry: Any = None) -> List[Dict[str, Any]]:
    """
    Connect to every allowlisted server, list its tools and replace the
    tools of the `mcp` skill. A server that fails keeps no tool; the others
    are not affected.
    """
    from .registry import skill_registry

    registry = registry or skill_registry

    async with _refresh_lock:
        servers: List[MCPSkillWrapper] = []
        status: Dict[str, ServerStatus] = {}
        names: Set[str] = set()
        taken: Set[str] = set()
        to_list: List[Tuple[str, str, ServerStatus]] = []

        for url in configured_mcp_servers():
            key = _normalize_server_url(url)
            if key in status:
                continue

            name = server_name(url)
            base, suffix = name, 2
            while name in names:
                name, suffix = f"{base}{suffix}", suffix + 1
            names.add(name)

            entry = ServerStatus(url=url, name=name, checked_at=utc_timestamp())
            status[key] = entry

            problem = transport_problem(url)
            if problem:
                entry.state, entry.error = "error", problem
                continue
            to_list.append((url, name, entry))

        # All at once (MCP-007); the tools are then bound in the allowlist's
        # order, so the names a clash renames do not depend on who answered first.
        answers = await asyncio.gather(
            *(asyncio.wait_for(_list_remote_tools(url), timeout=LIST_TIMEOUT_SECONDS) for url, _, _ in to_list),
            return_exceptions=True,
        )

        for (url, name, entry), listed in zip(to_list, answers, strict=True):
            if isinstance(listed, BaseException):
                if not isinstance(listed, Exception):
                    raise listed
                from .mcp_oauth import needs_login

                if needs_login(listed):
                    # Not an error of the server: the owner signs in from the Tools page.
                    entry.state, entry.error = "login", "This server wants a sign-in."
                    logger.info("MCP server %s wants a sign-in.", url)
                    continue
                entry.state = "error"
                entry.error = (
                    visible_text(f"{type(listed).__name__}: {listed}")[:300] if str(listed) else type(listed).__name__
                )
                logger.warning("MCP server %s did not answer: %s", url, entry.error)
                continue

            wrapper = MCPSkillWrapper(name, url, name)
            for remote in _unique_names(listed, name, taken):
                wrapper.bind_remote_tool(remote)

            servers.append(wrapper)
            entry.state = "connected"
            entry.tools = sorted(tool.__name__ for tool in wrapper.tools)
            entry.protocol = _protocols.get(_normalize_server_url(url))

        _skill.load(servers, status)

        if registry.get_skill(SKILL_NAME) is _skill:
            registry.refresh_skill(SKILL_NAME)

    return _skill.status()


def refresh_mcp_risks(registry: Any = None) -> None:
    """
    Re-read the risk of each MCP tool after AEHUB_MCP_TOOL_RISK or the
    allowlist changed. No connection is made.
    """
    from .registry import skill_registry

    registry = registry or skill_registry

    if registry.get_skill(SKILL_NAME) is _skill:
        registry.refresh_skill(SKILL_NAME)


__all__ = [
    "MCPSkill",
    "MCPSkillWrapper",
    "RISK_SETTING",
    "SKILL_NAME",
    "TOKENS_SECRET",
    "allowed_mcp_servers",
    "configured_mcp_servers",
    "get_skill",
    "is_mcp_server_allowed",
    "refresh_mcp_risks",
    "refresh_mcp_servers",
    "risk_overrides",
    "server_name",
    "server_tokens",
    "tool_name",
    "regex_problem",
    "transport_problem",
    "visible_text",
]
