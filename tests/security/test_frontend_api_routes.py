"""
@file tests/security/test_frontend_api_routes.py
@description R1 and Z3: the frontend and the backend agree on their routes,
both ways.

- every address the frontend calls is a real route (R1);
- every route, with each of its methods, has a caller in the frontend, or a
  written reason not to: it is internal, or used only by the launcher, the
  desktop app, Google or a developer (Z3, ADR-050).

The test reads the frontend sources and collects each `/api/...` address
written in them (string or template literal). An interpolated path segment,
such as `${encodeURIComponent(runId)}`, matches any route parameter; an
interpolation glued to the end, such as a query string, is dropped. The
address must match a route of the backend, and when the call is a direct
`useJsonView`, `getJson`, `postJson`, `postForm`, `putJson`, `deleteJson` or `fetchApi`
with the address written inline, the method must match too.

So a route renamed or removed on one side fails here, not in the browser,
and a route the interface cannot reach does not stay unnoticed.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Dict, Iterator, List, Optional, Set, Tuple

from starlette.routing import Mount, WebSocketRoute

import main

REPO = Path(__file__).resolve().parents[2]
SOURCES = REPO / "frontend" / "src"

# Routes the frontend does not call, and why. Anything else must have a caller.
NOT_FROM_THE_FRONTEND = {
    "/api/v1/session": "Versioned sign-in for external clients. The browser uses its existing sign-in route.",
    "/api/v1/planner/sync": "The ÆPlan app sends and gets the expenses (ADR-122).",
    "/api/google/callback": "Google sends the browser here at the end of the sign-in (OAuth redirect).",
    "/api/tools/mcp/oauth/callback": "An MCP server's sign-in page sends the browser here (OAuth redirect, ADR-086).",
    "/auth/callback": "OpenAI sends the browser here at the end of Continue with ChatGPT (OAuth redirect on 127.0.0.1, ADR-092).",
    "/desktop/launch/{token}": "The desktop app opens it once, to set the session cookie (suspended).",
    "/api/documents/sync": "Re-indexing from a script, waiting for the end (docs/developers/usage.md); the page indexes in the background (ADR-069).",
    "/health": "The launcher, Docker and the CI wait on it before the app is used.",
    "/docs": "FastAPI's API reference, for a developer.",
    "/docs/oauth2-redirect": "Part of FastAPI's API reference.",
    "/openapi.json": "The API schema, read by the API reference and by the type check of the frontend.",
    "/redoc": "FastAPI's API reference, for a developer.",
}

HELPER_METHODS = {
    "useJsonView": "GET",
    "getJson": "GET",
    "postJson": "POST",
    "postForm": "POST",
    "putJson": "PUT",
    "deleteJson": "DELETE",
}

# An address starts with /api/, or with a constant of the file (`${path}/events`).
_START = r"(?:/api/|\$\{\w+\}/)"
# A string ends at its quote; a template at its backtick, so a quote inside
# one of its ${...} ("_") does not end it.
_TEXT = r"""(?:"(?P<string>""" + _START + r"""[^"]*)"|`(?P<template>""" + _START + r"""[^`]*)`)"""
_LITERAL = re.compile(_TEXT)
_CALL = re.compile(r"\b(?P<helper>" + "|".join([*HELPER_METHODS, "fetchApi"]) + r")\s*(?:<[^()]*?>)?\(\s*" + _TEXT)
_METHOD_OPTION = re.compile(r"""method:\s*["']([A-Z]+)["']""")
_CONSTANT = re.compile(r"""\bconst\s+(\w+)\s*=\s*(["`])(/api/[^"`]*)\2""")
_INTERPOLATION = re.compile(r"\$\{([^{}]*(?:\{[^{}]*\}[^{}]*)*)\}")
_BLOCK_COMMENT = re.compile(r"/\*.*?\*/", re.DOTALL)
_LINE_COMMENT = re.compile(r"^\s*//.*$", re.MULTILINE)


def _sources() -> Iterator[Tuple[Path, str]]:
    for path in sorted(SOURCES.rglob("*")):
        # The types generated from the OpenAPI schema name every route: they call none.
        if path.suffix in (".ts", ".tsx") and "gen" not in path.relative_to(SOURCES).parts:
            text = path.read_text(encoding="utf-8")
            yield path, _LINE_COMMENT.sub("", _BLOCK_COMMENT.sub("", text))


def _routes() -> Dict[str, Set[str]]:
    """Route path -> methods, with included routers flattened."""
    routes: Dict[str, Set[str]] = {}

    def walk(items, prefix: str = "") -> None:
        for route in items:
            included = getattr(route, "original_router", None)

            if included is not None:
                context = getattr(route, "include_context", None)
                walk(included.routes, prefix + getattr(context, "prefix", ""))
            elif isinstance(route, Mount):
                continue
            elif isinstance(route, WebSocketRoute):
                routes.setdefault(prefix + route.path, set()).add("WS")
            else:
                routes.setdefault(prefix + route.path, set()).update(route.methods - {"HEAD"})

    walk(main.app.routes)
    return routes


def _normalize(address: str, constants: Dict[str, str]) -> str:
    """
    The address as a path pattern: `{}` for an interpolated segment, no
    query string, no interpolation glued to the end.
    """

    def substitute(match: re.Match) -> str:
        name = match.group(1).strip()
        return constants.get(name, "${" + name + "}")

    # A constant of the same file (`${path}/events`) is replaced by its value.
    address = _INTERPOLATION.sub(substitute, address)
    address = address.split("?", 1)[0]
    segments: List[str] = []

    for segment in address.split("/"):
        if _INTERPOLATION.fullmatch(segment):
            segments.append("{}")
        else:
            segments.append(_INTERPOLATION.sub("", segment))

    return "/".join(segments).rstrip("/") or "/"


def _pattern(route: str) -> re.Pattern:
    parts = ["[^/]+" if part.startswith("{") and part.endswith("}") else re.escape(part) for part in route.split("/")]
    return re.compile("^" + "/".join(parts) + "$")


def _matching(address: str, routes: Dict[str, Set[str]]) -> Optional[Set[str]]:
    probe = address.replace("{}", "x")
    methods: Set[str] = set()
    found = False

    for route, route_methods in routes.items():
        if _pattern(route).match(probe):
            found = True
            methods |= route_methods

    return methods if found else None


def _address(match: re.Match) -> str:
    """The group that holds the address: a string or a template."""
    return "string" if match.group("string") is not None else "template"


def _addresses() -> List[Tuple[str, str, Optional[str]]]:
    """(file, normalized address, method or None) for each address written."""
    found: List[Tuple[str, str, Optional[str]]] = []

    for path, text in _sources():
        name = str(path.relative_to(REPO))
        constants = {match.group(1): match.group(3) for match in _CONSTANT.finditer(text)}
        inline: Set[int] = set()

        for match in _CALL.finditer(text):
            helper = match.group("helper")
            method = HELPER_METHODS.get(helper)

            if helper == "fetchApi":
                window = text[match.end() : match.end() + 400]
                option = _METHOD_OPTION.search(window.split(");", 1)[0])
                method = option.group(1) if option else "GET"

            address = _address(match)
            inline.add(match.start(address))
            found.append((name, _normalize(match.group(address), constants), method))

        for match in _LITERAL.finditer(text):
            address = _address(match)
            if match.start(address) not in inline:
                found.append((name, _normalize(match.group(address), constants), None))

    # A template that starts with something other than a known constant.
    found = [entry for entry in found if entry[1].startswith("/api/")]

    return found


def test_the_frontend_calls_addresses():
    # Guards the parser: if it stops finding calls, the other tests pass empty.
    addresses = _addresses()
    assert len(addresses) > 50
    assert sum(1 for _, _, method in addresses if method) > 40


def test_every_address_the_frontend_calls_is_a_route():
    routes = _routes()
    missing = sorted({f"{name}: {address}" for name, address, _ in _addresses() if _matching(address, routes) is None})
    assert not missing, f"The frontend calls addresses the backend does not serve: {missing}"


def test_every_direct_call_uses_a_method_of_its_route():
    routes = _routes()
    wrong = []

    for name, address, method in _addresses():
        methods = _matching(address, routes)

        if method and methods is not None and method not in methods:
            wrong.append(f"{name}: {method} {address} (the route takes {sorted(methods)})")

    assert not wrong, f"The frontend calls routes with a method they do not take: {sorted(set(wrong))}"


def test_the_normalization():
    assert _normalize("/api/runs/${encodeURIComponent(runId)}/cancel", {}) == "/api/runs/{}/cancel"
    assert _normalize("/api/system/events${recorderQuery(filters)}", {}) == "/api/system/events"
    assert _normalize("/api/events?scope=workspace", {}) == "/api/events"
    assert _normalize("${path}/events", {"path": "/api/runs/${id}"}) == "/api/runs/{}/events"


# THE OTHER WAY: EVERY ROUTE HAS A CALLER (Z3)


def _callers(route: str, addresses) -> List[Tuple[str, Optional[str]]]:
    pattern = _pattern(route)
    return [(address, method) for _, address, method in addresses if pattern.match(address.replace("{}", "x"))]


def test_every_route_has_a_caller_in_the_frontend_or_a_reason():
    addresses = _addresses()
    unused: List[str] = []

    for route, methods in sorted(_routes().items()):
        if route in NOT_FROM_THE_FRONTEND:
            continue
        callers = _callers(route, addresses)
        if not callers:
            unused.append(f"{sorted(methods)} {route}")
            continue
        # With one method, any address of the route calls it; with more, each
        # method needs a call that says it.
        used = {method for _, method in callers if method}
        if len(methods) > 1:
            unused += [f"{method} {route}" for method in sorted(methods - used)]

    assert not unused, (
        f"Routes the frontend never calls: give each a caller, or a reason in NOT_FROM_THE_FRONTEND: {unused}"
    )


def test_the_reasons_are_for_real_routes_the_frontend_does_not_call():
    routes = _routes()
    addresses = _addresses()
    for route in NOT_FROM_THE_FRONTEND:
        assert route in routes, f"{route} is not a route any more"
        assert not _callers(route, addresses), f"{route} has a caller now: remove its reason"
