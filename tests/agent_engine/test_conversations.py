"""
@file tests/agent_engine/test_conversations.py
@description N6: the Nucleo's past conversations, listed, searched, resumed.

- a command sent with a conversation id runs in "<principal>~<id>"; without
  one, or with an id that is not one, in the principal's own session;
- the list groups the principal's top-level runs by conversation, newest
  first, titled by the first command; the search reads commands and answers;
- one conversation gives its turns oldest first, with the answer, a line for
  a stopped run, and the error of a failed one;
- subagents, other principals and other workspaces are never listed;
- deleting one conversation, or the whole history, removes its runs (with
  the subagents'), its episodes in memory and its drafts, and nothing of
  other conversations, principals or workspaces; nothing is deleted while a
  command in it has not ended.
"""

from __future__ import annotations

import asyncio
import json
from datetime import datetime, timedelta
from types import SimpleNamespace
from typing import List

import pytest
from fastapi import HTTPException

from app.agents import orchestrator
from app.api import conversations
from app.core.security import Principal, RoleEnum
from app.domain.models.runtime_state import AgentRun as DbAgentRun

OWNER = Principal(id="owner", role=RoleEnum.ADMIN, workspace_id="workspace-n6")
START = datetime(2026, 11, 27, 9, 0)


def test_the_session_of_a_conversation():
    assert orchestrator.conversation_session("owner", "") == "owner"
    assert orchestrator.conversation_session("owner", "c-1") == "owner~c-1"
    assert orchestrator.conversation_session("owner", "../etc") == "owner"
    assert orchestrator.conversation_session("owner", "x" * 65) == "owner"


@pytest.fixture
def rows(db_session_factory, monkeypatch):
    monkeypatch.setattr("app.core.db.SessionLocal", db_session_factory)
    minute = iter(range(1000))

    def add(
        session_id,
        task,
        result=None,
        *,
        status="completed",
        error=None,
        principal="owner",
        workspace="workspace-n6",
        parent=None,
        channel="text",
        spoken=None,
    ):
        snapshot = {
            "workspace_id": workspace,
            "parent_run_id": parent,
            "current_state": {
                "worker_context": {"task": {"description": task, "input_channel": channel}, "spoken": spoken}
            },
        }
        with db_session_factory() as db:
            db.add(
                DbAgentRun(
                    session_id=session_id,
                    principal_id=principal,
                    input_data=json.dumps(snapshot),
                    status=status,
                    result=None if result is None else json.dumps(result),
                    error=error,
                    created_at=START + timedelta(minutes=next(minute)),
                )
            )
            db.commit()

    return add


def _list(q=None):
    return asyncio.run(conversations.list_conversations(q=q, limit=50, principal=OWNER))


def _get(conversation_id):
    return asyncio.run(conversations.get_conversation(conversation_id, principal=OWNER))


def test_conversations_are_listed_searched_and_read(rows):
    rows("owner", "Che ore sono?", "Sono le 9.")
    rows("owner~trip", "Organizza il viaggio a Lisbona", "Ecco un piano in tre giorni.", channel="voice")
    rows("owner~trip", "Aggiungi un museo", {"status": "CANCELLED", "reason": "by the user"}, status="cancelled")
    rows("owner~trip", "child work", "secret", parent="run-parent")
    rows("owner~notes", "Riassumi le note", None, status="failed", error="model unreachable")
    rows("owner~trip", "not mine", "x", principal="guest")
    rows("guest~trip", "not mine either", "x", principal="guest")
    rows("owner~elsewhere", "other workspace", "x", workspace="other")
    rows("owner~bad id!", "not a conversation", "x")

    listed = _list()
    assert [item["id"] for item in listed["conversations"]] == ["notes", "trip", ""]
    trip = listed["conversations"][1]
    assert (trip["title"], trip["turns"], trip["match"]) == ("Organizza il viaggio a Lisbona", 2, None)

    assert [item["id"] for item in _list("LISBONA")["conversations"]] == ["trip"]
    # The answers are searched too, and the turn that matched is shown.
    found = _list("ore sono")["conversations"]
    assert [(item["id"], item["match"]) for item in found] == [("", "Che ore sono?")]
    assert _list("piano in tre")["conversations"][0]["match"] == "Organizza il viaggio a Lisbona"
    assert _list("secret")["total"] == 0

    turns = _get("trip")["turns"]
    assert [(turn["task"], turn["answer"], turn["channel"]) for turn in turns] == [
        ("Organizza il viaggio a Lisbona", "Ecco un piano in tre giorni.", "voice"),
        ("Aggiungi un museo", "Command stopped.", "text"),
    ]
    assert _get("notes")["turns"][0]["answer"] == "Error: model unreachable"
    assert _get("_")["turns"][0]["task"] == "Che ore sono?"

    for missing in ("nothing-here", "bad id!", "elsewhere"):
        with pytest.raises(HTTPException) as error:
            _get(missing)
        assert error.value.status_code == 404


def test_a_conversation_shows_what_was_said_and_points_to_the_run(rows):
    """Z2b: the spoken answer in the conversation; the full one stays in the run."""
    rows(
        "owner~maths",
        "Area under x^2 from 0 to 2?",
        "Integrate step by step: ... = 8/3.",
        spoken="The area is eight thirds.",
    )
    rows("owner~maths", "Chi sei?", "Sono Aurora.", spoken="Sono Aurora.")
    rows("owner~maths", "Before Z2b", "An answer saved without a spoken one.")

    turns = _get("maths")["turns"]
    assert [(turn["answer"], turn["full_in_run"]) for turn in turns] == [
        ("The area is eight thirds.", True),
        ("Sono Aurora.", False),
        ("An answer saved without a spoken one.", False),
    ]


def test_only_the_runs_of_the_conversations_are_read(rows, monkeypatch):
    """The database picks the sessions: other runs' snapshots are never decoded."""
    from app.api import runs

    rows("owner", "Che ore sono?", "Le 9.")
    rows("owner~trip", "Organizza il viaggio", "Ecco il piano.")
    rows("owner~notes", "Riassumi le note", "Fatto.")
    # Not conversations of the owner: a scheduled task, another principal.
    rows("scheduler-daily", "Daily summary", "x")
    rows("guest~trip", "not mine", "x", principal="guest")

    decoded: List[str] = []
    snapshot = runs._snapshot

    def counting(row):
        decoded.append(row.session_id)
        return snapshot(row)

    monkeypatch.setattr(runs, "_snapshot", counting)

    assert len(_list()["conversations"]) == 3
    assert sorted(decoded) == ["owner", "owner~notes", "owner~trip"]

    decoded.clear()
    assert _get("trip")["turns"][0]["answer"] == "Ecco il piano."
    assert decoded == ["owner~trip"]

    decoded.clear()
    assert _get("_")["turns"][0]["answer"] == "Le 9."
    assert decoded == ["owner"]


def test_a_command_goes_on_in_its_conversation(monkeypatch):
    seen = []

    async def answer(text, system_prompt, ui_context, session_id, principal, **kwargs):
        seen.append(session_id)
        return {"transcription": "ok"}

    monkeypatch.setattr(orchestrator, "generate_ai_response", answer)
    monkeypatch.setattr("app.core.security.resolve_principal", lambda request, db: OWNER)

    class Session:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    monkeypatch.setattr("app.core.db.SessionLocal", Session)

    async def ask(conversation):
        return await orchestrator.process_orchestration_text(
            request=SimpleNamespace(),
            text="ciao",
            ui_context="",
            role="",
            delivery="live",
            command_id="c1",
            conversation=conversation,
            image=None,
            x_session_id="ignored",
        )

    asyncio.run(ask("trip"))
    asyncio.run(ask(""))
    asyncio.run(ask("no way/../"))
    assert seen == ["owner~trip", "owner", "owner"]


def test_a_run_a_restart_interrupted_says_so_in_the_conversation(rows, db_session_factory):
    # Z4: the backend stopped while these ran; at startup they are closed.
    from app.agent_engine.restart import close_interrupted_runs

    rows("owner~work", "Riassumi i documenti", None, status="running")
    rows("owner~work", "Aspetta la mia decisione", None, status="waiting_approval")
    rows("owner~work", "Già finito", "Fatto.")
    rows("owner~work", "In coda", None, status="queued")

    closed = close_interrupted_runs(db_session_factory)
    assert len(closed) == 2
    # Nothing is left to close the second time.
    assert close_interrupted_runs(db_session_factory) == []

    with db_session_factory() as db:
        states = {row.id: (row.status, row.error) for row in db.query(DbAgentRun).all()}
    assert {states[run_id] for run_id in closed} == {
        ("failed", "Interrupted: ÆHub restarted while the run was working.")
    }
    # A run parked on an approval keeps its state: the approval still resumes it.
    assert sorted(status for status, _ in states.values()) == ["completed", "failed", "failed", "waiting_approval"]

    answers = [(turn["task"], turn["answer"], turn["status"]) for turn in _get("work")["turns"]]
    interrupted = "Command interrupted: ÆHub restarted while working on it. Ask again if you still need it."
    assert answers == [
        ("Riassumi i documenti", interrupted, "failed"),
        ("Aspetta la mia decisione", "", "waiting_approval"),
        ("Già finito", "Fatto.", "completed"),
        ("In coda", interrupted, "failed"),
    ]


# DELETING THE HISTORY


def _delete(conversation_id=None):
    if conversation_id is None:
        return asyncio.run(conversations.delete_conversations(principal=OWNER))
    return asyncio.run(conversations.delete_conversation(conversation_id, principal=OWNER))


@pytest.fixture
def remembered(db_session_factory):
    """Episodes (and other memories) of a session, as the runtime writes them."""
    from app.domain.models.memory import MemoryChunk

    def add(session_id, content, *, kind="episode", principal="owner", workspace="workspace-n6", source=None):
        with db_session_factory() as db:
            db.add(
                MemoryChunk(
                    workspace_id=workspace,
                    principal_id=principal,
                    session_id=session_id,
                    kind=kind,
                    content=content,
                    content_hash=str(hash(content)),
                    source=source,
                )
            )
            db.commit()

    def left():
        with db_session_factory() as db:
            return sorted((row.session_id or "", row.content) for row in db.query(MemoryChunk).all())

    add.left = left
    return add


@pytest.fixture
def drafted(tmp_path, monkeypatch):
    """A draft in a session's folder."""
    from app.files import drafts

    monkeypatch.setenv("AEHUB_DATA_DIR", str(tmp_path))

    def add(session_id, name="notes.md"):
        drafts.save(session_id, name, b"draft")
        return drafts.folder_of(session_id)

    return add


def _sessions_left(db_session_factory):
    with db_session_factory() as db:
        return sorted((row.session_id, row.principal_id) for row in db.query(DbAgentRun).all())


def test_one_conversation_is_deleted_with_its_memory_and_drafts(rows, remembered, drafted, db_session_factory):
    rows("owner~trip", "Organizza il viaggio", "Ecco il piano.")
    rows("owner~trip", "child work", "secret", parent="run-parent")
    rows("owner~trip", "Aggiungi un museo", None, status="failed", error="boom")
    rows("owner~notes", "Riassumi le note", "Fatto.")
    rows("owner", "Che ore sono?", "Le 9.")
    rows("guest~trip", "not mine", "x", principal="guest")
    rows("owner~trip", "other workspace", "x", workspace="other")
    remembered("owner~trip", "viaggio: Lisbona")
    remembered("owner~trip", "Summary of 5 earlier exchanges", source="session_summary")
    remembered("owner~trip", "the owner likes museums", kind="fact")
    remembered("owner~notes", "note riassunte")
    remembered("guest~trip", "guest episode", principal="guest")
    trip = drafted("owner~trip")
    notes = drafted("owner~notes")

    done = _delete("trip")
    assert done == {"conversations": 1, "runs": 3}

    assert [item["id"] for item in _list()["conversations"]] == ["", "notes"]
    with pytest.raises(HTTPException) as error:
        _get("trip")
    assert error.value.status_code == 404
    # Other principals and workspaces keep their runs.
    assert _sessions_left(db_session_factory) == [
        ("guest~trip", "guest"),
        ("owner", "owner"),
        ("owner~notes", "owner"),
        ("owner~trip", "owner"),
    ]
    # The episodes and the summary go; a fact and others' episodes stay.
    assert remembered.left() == [
        ("guest~trip", "guest episode"),
        ("owner~notes", "note riassunte"),
        ("owner~trip", "the owner likes museums"),
    ]
    assert not trip.exists() and notes.is_dir()

    # Deleted already: nothing is left to delete.
    with pytest.raises(HTTPException) as error:
        _delete("trip")
    assert error.value.status_code == 404


def test_the_own_session_is_deleted_through_its_path(rows, remembered, drafted):
    rows("owner", "Che ore sono?", "Le 9.")
    rows("owner~trip", "Organizza il viaggio", "Ecco il piano.")
    remembered("owner", "ore chieste")
    own = drafted("owner")

    assert _delete("_") == {"conversations": 1, "runs": 1}
    assert [item["id"] for item in _list()["conversations"]] == ["trip"]
    assert remembered.left() == []
    assert not own.exists()


def test_a_conversation_with_only_drafts_or_memory_left_is_still_deleted(rows, remembered, drafted):
    folder = drafted("owner~empty")
    assert _delete("empty") == {"conversations": 1, "runs": 0}
    assert not folder.exists()

    remembered("owner~forgotten", "solo un ricordo")
    assert _delete("forgotten") == {"conversations": 1, "runs": 0}
    assert remembered.left() == []


@pytest.mark.parametrize("wrong", ["bad id!", "../etc", "x" * 65, "", "nothing-here"])
def test_a_wrong_or_unknown_conversation_is_not_found(rows, wrong):
    rows("owner~trip", "Organizza il viaggio", "Ecco il piano.")
    with pytest.raises(HTTPException) as error:
        _delete(wrong)
    assert error.value.status_code == 404
    assert len(_list()["conversations"]) == 1


@pytest.mark.parametrize("status", ["queued", "running", "waiting_approval", "waiting_tool", "retrying"])
def test_nothing_is_deleted_while_a_command_has_not_ended(rows, remembered, drafted, status):
    rows("owner~trip", "Organizza il viaggio", "Ecco il piano.")
    rows("owner~trip", "Ancora in corso", None, status=status)
    rows("owner~notes", "Riassumi le note", "Fatto.")
    remembered("owner~trip", "viaggio: Lisbona")
    folder = drafted("owner~trip")

    for target in ("trip", None):
        with pytest.raises(HTTPException) as error:
            _delete(target)
        assert error.value.status_code == 409
        assert "still running" in error.value.detail

    assert [item["turns"] for item in _list()["conversations"]] == [1, 2]
    assert remembered.left() == [("owner~trip", "viaggio: Lisbona")]
    assert folder.is_dir()
    # Another conversation, where everything has ended, can still go.
    assert _delete("notes") == {"conversations": 1, "runs": 1}


def test_the_whole_history_is_deleted_and_nothing_of_others(rows, remembered, drafted, db_session_factory):
    rows("owner", "Che ore sono?", "Le 9.")
    rows("owner~trip", "Organizza il viaggio", "Ecco il piano.")
    rows("owner~trip", "child work", "secret", parent="run-parent")
    rows("owner~notes", "Riassumi le note", None, status="cancelled")
    rows("owner~elsewhere", "other workspace", "x", workspace="other")
    rows("guest", "not mine", "x", principal="guest")
    rows("scheduler-daily", "Daily summary", "x")
    rows("owner~bad id!", "not a conversation", "x")
    remembered("owner~trip", "viaggio: Lisbona")
    remembered("owner", "ore chieste")
    remembered("owner~elsewhere", "other workspace episode", workspace="other")
    remembered(None, "the owner likes museums", kind="preference")
    folders = [drafted("owner"), drafted("owner~trip")]
    guest = drafted("guest~trip")

    assert _delete() == {"conversations": 3, "runs": 4}
    assert _list() == {"conversations": [], "total": 0}
    assert _sessions_left(db_session_factory) == [
        ("guest", "guest"),
        ("owner~bad id!", "owner"),
        ("owner~elsewhere", "owner"),
        ("scheduler-daily", "owner"),
    ]
    assert remembered.left() == [("", "the owner likes museums"), ("owner~elsewhere", "other workspace episode")]
    assert not any(folder.exists() for folder in folders)
    assert guest.is_dir()

    # An empty history: nothing to delete, and no error.
    assert _delete() == {"conversations": 0, "runs": 0}


def test_another_principal_cannot_reach_the_owners_history(rows):
    rows("owner~trip", "Organizza il viaggio", "Ecco il piano.")
    guest = Principal(id="guest", role=RoleEnum.ADMIN, workspace_id="workspace-n6")
    with pytest.raises(HTTPException) as error:
        asyncio.run(conversations.delete_conversation("trip", principal=guest))
    assert error.value.status_code == 404
    assert asyncio.run(conversations.delete_conversations(principal=guest)) == {"conversations": 0, "runs": 0}
    assert len(_list()["conversations"]) == 1
