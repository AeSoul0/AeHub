"""
@file scripts/check_client_contract.py
@description Check the published v1 contract for external ÆHub clients.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
SCHEMA = ROOT / "frontend" / "openapi.json"
BASELINE = ROOT / "docs" / "developers" / "client-api-v1.json"

# Descriptions and generated IDs are documentation, not HTTP behavior.
DOC_FIELDS = {"description", "summary", "operationId", "title", "tags", "examples"}


def _wire(node: Any) -> Any:
    if isinstance(node, dict):
        return {
            key: _wire(value) if key != "properties" else {name: _wire(field) for name, field in value.items()}
            for key, value in node.items()
            if key not in DOC_FIELDS
        }
    if isinstance(node, list):
        return [_wire(value) for value in node]
    return node


def _references(node: Any) -> set[str]:
    if isinstance(node, dict):
        return ({node["$ref"]} if "$ref" in node else set()).union(*(_references(value) for value in node.values()))
    if isinstance(node, list):
        return set().union(*(_references(value) for value in node))
    return set()


def contract(schema: dict[str, Any]) -> dict[str, Any]:
    paths = _wire({path: operations for path, operations in schema["paths"].items() if path.startswith("/api/v1/")})
    pending = _references(paths)
    definitions = {}
    while pending:
        ref = pending.pop()
        if ref in definitions:
            continue
        target = schema
        for key in ref.removeprefix("#/").split("/"):
            target = target[key]
        definitions[ref] = _wire(target)
        pending.update(_references(definitions[ref]))
    return {"paths": paths, "definitions": definitions}


def removed_or_changed(expected: dict[str, Any], current: dict[str, Any]) -> list[str]:
    changed = [
        f"{method.upper()} {path}"
        for path, operations in expected["paths"].items()
        for method, operation in operations.items()
        if current["paths"].get(path, {}).get(method) != operation
    ]
    changed.extend(
        name for name, schema in expected["definitions"].items() if current["definitions"].get(name) != schema
    )
    return changed


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--record", action="store_true", help="Record the initial v1 contract.")
    args = parser.parse_args()
    current = contract(json.loads(SCHEMA.read_text(encoding="utf-8")))
    if args.record:
        if BASELINE.exists():
            parser.error("The v1 baseline already exists.")
        BASELINE.write_text(json.dumps(current, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        return 0
    changed = removed_or_changed(json.loads(BASELINE.read_text(encoding="utf-8")), current)
    for item in changed:
        print(f"Published v1 contract changed: {item}")
    return int(bool(changed))


if __name__ == "__main__":
    raise SystemExit(main())
