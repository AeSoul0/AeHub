"""
@file tests/unit/test_docs.py
@description Z11 (ADR-083): the documentation that is generated stays true.

- docs/developers/api.md is what scripts/api_docs.py writes from the OpenAPI schema;
- every picture the guide shows exists, and every page the screenshot script
  takes is in the guide (no picture lost, none left unused);
- a schema change shows up in the reference: a route and a shape appear in it.
"""

from __future__ import annotations

import json
import re

from script_loader import ROOT, load_script

api_docs = load_script(ROOT / "scripts" / "api_docs.py")
screenshots = load_script(ROOT / "scripts" / "screenshots.py")


def test_the_api_reference_matches_the_schema():
    schema = json.loads((ROOT / "frontend" / "openapi.json").read_text(encoding="utf-8"))
    expected = api_docs.render(schema)
    assert (ROOT / "docs" / "developers" / "api.md").read_text(encoding="utf-8") == expected, (
        "docs/developers/api.md is out of date: python scripts/api_docs.py"
    )
    # Every route of the schema has its entry.
    for path, operations in schema["paths"].items():
        for method in operations:
            if method in api_docs.METHODS:
                assert f"### `{method.upper()} {path}`" in expected


def test_the_reference_links_the_shapes():
    schema = {
        "paths": {
            "/api/things/{id}": {
                "get": {
                    "tags": ["things"],
                    "description": "One thing.",
                    "parameters": [{"name": "id", "in": "path", "required": True, "schema": {"type": "string"}}],
                    "responses": {
                        "200": {"content": {"application/json": {"schema": {"$ref": "#/components/schemas/Thing"}}}}
                    },
                }
            }
        },
        "components": {"schemas": {"Thing": {"properties": {"name": {"type": "string"}}, "required": ["name"]}}},
    }
    text = api_docs.render(schema)
    assert "### `GET /api/things/{id}`" in text
    assert "**Answers** 200: [Thing](#thing)" in text
    assert "| `name` | `string` | yes |" in text


def test_local_links_in_the_manual_point_to_existing_headings():
    from app.manual.library import headings_of

    for page in (ROOT / "docs").rglob("*.md"):
        text = page.read_text(encoding="utf-8")
        anchors = {heading.slug for heading in headings_of(text)}
        for target in re.findall(r"\]\(#([^)]+)\)", text):
            assert target in anchors, f"{page.name} has no heading for #{target}"


def test_the_guide_shows_every_screenshot_and_nothing_missing():
    guide = (ROOT / "docs" / "user" / "guide.md").read_text(encoding="utf-8")
    shown = set(re.findall(r"\]\(\.\./images/([^)]+)\)", guide))
    taken = {name for _, name in screenshots.PAGES}
    assert shown == taken
    for name in taken:
        picture = ROOT / "docs" / "images" / name
        assert picture.exists(), f"docs/images/{name}: python scripts/screenshots.py"
        # Pictures stay light: JPEG, well under half a megabyte each.
        assert picture.stat().st_size < 400_000


def test_every_picture_in_the_docs_is_a_screenshot_the_script_takes():
    """README and the other docs show only pictures the script retakes, so none goes stale or missing."""
    taken = {name for _, name in screenshots.PAGES}
    documents = [ROOT / "README.md", *(ROOT / "docs").rglob("*.md")]
    for document in documents:
        text = document.read_text(encoding="utf-8")
        for target in re.findall(r"!\[[^\]]*\]\(([^)\s]+\.(?:jpg|png))\)", text):
            picture = (document.parent / target).resolve()
            assert picture.exists(), f"{document.relative_to(ROOT)}: {target} does not exist"
            assert picture.parent == ROOT / "docs" / "images", (
                f"{document.relative_to(ROOT)}: {target} is outside docs/images"
            )
            assert picture.name in taken, (
                f"{document.relative_to(ROOT)}: {target} is not taken by scripts/screenshots.py"
            )
