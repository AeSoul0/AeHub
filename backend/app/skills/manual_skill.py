"""
@file backend/app/skills/manual_skill.py
@description ÆHub's own documentation for the model (roadmap point 15,
ADR-115): the HTTP API reference and the guides, searched and read one
section at a time.

    search_docs   LOW   the sections that hold the words, best first;
                        api_only keeps to the API reference (docs/developers)
    read_docs     LOW   one section of a page, by its heading, at most
                        6000 characters

The pages are the repository's own (docs/), read-only; nothing of the
user's is read. A missing folder answers "not available", never a guess.
"""

from __future__ import annotations

import asyncio
from typing import Any, Callable, Dict, List

from app.manual import library

from .base import BaseSkill, BuiltinSkill, RiskLevel, SkillMetadata, ToolFactory, ToolMetadata, tool_map

API_GROUPS = ("developers",)
MAX_HITS = 8

EXAMPLES = {
    "search_docs": [
        "documentazione api",
        "endpoint",
        "come si chiama l'api",
        "cerca nella documentazione",
        "manuale di aehub",
        "api documentation",
        "which endpoint",
        "search the docs",
        "aehub manual",
        "http api reference",
    ],
    "read_docs": [
        "leggi la sezione",
        "apri la pagina della documentazione",
        "sezione del manuale",
        "read the section",
        "open the docs page",
        "section of the manual",
    ],
}


def _search(query: str, api_only: bool) -> str:
    if library.root() is None:
        return "The documentation is not available in this installation."
    hits = library.search(query, MAX_HITS, API_GROUPS if api_only else None)
    if not hits:
        return f"Nothing in the documentation matches '{query.strip()}'."
    lines = [
        f"- {hit.path} › {hit.heading}" + (f" (#{hit.anchor})" if hit.anchor else "") + f"\n  {hit.snippet}"
        for hit in hits
    ]
    return "Sections found (read one with read_docs, page and heading):\n" + "\n".join(lines)


def _read(page: str, heading: str) -> str:
    try:
        item, found, text, cut = library.section(page, heading)
    except library.ManualError as error:
        return str(error)
    where = f"{item.path} › {found.text}" if found else item.path
    return f"[{where}]\n{text}" + ("\n\n[… cut: read the next heading for the rest]" if cut else "")


async def search_docs(query: str, api_only: bool = False) -> str:
    """
    Search ÆHub's own documentation (guides and the HTTP API reference) for these words.
    """
    return await asyncio.to_thread(_search, query, api_only)


async def read_docs(page: str, heading: str = "") -> str:
    """
    Read one section of a page of ÆHub's documentation, by its heading.
    """
    return await asyncio.to_thread(_read, page, heading)


TOOLS: List[Callable[..., Any]] = [search_docs, read_docs]


class ManualSkill(BuiltinSkill):
    _definition = SkillMetadata(
        name="manual",
        description="ÆHub's own documentation: the HTTP API reference and the guides, searched and read by section.",
        version="1.0.0",
    )

    @property
    def tools(self) -> List[Callable[..., Any]]:
        return TOOLS

    def get_tool_metadata(self) -> Dict[str, ToolMetadata]:
        meta = ToolFactory(EXAMPLES, permission="tool:execute:safe", max_runtime=10, max_output=7000)
        return tool_map(
            meta(
                "search_docs",
                "Search ÆHub's own documentation: its HTTP API endpoints (api_only: true) and its user and developer "
                "guides. Answers the page, heading and a passage of each section found.",
                RiskLevel.LOW,
                {"query": {"type": "string", "minLength": 2, "maxLength": 200}, "api_only": {"type": "boolean"}},
                ["query"],
                idempotent=True,
            ),
            meta(
                "read_docs",
                'Read one section of a page of ÆHub\'s documentation (e.g. page "developers/api.md", heading '
                '"GET /api/runs"), as search_docs named it. Without a heading, the start of the page.',
                RiskLevel.LOW,
                {
                    "page": {"type": "string", "minLength": 1, "maxLength": 300},
                    "heading": {"type": "string", "maxLength": 300},
                },
                ["page"],
                idempotent=True,
            ),
        )


def get_skill() -> BaseSkill:
    return ManualSkill()


__all__ = ["ManualSkill", "get_skill", "read_docs", "search_docs"]
