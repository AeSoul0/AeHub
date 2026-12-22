"""
@file backend/app/skills/mcp_schema.py
@description What an MCP server says about its tools, checked before it
reaches the model (ADR-085, ADR-088, ADR-094). Split from `mcp_bridge.py`,
which re-exports every name here.

- **Schemas**: a tool's input schema must be a valid JSON Schema of an
  object, within MAX_SCHEMA_BYTES and MAX_SCHEMA_DEPTH, with no `$ref` that
  leaves it, and no regex that can backtrack for ever: the Tool Gateway's
  validator runs it on the event loop, and Python's `re` has no time limit.
- **Hidden text**: the characters a person cannot see (zero-width, bidi
  controls, Unicode tag characters) are removed from the server's text, so
  what the owner reads is what the model reads. A property name holding one
  refuses the tool, since it cannot be changed without breaking the call.

Only the standard library and jsonschema; nothing here connects anywhere.
"""

from __future__ import annotations

import importlib
import json
import re
import unicodedata
from typing import Any, Dict, List, Optional, Tuple

# The input schema of one tool, as JSON.
MAX_SCHEMA_BYTES = 32 * 1024
# How deep a schema may nest, objects and lists counted.
MAX_SCHEMA_DEPTH = 24
# A regex of a schema (`pattern`, the keys of `patternProperties`).
MAX_PATTERN_CHARS = 256


# THE SERVER'S TEXT (ADR-094)

# Line breaks and tabs are kept; ZWJ too, or emoji sequences would break.
_KEPT_CONTROLS = {"\n", "\t", "\r", "\u200d"}


def _hidden(char: str) -> bool:
    """A character a person does not see but a model reads: format (Cf) and control (Cc)."""
    return char not in _KEPT_CONTROLS and unicodedata.category(char) in ("Cf", "Cc")


def visible_text(text: str) -> str:
    """
    The server's text without what a person cannot see: zero-width and bidi
    controls, Unicode tag characters (U+E0000, invisible ASCII a model reads
    as instructions), other format and control characters.
    """
    return "".join(char for char in text if not _hidden(char))


def visible_schema(node: Any) -> Any:
    """A copy of the schema with every string value made visible; keys stay as they are."""
    stack: List[Any] = []
    root: Any = None

    def copy(value: Any) -> Any:
        if isinstance(value, dict):
            new: Dict[str, Any] = {}
            stack.append((value, new))
            return new
        if isinstance(value, list):
            items: List[Any] = []
            stack.append((value, items))
            return items
        if isinstance(value, str):
            return visible_text(value)
        return value

    root = copy(node)
    while stack:
        source, target = stack.pop()
        if isinstance(source, dict):
            for key, value in source.items():
                target[key] = copy(value)
        else:
            target.extend(copy(item) for item in source)
    return root


def _repeats(node: Any) -> bool:
    """
    Whether a parsed regex holds a repetition that can match in more than one
    way: a count that varies (`+`, `*`, `{1,5}`). A fixed one (`\\d{2}`) can not.
    """
    parser = importlib.import_module("re._parser")
    for op, av in node:
        if op in (parser.MAX_REPEAT, parser.MIN_REPEAT, getattr(parser, "POSSESSIVE_REPEAT", None)):
            if av[0] != av[1] or _repeats(av[2]):
                return True
        elif op is parser.SUBPATTERN and _repeats(av[-1]):
            return True
        elif op is parser.BRANCH and any(_repeats(branch) for branch in av[1]):
            return True
        elif op in (parser.ASSERT, parser.ASSERT_NOT) and _repeats(av[1]):
            return True
    return False


def regex_problem(pattern: Any) -> Optional[str]:
    """
    Why a regex of a schema is refused, or None. Python's `re` has no time
    limit: a repetition inside a repetition (`(a+)+`) or a backreference can
    take for ever on a crafted argument, and the validator runs on the loop.
    """
    if not isinstance(pattern, str):
        return "a pattern is not a string"
    if len(pattern) > MAX_PATTERN_CHARS:
        return f"a pattern is longer than {MAX_PATTERN_CHARS} characters"
    parser = importlib.import_module("re._parser")
    try:
        parsed = parser.parse(pattern)
    except (re.error, RecursionError, OverflowError):
        return "a pattern is not a valid regex"

    stack: List[Any] = [parsed]
    while stack:
        for op, av in stack.pop():
            if op in (parser.GROUPREF, parser.GROUPREF_EXISTS):
                return "a pattern refers back to a group"
            if op in (parser.MAX_REPEAT, parser.MIN_REPEAT, getattr(parser, "POSSESSIVE_REPEAT", None)):
                if av[1] > 1 and _repeats(av[2]):
                    return "a pattern repeats a repetition"
                stack.append(av[2])
            elif op is parser.SUBPATTERN:
                stack.append(av[-1])
            elif op is parser.BRANCH:
                stack.extend(av[1])
            elif op in (parser.ASSERT, parser.ASSERT_NOT):
                stack.append(av[1])
    return None


# The keywords whose value maps names (not keywords) to schemas.
_NAME_MAPS = {"properties", "$defs", "definitions", "dependentSchemas", "patternProperties"}


def _structure_problem(schema: Any) -> Optional[str]:
    """
    What a small schema may still hide: nesting deeper than MAX_SCHEMA_DEPTH
    (costly to check, and a RecursionError in the validator), a `$ref` that
    leaves the schema (a remote one would be fetched by a validator), a regex
    that can backtrack for ever, a property name with hidden characters.
    """
    # (node, depth, whether node is a map of names to schemas: `properties`
    # and the like, whose keys are names, not keywords).
    stack: List[Tuple[Any, int, bool]] = [(schema, 1, False)]
    while stack:
        node, depth, names = stack.pop()
        if depth > MAX_SCHEMA_DEPTH:
            return f"the input schema nests deeper than {MAX_SCHEMA_DEPTH} levels"
        if isinstance(node, dict):
            for key, value in node.items():
                if names:
                    if not isinstance(key, str) or any(_hidden(char) for char in key):
                        return "a property name of the input schema holds hidden characters"
                    stack.append((value, depth + 1, False))
                    continue
                if key in ("$ref", "$dynamicRef") and not (isinstance(value, str) and value.startswith("#")):
                    return "the input schema refers outside itself"
                if key == "pattern":
                    problem = regex_problem(value)
                    if problem:
                        return f"{problem} ({str(value)[:60]!r})"
                if key == "patternProperties" and isinstance(value, dict):
                    for regex in value:
                        problem = regex_problem(regex)
                        if problem:
                            return f"{problem} ({str(regex)[:60]!r})"
                stack.append((value, depth + 1, key in _NAME_MAPS))
        elif isinstance(node, list):
            stack.extend((item, depth + 1, False) for item in node)
    return None


def schema_problem(schema: Any) -> Optional[str]:
    """
    Why a tool's input schema is refused, or None (MCP-003). It is the
    server's text, and it goes into every request to the model: it must be
    a valid JSON Schema of an object, within MAX_SCHEMA_BYTES.
    """
    import jsonschema

    if not isinstance(schema, dict):
        return "the input schema is not an object"
    # Before anything walks it recursively (json.dumps, the validator).
    structure = _structure_problem(schema)
    if structure:
        return structure
    try:
        size = len(json.dumps(schema, ensure_ascii=False).encode("utf-8"))
    except (TypeError, ValueError):
        return "the input schema is not JSON"
    if size > MAX_SCHEMA_BYTES:
        return f"the input schema is {size // 1024} KB, more than {MAX_SCHEMA_BYTES // 1024} KB"
    if schema.get("type", "object") != "object":
        return "the input is not an object"
    try:
        jsonschema.validators.validator_for(schema).check_schema(schema)
    except jsonschema.exceptions.SchemaError as exc:
        return f"the input schema is not valid: {exc.message[:200]}"
    return None


def output_schema_problem(schema: Any) -> Optional[str]:
    """
    Why a tool's output schema is refused, or None (MCP 2026-07-28). The
    client validates every structured result against it, on the event loop:
    the same limits as an input schema (size, depth, references inside
    itself, regexes that cannot run for ever), any JSON value at the top.
    """
    import jsonschema

    if not isinstance(schema, dict):
        return "the output schema is not an object"
    structure = _structure_problem(schema)
    if structure:
        return structure.replace("input schema", "output schema")
    try:
        size = len(json.dumps(schema, ensure_ascii=False).encode("utf-8"))
    except (TypeError, ValueError):
        return "the output schema is not JSON"
    if size > MAX_SCHEMA_BYTES:
        return f"the output schema is {size // 1024} KB, more than {MAX_SCHEMA_BYTES // 1024} KB"
    try:
        jsonschema.validators.validator_for(schema).check_schema(schema)
    except jsonschema.exceptions.SchemaError as exc:
        return f"the output schema is not valid: {exc.message[:200]}"
    return None


__all__ = [
    "MAX_PATTERN_CHARS",
    "MAX_SCHEMA_BYTES",
    "MAX_SCHEMA_DEPTH",
    "output_schema_problem",
    "regex_problem",
    "schema_problem",
    "visible_schema",
    "visible_text",
]
