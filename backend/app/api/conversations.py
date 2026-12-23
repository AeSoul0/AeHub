"""
@file backend/app/api/conversations.py
@description The Nucleo's past conversations (N6): list, search, resume.

GET /api/conversations          the caller's conversations, newest first,
                                with their first command as title; ?q=
                                searches the commands and the answers
GET /api/conversations/{id}     the turns of one conversation, oldest first
                                (/_ for the principal's own session)
DELETE /api/conversations/{id}  delete one conversation: its runs (with
                                their subagents'), what the agents remember
                                of it, and its drafts
DELETE /api/conversations       delete every conversation of the caller:
                                the whole chat history

A conversation is a session: the Nucleo sends its id with each command
(Form "conversation") and the engine runs it in the session
"<principal>~<id>", whose recent turns and summary are what the agents
remember of it (N3). A command sent without an id goes on in the principal's
own session, listed here with the id "" (its path is /_). Resuming a conversation is sending
the next command with its id.

The turns are the commands the user started (the top-level runs, never a
subagent's) with their answer, read from the runs of the caller's own
workspace and principal. Instant commands and approvals by voice run
without the engine and leave no run, so they are not listed. Nothing here
runs a tool or reaches a model.

Deleting the history removes the runs of the conversation (the commands,
their answers and their subagents), its episodes in memory (the recent turns
and the summary the agents read) and its drafts. The memories the user keeps
on the Memory page (facts, preferences) and the audit log stay. While a
command is still running, waiting for an approval or for a tool in a
conversation, it is not deleted (409): its answer would come back with
nowhere to go. Only the caller's own runs, in their own workspace, are ever
reached.
"""

from __future__ import annotations

import asyncio
from typing import Any, Dict, List, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import or_

from app.agents.orchestrator import CONVERSATION_SEPARATOR, command_id_of
from app.api.run_views import run_result, worker_context
from app.api.shapes import Shape
from app.core.security import Principal, resolve_principal

router = APIRouter(prefix="/api/conversations", tags=["conversations"])

TITLE_CHARS = 120
ANSWER_CHARS = 4000
MAX_TURNS = 200
# The path of the principal's own session, the conversation with the id "".
OWN_SESSION = "_"
# A run in one of these has not ended: its conversation is not deleted.
UNFINISHED = frozenset({"queued", "running", "waiting_approval", "waiting_tool", "retrying"})


def _conversation_of(session_id: str, principal_id: str) -> Optional[str]:
    """The conversation id of a session of the principal, or None."""
    if session_id == principal_id:
        return ""
    prefix = principal_id + CONVERSATION_SEPARATOR
    if session_id.startswith(prefix):
        rest = session_id[len(prefix) :]
        return rest if command_id_of(rest) == rest else None
    return None


def _cut(text: str, limit: int) -> str:
    text = text.strip()
    return text if len(text) <= limit else text[:limit] + "…"


def _answer(row: Any) -> str:
    """What the user read as the answer: the text, or one line for a run that did not end with one."""
    from app.agents.orchestrator import _stopped_note

    value = run_result(row)
    if isinstance(value, str):
        return _cut(value, ANSWER_CHARS)
    note = _stopped_note(value)
    if note:
        return note
    if row.error:
        return _cut(f"Error: {row.error}", ANSWER_CHARS)
    return ""


def _session_of(principal: Principal, conversation: str) -> str:
    return f"{principal.id}{CONVERSATION_SEPARATOR}{conversation}" if conversation else principal.id


def _sessions(column: Any, principal: Principal, only: Optional[str]) -> Any:
    """The SQL filter on a session column: every conversation of the principal, or `only`."""
    if only is None:
        return or_(column == principal.id, column.startswith(principal.id + CONVERSATION_SEPARATOR, autoescape=True))
    return column == _session_of(principal, only)


def _turns(principal: Principal, only: Optional[str] = None) -> Dict[str, List[Dict[str, Any]]]:
    """
    The principal's top-level runs by conversation, oldest first; with
    `only`, the runs of that conversation alone.

    The database picks the rows by session (an indexed column): only the
    sessions of the principal's conversations, or the one asked for, so the
    snapshots of other runs (with their tool results) are never read.
    """
    from app.api.runs import _snapshot
    from app.core.db import SessionLocal
    from app.domain.models.runtime_state import AgentRun as DbAgentRun

    sessions = _sessions(DbAgentRun.session_id, principal, only)
    grouped: Dict[str, List[Dict[str, Any]]] = {}
    with SessionLocal() as db:
        rows = (
            db.query(DbAgentRun)
            .filter(DbAgentRun.principal_id == principal.id, sessions)
            .order_by(DbAgentRun.created_at.asc())
            .yield_per(100)
        )
        for row in rows:
            conversation = _conversation_of(str(row.session_id or ""), principal.id)
            if conversation is None:
                continue
            snapshot = _snapshot(row)
            if snapshot is None or snapshot.get("workspace_id") != principal.workspace_id:
                continue
            if snapshot.get("parent_run_id"):
                continue
            worker = worker_context(snapshot)
            task = worker.get("task")
            if isinstance(task, dict):
                channel = task.get("input_channel") or "text"
                task = task.get("description")
            else:
                channel = "text"
            if not isinstance(task, str) or not task.strip():
                continue
            # What the user heard (Z2b); the full answer is in the run's history.
            spoken = worker.get("spoken")
            # The model that wrote the answer (roadmap point 6), when known.
            model = worker.get("worker_model")
            answer = _answer(row)
            grouped.setdefault(conversation, []).append(
                {
                    "run_id": row.id,
                    "task": _cut(task, ANSWER_CHARS),
                    "answer": _cut(spoken, ANSWER_CHARS) if isinstance(spoken, str) and spoken else answer,
                    "full_in_run": isinstance(spoken, str) and bool(spoken) and spoken != answer,
                    "status": str(row.status).lower(),
                    "channel": "voice" if channel == "voice" else "text",
                    "created_at": row.created_at.isoformat() if row.created_at else None,
                    "model": model if isinstance(model, str) and model else None,
                }
            )
    return grouped


class ConversationSummary(Shape):
    id: str
    title: str
    turns: int
    started_at: Optional[str]
    updated_at: Optional[str]
    # The turn that matched the search, to show why it is listed.
    match: Optional[str]


class ConversationList(Shape):
    conversations: List[ConversationSummary]
    total: int


class ConversationTurn(Shape):
    run_id: str
    task: str
    answer: str
    # The run's history says more than the answer (Z2b).
    full_in_run: bool
    status: str
    channel: Literal["voice", "text"]
    created_at: Optional[str]
    # "provider:model" that wrote the answer (roadmap point 6); null for a
    # run from before, or one that ended without a model answer.
    model: Optional[str] = None


class Conversation(Shape):
    id: str
    turns: List[ConversationTurn]
    total: int


@router.get("", response_model=ConversationList)
async def list_conversations(
    q: Optional[str] = Query(default=None, max_length=200),
    limit: int = Query(default=50, ge=1, le=200),
    principal: Principal = Depends(resolve_principal),
) -> Dict[str, Any]:
    needle = (q or "").strip().lower()
    found: List[Dict[str, Any]] = []
    for conversation, turns in _turns(principal).items():
        match = None
        if needle:
            match = next(
                (turn for turn in turns if needle in turn["task"].lower() or needle in turn["answer"].lower()), None
            )
            if match is None:
                continue
        found.append(
            {
                "id": conversation,
                "title": _cut(turns[0]["task"], TITLE_CHARS),
                "turns": len(turns),
                "started_at": turns[0]["created_at"],
                "updated_at": turns[-1]["created_at"],
                # The turn that matched the search, to show why it is listed.
                "match": _cut(match["task"], TITLE_CHARS) if match else None,
            }
        )
    found.sort(key=lambda item: item["updated_at"] or "", reverse=True)
    return {"conversations": found[:limit], "total": len(found)}


@router.get("/{conversation_id}", response_model=Conversation)
async def get_conversation(conversation_id: str, principal: Principal = Depends(resolve_principal)) -> Dict[str, Any]:
    # "_" (never a conversation id) stands for the principal's own session, whose id is "".
    wanted = "" if conversation_id == OWN_SESSION else command_id_of(conversation_id)
    if conversation_id != OWN_SESSION and not wanted:
        raise HTTPException(status_code=404, detail="No such conversation.")
    turns = _turns(principal, only=wanted).get(wanted)
    if not turns:
        raise HTTPException(status_code=404, detail="No such conversation.")
    return {"id": wanted, "turns": turns[-MAX_TURNS:], "total": len(turns)}


class ConversationsDeleted(Shape):
    # The conversations deleted, and their runs (with the subagents').
    conversations: int
    runs: int


def _delete(principal: Principal, only: Optional[str]) -> Dict[str, int]:
    """
    Delete the principal's conversations (all, or `only`): their runs, their
    episodes in memory and their drafts. Nothing is deleted while a run in
    them has not ended (409). With `only`, a conversation that left nothing
    is not found (404).
    """
    import shutil

    from app.api.runs import _snapshot
    from app.core.db import SessionLocal
    from app.domain.models.memory import MemoryChunk
    from app.domain.models.runtime_state import AgentRun as DbAgentRun
    from app.files import drafts
    from app.memory.retrieval import MemoryKind

    with SessionLocal() as db:
        rows = (
            db.query(DbAgentRun.id, DbAgentRun.session_id, DbAgentRun.status, DbAgentRun.input_data)
            .filter(DbAgentRun.principal_id == principal.id, _sessions(DbAgentRun.session_id, principal, only))
            .all()
        )
        runs: List[str] = []
        sessions: set[str] = set()
        for row in rows:
            session = str(row.session_id or "")
            if _conversation_of(session, principal.id) is None:
                continue
            snapshot = _snapshot(row)
            if snapshot is None or snapshot.get("workspace_id") != principal.workspace_id:
                continue
            if str(row.status).lower() in UNFINISHED:
                raise HTTPException(
                    status_code=409,
                    detail="A command is still running in this conversation: stop it or wait for it to end.",
                )
            runs.append(row.id)
            sessions.add(session)

        episodes = db.query(MemoryChunk).filter(
            MemoryChunk.workspace_id == principal.workspace_id,
            MemoryChunk.principal_id == principal.id,
            MemoryChunk.kind == MemoryKind.EPISODE.value,
            _sessions(MemoryChunk.session_id, principal, only),
        )
        sessions.update(str(session) for (session,) in episodes.with_entities(MemoryChunk.session_id).distinct())
        if only is not None:
            sessions.add(_session_of(principal, only))
        # The drafts of every session reached, even one whose runs are gone.
        folders = [folder for folder in (drafts.folder_of(session) for session in sessions) if folder.is_dir()]
        if only is not None and not runs and not folders and episodes.count() == 0:
            raise HTTPException(status_code=404, detail="No such conversation.")

        episodes.delete(synchronize_session=False)
        for start in range(0, len(runs), 500):
            batch = runs[start : start + 500]
            db.query(DbAgentRun).filter(DbAgentRun.id.in_(batch)).delete(synchronize_session=False)
        db.commit()

    for folder in folders:
        shutil.rmtree(folder, ignore_errors=True)
    conversations = {_conversation_of(session, principal.id) for session in sessions}
    return {"conversations": len(conversations - {None}) if only is None else 1, "runs": len(runs)}


@router.delete("", response_model=ConversationsDeleted)
async def delete_conversations(principal: Principal = Depends(resolve_principal)) -> Dict[str, int]:
    """Delete the whole chat history of the caller: every conversation, its memory of turns and its drafts."""
    return await asyncio.to_thread(_delete, principal, None)


@router.delete("/{conversation_id}", response_model=ConversationsDeleted)
async def delete_conversation(
    conversation_id: str, principal: Principal = Depends(resolve_principal)
) -> Dict[str, int]:
    """Delete one conversation: its runs, its memory of turns and its drafts."""
    wanted = "" if conversation_id == OWN_SESSION else command_id_of(conversation_id)
    if conversation_id != OWN_SESSION and not wanted:
        raise HTTPException(status_code=404, detail="No such conversation.")
    return await asyncio.to_thread(_delete, principal, wanted)


__all__ = ["router"]
