"""
@file tests/security/test_api_surface.py
@description M10 exit test: the API exposes exactly the expected routes.

Every capability of the assistant runs as an agent tool through the Tool
Gateway (policy, approvals, provenance, audit). The only routes that start
work are the ones that hand a request to the agent engine; the rest manage
sessions, approvals, runs and memory. A new route that acts on its own (as
`/api/media/download` and `/api/academic/sync` did before M10) fails this test
until it is reviewed and added here on purpose.
"""

from __future__ import annotations

from starlette.routing import Mount, WebSocketRoute

import main

# Routes that hand the request to the agent engine (and so to the Gateway).
AGENT_ENTRYPOINTS = {("POST", "/api/orchestrator/ask"), ("POST", "/api/orchestrator/listen")}

# Session, control-plane and observability routes: they never run a tool.
MANAGEMENT = {
    # A note for a command already running: the run reads it as text, its
    # tool calls still go through the Gateway (roadmap point 5, ADR-103).
    ("POST", "/api/orchestrator/steer"),
    # Which role and model would answer a text, and whether it reads images
    # (roadmap point 4b): triage without a model call, nothing runs.
    ("POST", "/api/orchestrator/route"),
    ("POST", "/api/auth/login"),
    ("POST", "/api/auth/logout"),
    ("GET", "/api/auth/verify"),
    ("POST", "/api/v1/session"),
    ("GET", "/api/v1/notifications"),
    ("PUT", "/api/v1/notifications/{notice_id}/receipt"),
    # ADR-122: the ÆPlan app exchanges the owner's expenses; rows in and out,
    # no tool runs.
    ("POST", "/api/v1/planner/sync"),
    ("GET", "/api/system/access-devices"),
    ("POST", "/api/system/access-devices"),
    ("DELETE", "/api/system/access-devices/{device_id}"),
    ("GET", "/api/approvals"),
    ("POST", "/api/approvals/{approval_id}"),
    ("GET", "/api/runs/live"),
    ("GET", "/api/runs/stats"),
    ("POST", "/api/runs/resume"),
    ("POST", "/api/runs/stop-all"),
    ("POST", "/api/runs/{run_id}/cancel"),
    ("GET", "/api/runs/{run_id}"),
    # F2: run history and timeline, read only.
    ("GET", "/api/runs"),
    ("GET", "/api/runs/{run_id}/events"),
    ("GET", "/api/audit"),
    # M12: settings change routing, prices and limits, never tools or secrets.
    ("GET", "/api/settings"),
    ("PUT", "/api/settings"),
    ("POST", "/api/settings/onboarding"),
    # F4: the models a provider offers, for the role editor; read only.
    ("GET", "/api/settings/provider-models/{provider}"),
    # ADR-099: what is left of each provider in use; read only.
    ("GET", "/api/settings/provider-limits"),
    # ADR-107: the providers' prices from LiteLLM, and Update now (admin only,
    # one download of a public table; no tool runs).
    ("GET", "/api/settings/prices"),
    ("POST", "/api/settings/prices/refresh"),
    ("GET", "/api/memory"),
    ("DELETE", "/api/memory/{memory_id}"),
    # F6: the user writes, edits, vouches for and forgets memories; vectors
    # are recomputed after an embedder change. No tool runs.
    ("POST", "/api/memory"),
    ("PUT", "/api/memory/{memory_id}"),
    ("DELETE", "/api/memory"),
    ("POST", "/api/memory/reembed"),
    # M13: the document index of the working folder; the agent searches
    # through its tool.
    ("GET", "/api/documents"),
    ("POST", "/api/documents/sync"),
    # Z7 (ADR-069): indexing in the background, its progress, and a stop.
    ("GET", "/api/documents/index"),
    ("POST", "/api/documents/index"),
    ("DELETE", "/api/documents/index"),
    # F6: upload into the working folder, and search and citation passages
    # for the user's screen only (never sent to a model).
    ("POST", "/api/documents/upload"),
    ("GET", "/api/documents/search"),
    ("GET", "/api/documents/passage"),
    # The Nucleo's own file picker: names and sizes in the allowed folders,
    # with the file tools' refusals, for the user's screen only.
    ("GET", "/api/documents/browse"),
    # N6: the Nucleo's past conversations (the caller's own runs), read only.
    ("GET", "/api/conversations"),
    ("GET", "/api/conversations/{conversation_id}"),
    # Deleting the chat history: one conversation or all of the caller's own
    # (their runs, episodes and drafts). No tool runs, no model is reached.
    ("DELETE", "/api/conversations"),
    ("DELETE", "/api/conversations/{conversation_id}"),
    # N4 (ADR-046): the owner's Google account. Connecting runs no tool: the
    # agents reach Calendar and Gmail through the google skill and the Gateway.
    ("GET", "/api/google"),
    ("POST", "/api/google/connect"),
    ("GET", "/api/google/callback"),
    ("DELETE", "/api/google"),
    # ADR-086: OAuth sign-in to an allowed MCP server; tokens stay in the keyring or vault.
    ("POST", "/api/tools/mcp/oauth/connect"),
    ("GET", "/api/tools/mcp/oauth/callback"),
    ("DELETE", "/api/tools/mcp/oauth"),
    # ADR-097: connect an MCP service in one step: the allowlist (audited as a
    # setting) and the ADR-086 sign-in; no tool runs.
    ("GET", "/api/tools/mcp/services"),
    ("POST", "/api/tools/mcp/services/connect"),
    ("POST", "/api/tools/mcp/services/cancel"),
    ("DELETE", "/api/tools/mcp/services"),
    ("PUT", "/api/tools/mcp/services/google-client"),
    ("DELETE", "/api/tools/mcp/services/google-client"),
    # The ChatGPT plan as a model provider (ADR-092): OpenAI's callback is
    # fixed at /auth/callback on 127.0.0.1.
    ("GET", "/api/models/chatgpt"),
    ("POST", "/api/models/chatgpt/connect"),
    ("DELETE", "/api/models/chatgpt"),
    # The Claude plan (ADR-100): Claude Code's state; a terminal with its own sign-in.
    ("GET", "/api/models/claude-code"),
    ("POST", "/api/models/claude-code/login"),
    # Disconnect in ÆHub only (ADR-121): a mark in the settings table, audited;
    # the program keeps its sign-in and nothing runs.
    ("DELETE", "/api/models/claude-code"),
    # The Mistral plan through Vibe (ADR-101): Vibe's state; a terminal with its own sign-in.
    ("GET", "/api/models/vibe"),
    ("POST", "/api/models/vibe/login"),
    ("DELETE", "/api/models/vibe"),
    ("GET", "/api/models/gemini-plan"),
    ("POST", "/api/models/gemini-plan/login"),
    ("DELETE", "/api/models/gemini-plan"),
    ("GET", "/auth/callback"),
    # M14: the desktop app's launch token and provider keys into the keyring.
    ("GET", "/desktop/launch/{token}"),
    ("GET", "/api/desktop"),
    ("PUT", "/api/desktop/secrets"),
    # F3: voice status, the ElevenLabs voice list and speaking a reply.
    # Roadmap point 12 (ADR-112): the drafts of a conversation.
    ("GET", "/api/conversations/{conversation_id}/drafts"),
    ("GET", "/api/conversations/{conversation_id}/drafts/{name}"),
    ("POST", "/api/conversations/{conversation_id}/drafts/{name}/save"),
    ("DELETE", "/api/conversations/{conversation_id}/drafts/{name}"),
    ("GET", "/api/voice"),
    ("GET", "/api/voice/elevenlabs/voices"),
    ("POST", "/api/voice/speak"),
    # N2 (ADR-041): the wake word models, only the feature models and the
    # chosen word; files of a pinned release (SHA-256) or the user's own.
    ("GET", "/api/voice/wake/{model}"),
    # Roadmap point 11 (ADR-111): the Piper voice browser, admin only.
    ("GET", "/api/voice/piper/voices"),
    ("DELETE", "/api/voice/piper/voices/{name}"),
    ("GET", "/api/voice/piper/install"),
    ("POST", "/api/voice/piper/install"),
    ("DELETE", "/api/voice/piper/install"),
    # F5: the tool catalog (read only; switching tools is a setting) and
    # skills imported as SKILL.md text. A skill never runs from here: the
    # agent reads an enabled one through the use_skill tool, untrusted.
    ("GET", "/api/tools"),
    # ADR-034: the interface language, the voice language and the notice.
    ("GET", "/api/instant/commands"),
    ("GET", "/api/interface"),
    # ADR-115: the documentation of docs/, read only, only to this computer
    # (loopback); a picture only png/jpg/gif/webp, never svg.
    ("GET", "/api/manual"),
    ("GET", "/api/manual/page"),
    ("GET", "/api/manual/search"),
    ("GET", "/api/manual/image"),
    # ADR-033: connect again to the allowed MCP servers (owner only).
    ("POST", "/api/tools/mcp/refresh"),
    # N5: ÆHub's trash (owner only for every change).
    ("GET", "/api/tools/trash"),
    ("POST", "/api/tools/trash/{item_id}/restore"),
    ("DELETE", "/api/tools/trash/{item_id}"),
    ("DELETE", "/api/tools/trash"),
    # The apps installed on the computer, read only, for "Find my apps" (ADR-093): owner only.
    ("GET", "/api/tools/installed-apps"),
    ("GET", "/api/skills"),
    ("GET", "/api/skills/{skill_id}"),
    ("POST", "/api/skills/import"),
    ("PUT", "/api/skills/{skill_id}"),
    ("DELETE", "/api/skills/{skill_id}"),
    # Skills and plugins from GitHub marketplaces (ADR-110): admin only;
    # only SKILL.md text is imported, off, through the audited import.
    ("GET", "/api/skill-hub"),
    ("GET", "/api/skill-hub/plugin"),
    ("DELETE", "/api/skill-hub/plugin"),
    ("GET", "/api/skill-hub/install"),
    ("POST", "/api/skill-hub/install"),
    ("DELETE", "/api/skill-hub/install"),
    ("GET", "/api/home"),
    ("PUT", "/api/home/devices"),
    ("POST", "/api/home/devices/{device_id}/command"),
    ("POST", "/api/home/devices/{device_id}/state"),
    ("POST", "/api/home/broker/check"),
    # F9: the SISTEMA page. The evals run offline in a child process with
    # their own tools and database; nothing here runs a tool of the server.
    ("GET", "/api/system"),
    ("POST", "/api/system/updates/check"),
    ("GET", "/api/system/events"),
    ("GET", "/api/system/events/export"),
    ("GET", "/api/system/evals"),
    ("POST", "/api/system/evals"),
    ("POST", "/api/system/access-key/rotate"),
    # Z5 (ADR-060): the encrypted backup of the database and its restore.
    ("POST", "/api/system/backup"),
    ("POST", "/api/system/backup/restore"),
    ("GET", "/api/system/logs"),
    ("GET", "/api/system/timings"),
    # Z6: the Nucleo's measure of a spoken command, a number kept in memory.
    ("POST", "/api/system/timings/voice"),
    ("GET", "/api/events"),
    ("GET", "/health"),
    ("MOUNT", "/metrics"),
}

# FastAPI's generated documentation.
DOCS = {("GET", "/docs"), ("GET", "/docs/oauth2-redirect"), ("GET", "/openapi.json"), ("GET", "/redoc")}


def _walk(routes, prefix: str = ""):
    for route in routes:
        # Newer FastAPI keeps each included router as one branch instead of
        # copying its routes into the app; descend into it.
        included = getattr(route, "original_router", None)

        if included is not None:
            context = getattr(route, "include_context", None)
            yield from _walk(included.routes, prefix + getattr(context, "prefix", ""))
        elif isinstance(route, Mount):
            yield ("MOUNT", prefix + route.path)
        elif isinstance(route, WebSocketRoute):
            yield ("WS", prefix + route.path)
        else:
            for method in route.methods - {"HEAD"}:
                yield (method, prefix + route.path)


def _surface():
    return set(_walk(main.app.routes))


def test_api_surface_is_exactly_the_reviewed_one():
    surface = _surface()

    assert surface - (AGENT_ENTRYPOINTS | MANAGEMENT | DOCS) == set(), (
        "Unreviewed route: does it reach a capability without the Tool Gateway?"
    )
    assert (AGENT_ENTRYPOINTS | MANAGEMENT | DOCS) - surface == set()


def test_removed_capabilities_stay_removed():
    paths = {path for _, path in _surface()}

    # ADR-019 removed the second audio input /api/voice/stream: speech comes
    # in only through /api/orchestrator/listen. The F3 /api/voice routes take
    # no audio and start no run (ADR-024). Z3 removed the WebSocket
    # /ws/orchestrator, which no client used (ADR-050).
    for prefix in ("/api/media", "/api/academic", "/api/voice/stream", "/ws/"):
        assert not any(path.startswith(prefix) for path in paths), prefix
