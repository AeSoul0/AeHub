"""
@file tests/security/test_api_types.py
@description Z3: the frontend and the backend agree on fields and types, not
only on routes (ADR-050).

- every route that answers JSON declares its body: a Shape (app/api/shapes.py)
  in the OpenAPI schema, with no undeclared fields (`additionalProperties:
  false`), or a list of them;
- the routes that answer something else (a stream, a file, a page) are in
  NOT_JSON, each with what it answers;
- frontend/openapi.json is the schema of this backend, and the frontend's
  types (frontend/src/lib/api/gen/schema.ts) are generated from it; CI
  regenerates them and fails when they differ (scripts/export_openapi.py);
- the frontend names a body Schemas["..."]: no API call typed inline, no
  hand-written type with the name of a body.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Dict, Optional

import main

REPO = Path(__file__).resolve().parents[2]

# Routes in the schema that do not answer JSON, and what they answer instead.
# (The desktop launch and FastAPI's own pages are not in the schema.)
NOT_JSON = {
    "GET /api/events": "a stream of server-sent events",
    "GET /api/voice/wake/{model}": "a wake word model file",
    "GET /api/system/events/export": "a JSON Lines file to download",
    "GET /api/google/callback": "a page that closes the Google sign-in",
    "GET /api/tools/mcp/oauth/callback": "a page that closes the sign-in to an MCP server",
    "POST /api/system/backup": "the encrypted backup file to download (ADR-060)",
    "GET /api/conversations/{conversation_id}/drafts/{name}": ("a draft file, for the preview or a download (ADR-112)"),
    "GET /api/manual/image": "a picture of the documentation, png, jpg, gif or webp (ADR-115)",
}


def _schema() -> dict:
    return main.app.openapi()


def _body(operation: dict) -> Optional[dict]:
    """The JSON schema of the successful answer, if the operation declares one."""
    for status, response in operation.get("responses", {}).items():
        if status.startswith("2"):
            return response.get("content", {}).get("application/json", {}).get("schema")
    return None


def _declared(body: Optional[dict], components: Dict[str, dict]) -> bool:
    """A Shape, or a list of Shapes: named fields and nothing else."""
    if not body:
        return False
    if body.get("type") == "array":
        return _declared(body.get("items"), components)
    reference = body.get("$ref", "")
    if not reference:
        return False
    component = components[reference.rsplit("/", 1)[-1]]
    return component.get("additionalProperties") is False and bool(component.get("properties"))


def _operations():
    schema = _schema()
    for path, item in schema["paths"].items():
        for method, operation in item.items():
            yield f"{method.upper()} {path}", operation, schema.get("components", {}).get("schemas", {})


def test_every_json_route_declares_its_body():
    undeclared = sorted(
        name
        for name, operation, components in _operations()
        if name not in NOT_JSON and not _declared(_body(operation), components)
    )
    assert not undeclared, (
        "Routes that answer JSON without declaring it: give each a response_model "
        f"made of Shapes (app/api/shapes.py): {undeclared}"
    )


def test_the_routes_that_are_not_json_exist():
    operations = {name for name, _operation, _components in _operations()}
    for name in NOT_JSON:
        assert name in operations, f"{name} is not a route any more: remove it from NOT_JSON"


def test_the_frontend_has_the_schema_of_this_backend():
    committed = json.loads((REPO / "frontend" / "openapi.json").read_text(encoding="utf-8"))
    assert committed == json.loads(json.dumps(_schema())), (
        "frontend/openapi.json differs from the backend: run python scripts/export_openapi.py, "
        "then npm run api:types in frontend/, and update the frontend to the new types"
    )


FRONTEND = REPO / "frontend" / "src"
# getJson<{ ... }>, postForm<{ ... }>: a body typed by hand, not from the schema.
INLINE_BODY = re.compile(r"\b(?:get|post|put|delete)Json<\s*\{|\bpostForm<\s*\{")
HAND_TYPE = re.compile(r"^export (?:interface|type) (\w+)\b(.*)$", re.MULTILINE)


def _frontend_sources():
    for path in sorted(FRONTEND.rglob("*.ts*")):
        if "gen" not in path.relative_to(FRONTEND).parts:
            yield path, path.read_text(encoding="utf-8")


def test_the_frontend_names_its_bodies_from_the_schema():
    inline = [
        f"{path.relative_to(REPO)}:{text.count(chr(10), 0, match.start()) + 1}"
        for path, text in _frontend_sources()
        for match in INLINE_BODY.finditer(text)
    ]
    assert not inline, f'Name the body Schemas["..."] (lib/api/types.ts), not by hand: {inline}'


def test_no_hand_written_type_takes_the_name_of_a_body():
    names = set(_schema()["components"]["schemas"])
    clashes = [
        f"{path.relative_to(REPO)}: {name}"
        for path, text in _frontend_sources()
        for name, rest in HAND_TYPE.findall(text)
        if name in names and "Schemas[" not in rest
    ]
    assert not clashes, f'A type with the name of a body must be that body, Schemas["..."]: {clashes}'
