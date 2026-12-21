"""
@file backend/app/skills/web_search.py
@description Native web-search skill for A.U.R.O.R.A.

Provides controlled internet search through DuckDuckGo. Network capability
is explicitly declared in tool metadata so the central policy engine can
enforce it before execution.
"""

from __future__ import annotations

import json
import logging
from typing import Any, Callable, Dict, List

from duckduckgo_search import DDGS

from app.core.security import Permission
from app.skills.base import BaseSkill, BuiltinSkill, RiskLevel, SkillMetadata, ToolMetadata, object_schema, tool_map

# WEB SEARCH TOOL


logger = logging.getLogger(__name__)


def perform_web_search(query: str) -> str:
    """
    Search the public web and return a compact JSON result set.
    """
    if not query.strip():
        raise ValueError("Search query cannot be empty: say what to search for.")

    try:
        results = DDGS().text(query, max_results=3)

        if not results:
            return "No web results found."

        return json.dumps(results, ensure_ascii=False)

    except Exception as exc:  # noqa: BLE001 - a search error becomes the tool's answer
        logger.warning("Web search failed: %s", exc)
        return f"Web search error: {exc}"


# WEB SEARCH SKILL


class WebSearchSkill(BuiltinSkill):
    """
    Provides controlled access to public web search.
    """

    _definition = SkillMetadata(
        name="web_search",
        description="Searches public web content for current or externally verified information.",
        version="1.0.0",
    )

    @property
    def tools(self) -> List[Callable[..., Any]]:
        """
        Return the executable web-search tool.
        """
        return [perform_web_search]

    def get_tool_metadata(self) -> Dict[str, ToolMetadata]:
        """
        Return web-search security and execution metadata.
        """
        return tool_map(
            ToolMetadata(
                name="perform_web_search",
                examples=[
                    "cerca su internet",
                    "cerca online",
                    "notizie",
                    "ultime",
                    "search the web",
                    "look up online",
                    "news",
                    "latest",
                ],
                description=("Search the public internet using DuckDuckGo."),
                risk_level=RiskLevel.MEDIUM,
                requires_approval=False,
                permissions_required=[Permission.NETWORK_ACCESS.value],
                network_access=True,
                filesystem_access=False,
                max_runtime=20,
                max_output=8000,
                max_cost=0.0,
                idempotent=True,
                input_schema=object_schema({"query": {"type": "string", "minLength": 1}}, ["query"]),
                output_schema={"type": "string"},
                sandbox_profile="network",
                audit_policy="standard",
            )
        )


def get_skill() -> BaseSkill:
    """
    Create the web-search skill instance.
    """
    return WebSearchSkill()
