"""
@file backend/app/api/realtime.py
@description Realtime transport boundary: Server-Sent Events.

Commands, written or spoken, enter through /api/orchestrator/ask and
/listen; their progress and answers reach the pages here, as events. The
WebSocket /ws/orchestrator, which no client used, was removed (Z3, ADR-050):
one way in for commands, one surface to defend.

Architectural boundary:
- HTTP/SSE transport is handled here.
- Authentication context is resolved here for transport-specific channels.
- Agent execution remains delegated to app.agents.orchestrator.
- No orchestration state or business policy is owned by this module.
"""

from __future__ import annotations

import asyncio
import json
import logging
import uuid
from collections.abc import AsyncIterator, Callable
from typing import Literal

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, StreamingResponse

from app.core.event_bus import event_bus
from app.core.messages import translate

router = APIRouter(tags=["realtime"])


logger = logging.getLogger(__name__)


# SERVER-SENT EVENTS


# A comment line every so often keeps proxies from closing an idle stream and
# lets the server notice a closed tab without waiting for the next event.
SSE_KEEPALIVE_SECONDS = 15.0

# The first event of every stream, with the id of this start of the backend
# (Z4, ADR-053). A page that sees it change knows ÆHub restarted, and that the
# commands it was waiting for stopped with the previous process.
STREAM_OPEN_EVENT_TYPE = "stream.open"
BOOT_ID = uuid.uuid4().hex


def stream_open() -> str:
    return json.dumps({"type": STREAM_OPEN_EVENT_TYPE, "data": {"boot": BOOT_ID}})


async def sse_event_generator(
    queue: asyncio.Queue[str], request: Request, release: Callable[[], None], valid: Callable[[], bool] | None = None
) -> AsyncIterator[str]:
    """
    Yield EventBus messages from a subscribed queue until the client leaves.

    The EventBus is used only for transient event delivery. Durable execution
    state remains owned by the Agent Engine persistence layer.
    """
    try:
        yield f"data: {stream_open()}\n\n"

        while True:
            if await request.is_disconnected():
                break

            if valid is not None and not await asyncio.to_thread(valid):
                break

            try:
                message = await asyncio.wait_for(queue.get(), timeout=SSE_KEEPALIVE_SECONDS)
            except asyncio.TimeoutError:
                yield ": keepalive\n\n"
                continue

            yield f"data: {message}\n\n"

    finally:
        release()


@router.get("/api/events", response_model=None)
async def get_events_stream(
    request: Request, scope: Literal["session", "workspace"] = "session"
) -> StreamingResponse | JSONResponse:
    """
    Open an authenticated SSE stream for realtime application events.

    - scope=session (default): the login session, the same id the commands
      of this login use for their runs;
    - scope=workspace: run states and approvals of every session of the
      caller's workspace, for the Control Plane.
    """
    from app.core.db import SessionLocal
    from app.core.security import SESSION_COOKIE, IdentityService, resolve_session

    try:
        with SessionLocal() as db:
            session = resolve_session(request, db)
            session_id = session.id
            workspace_id = session.workspace_id
            device_session = session.device_id is not None
    except Exception:  # noqa: BLE001 - any token failure is a 401
        return JSONResponse(status_code=401, content={"detail": translate("Unauthorized")})

    if scope == "workspace":
        if not workspace_id:
            return JSONResponse(status_code=403, content={"detail": translate("The session has no workspace.")})

        queue = event_bus.subscribe_workspace(workspace_id)

        def release() -> None:
            event_bus.unsubscribe_workspace(workspace_id, queue)
    else:
        queue = event_bus.subscribe(session_id)

        def release() -> None:
            event_bus.unsubscribe(session_id, queue)

    def valid() -> bool:
        with SessionLocal() as db:
            return IdentityService.validate_session(db, request.cookies.get(SESSION_COOKIE, "")) is not None

    return StreamingResponse(
        sse_event_generator(queue, request, release, valid if device_session else None),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


__all__ = ["get_events_stream", "router", "sse_event_generator"]
