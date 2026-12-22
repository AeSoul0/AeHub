"""
@file scripts/api_docs.py
@description Z11 (ADR-083): the API reference, generated from the backend's
OpenAPI schema (frontend/openapi.json, written by scripts/export_openapi.py).

    python scripts/api_docs.py           write docs/developers/api.md
    python scripts/api_docs.py --check   exit 1 if docs/developers/api.md is out of date

One section per area (the route's tag), one entry per route: method, path,
what it does (the route's docstring), its parameters, what it takes and what
it answers, with the shapes linked to the list of schemas at the end. The CI
checks the file matches the schema, so a route that changes changes its
documentation in the same commit.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Dict, List

ROOT = Path(__file__).resolve().parents[1]
SCHEMA = ROOT / "frontend" / "openapi.json"
TARGET = ROOT / "docs" / "developers" / "api.md"
METHODS = ("get", "post", "put", "patch", "delete")


def _ref(schema: Dict[str, Any]) -> str:
    """A schema as a short type: a link to a named shape, or its JSON type."""
    if "$ref" in schema:
        name = schema["$ref"].rsplit("/", 1)[-1]
        return f"[{name}](#{name.lower()})"
    if "anyOf" in schema:
        return " or ".join(_ref(part) for part in schema["anyOf"])
    kind = schema.get("type", "any")
    if kind == "array":
        return f"list of {_ref(schema.get('items', {}))}"
    if "enum" in schema:
        return " | ".join(f"`{value}`" for value in schema["enum"])
    if kind == "object" and isinstance(schema.get("additionalProperties"), dict):
        return f"map of {_ref(schema['additionalProperties'])}"
    return f"`{kind}`"


def _one_line(text: str) -> str:
    return " ".join((text or "").split())


def _operation(method: str, path: str, operation: Dict[str, Any]) -> List[str]:
    lines = [f"### `{method.upper()} {path}`", ""]
    description = (operation.get("description") or operation.get("summary") or "").strip()
    if description:
        lines += [description, ""]
    parameters = operation.get("parameters") or []
    if parameters:
        lines += ["| Parameter | In | Type | Required |", "| --- | --- | --- | --- |"]
        for parameter in parameters:
            lines.append(
                f"| `{parameter['name']}` | {parameter['in']} | {_ref(parameter.get('schema', {}))} | "
                f"{'yes' if parameter.get('required') else 'no'} |"
            )
        lines.append("")
    body = (operation.get("requestBody") or {}).get("content") or {}
    for media, content in body.items():
        lines += [f"**Takes** ({media}): {_ref(content.get('schema', {}))}", ""]
    for status, response in sorted((operation.get("responses") or {}).items()):
        content = response.get("content") or {}
        shape = next((_ref(item.get("schema", {})) for item in content.values()), "")
        if status.startswith("2"):
            lines += [f"**Answers** {status}: {shape or _one_line(response.get('description', ''))}", ""]
    return lines


def _schemas(components: Dict[str, Any]) -> List[str]:
    lines = ["## Schemas", ""]
    for name, schema in sorted(components.items()):
        lines += [f"### {name}", ""]
        if schema.get("description"):
            lines += [_one_line(schema["description"]), ""]
        properties = schema.get("properties") or {}
        if properties:
            required = set(schema.get("required") or [])
            lines += ["| Field | Type | Required |", "| --- | --- | --- |"]
            for field, spec in properties.items():
                lines.append(f"| `{field}` | {_ref(spec)} | {'yes' if field in required else 'no'} |")
            lines.append("")
        elif "enum" in schema:
            lines += [_ref(schema), ""]
    return lines


def render(schema: Dict[str, Any]) -> str:
    by_tag: Dict[str, List[List[str]]] = {}
    for path, operations in sorted(schema["paths"].items()):
        for method in METHODS:
            if method in operations:
                operation = operations[method]
                tag = (operation.get("tags") or ["other"])[0]
                by_tag.setdefault(tag, []).append(_operation(method, path, operation))
    lines = [
        "# ÆHub API",
        "",
        "Generated from the backend's OpenAPI schema by `python scripts/api_docs.py` (ADR-083): do not edit by hand.",
        "The routes need the session cookie that `POST /api/auth/login` sets; `GET /health` is open for the container probes.",
        "",
        "## Areas",
        "",
    ]
    lines += [f"- [{tag}](#{tag.lower().replace(' ', '-')}) ({len(entries)})" for tag, entries in sorted(by_tag.items())]
    lines.append("")
    for tag, entries in sorted(by_tag.items()):
        lines += [f"## {tag}", ""]
        for entry in entries:
            lines += entry
    lines += _schemas((schema.get("components") or {}).get("schemas") or {})
    return "\n".join(lines).rstrip() + "\n"


def main(argv: List[str]) -> int:
    parser = argparse.ArgumentParser(description="The API reference from the OpenAPI schema (Z11).")
    parser.add_argument("--check", action="store_true", help="exit 1 if docs/developers/api.md is out of date")
    args = parser.parse_args(argv)
    text = render(json.loads(SCHEMA.read_text(encoding="utf-8")))
    if args.check:
        if not TARGET.exists() or TARGET.read_text(encoding="utf-8") != text:
            print(f"{TARGET.relative_to(ROOT)} is out of date: run python scripts/api_docs.py and commit it.")
            return 1
        print(f"{TARGET.relative_to(ROOT)} matches the schema.")
        return 0
    TARGET.write_text(text, encoding="utf-8")
    print(f"Wrote {TARGET.relative_to(ROOT)}.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
