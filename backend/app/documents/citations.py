"""
@file backend/app/documents/citations.py
@description Document source identifiers and citation syntax.
"""

from __future__ import annotations

import re
from typing import List, Optional, Tuple

SOURCE_PREFIX = "document:"

# Strict form of a citation, and a loose one that also catches malformed
# citations (a missing or invalid location) so they count as wrong.
_CITATION = re.compile(r"\[doc:\s*(?P<path>[^\]#\n]+?)\s*#\s*(?P<locator>L\d+-\d+|p\d+)\s*\]")
_ANY_CITATION = re.compile(r"\[doc:[^\]\n]*\]")


def citation(path: str, locator: str) -> str:
    return f"[doc: {path}#{locator}]"


def source(path: str, locator: str) -> str:
    return f"{SOURCE_PREFIX}{path}#{locator}"


def parse_source(source: Optional[str]) -> Tuple[Optional[str], Optional[str]]:
    """
    (path, locator) of a document chunk source, (None, None) for anything else.
    """
    if not source or not source.startswith(SOURCE_PREFIX):
        return None, None

    path, separator, locator = source[len(SOURCE_PREFIX) :].rpartition("#")

    if not separator:
        return None, None

    return path, locator


def find_citations(text: str) -> List[Tuple[str, Optional[str], Optional[str]]]:
    """
    Every [doc: ...] tag of a text as (tag, path, locator); path and locator
    are None when the tag is malformed.
    """
    found: List[Tuple[str, Optional[str], Optional[str]]] = []

    for match in _ANY_CITATION.finditer(text or ""):
        strict = _CITATION.fullmatch(match.group(0))

        if strict is None:
            found.append((match.group(0), None, None))
        else:
            found.append((match.group(0), strict.group("path").strip(), strict.group("locator")))

    return found
