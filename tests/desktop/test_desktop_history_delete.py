"""
@file tests/desktop/test_desktop_history_delete.py
@description Deleting the chat history of the Nucleo: one conversation, or
all of them.

On the system the app is installed on (Windows and Linux), with the real
engine, real PostgreSQL and the static export in Chromium, the data folder
in a path with spaces and accents, as a user's profile can be:

- through the API: deleting a conversation removes its commands and answers
  and its drafts on disk, and nothing of the other conversations; while a
  command waits for an approval nothing is deleted (409), one conversation
  or all; once it ends the whole history goes, drafts included; after the
  engine restarts nothing comes back; an unknown or malformed conversation
  is not found (404);
- in the page: HISTORY deletes one conversation after a question in the
  app's own dialog (Cancel deletes nothing); the one on screen is emptied
  and the next command starts a new conversation; Clear history deletes the
  rest; a reload shows nothing deleted coming back.

In Italian at 360 px and in English at 1280 px. The browser parts need the
static export (frontend/out) and Playwright's Chromium (AEHUB_BROWSER_SMOKE=1);
the engine needs PostgreSQL with pgvector, like the experience suite.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Dict, List

import desktop_harness as harness
from desktop_browser import browser_page, screenshot

DRAFT = "Résumé del viaggio.md"


class HistoryModel(harness.FakeModelServer):
    """
    The worker answers in words, saying what it was asked; a command that
    asks for a draft makes one; one that asks for the shell waits for the
    owner's approval (the harness's default). The Critic accepts.
    """

    def answer(self, body: Dict[str, Any]) -> Dict[str, Any]:
        if body["model"] == harness.CRITIC:
            return super().answer(body)
        asked = _last_user(body["messages"])
        if "shell" in asked:
            return super().answer(body)
        reply = super().answer(body)
        message: Dict[str, Any] = {"role": "assistant", "content": None}
        if "draft" in asked and not any(item.get("role") == "tool" for item in body["messages"]):
            message["tool_calls"] = [
                {
                    "id": "call_draft_1",
                    "type": "function",
                    "function": {
                        "name": "create_draft",
                        "arguments": json.dumps({"name": DRAFT, "content": "# Lisbona"}),
                    },
                }
            ]
        else:
            message["content"] = f"Answer to: {asked[:40]}"
        reply["choices"][0]["message"] = message
        return reply


def _last_user(messages: List[Dict[str, Any]]) -> str:
    """The command of this turn: the last user message that is not context the engine added ("[L5 · …")."""
    for item in reversed(messages):
        content = item.get("content")
        content = content if isinstance(content, str) else json.dumps(content)
        if item.get("role") == "user" and not content.startswith("["):
            return content
    return ""


def _drafts(engine: harness.Engine) -> List[Path]:
    return [path for path in (engine.data_dir / "drafts").rglob("*") if path.is_file()]


def _ids(client: Any) -> List[str]:
    return sorted(item["id"] for item in client.get("/api/conversations").json()["conversations"])


# 1. THROUGH THE API


@harness.requires_engine()
def test_the_history_is_deleted_with_its_drafts_and_never_while_a_command_waits(tmp_path):
    with HistoryModel() as model:
        engine = harness.Engine(tmp_path, model, harness.EXPORT, data_dir=tmp_path / "dati di Renée Æ")
        with harness.running_engine(engine), engine.client() as client:
            harness.onboard_client(client)

            def ask(text: str, conversation: str) -> None:
                answered = client.post("/api/orchestrator/ask", data={"text": text, "conversation": conversation})
                assert answered.status_code == 200, answered.text

            ask("Make a draft of the trip", "trip")
            ask("And the museums?", "trip")
            ask("Summarize my notes", "notes")
            ask("What time is it?", "")
            assert _ids(client) == ["", "notes", "trip"]
            assert [path.name for path in _drafts(engine)] == [DRAFT]

            # One conversation: its turns and its draft go, the others stay.
            deleted = client.delete("/api/conversations/trip")
            assert deleted.status_code == 200, deleted.text
            assert deleted.json() == {"conversations": 1, "runs": 2}
            assert _ids(client) == ["", "notes"]
            assert client.get("/api/conversations/trip").status_code == 404
            assert _drafts(engine) == []
            assert client.get("/api/conversations/notes").json()["turns"][0]["task"] == "Summarize my notes"

            # Unknown, already deleted or malformed: not found.
            for wrong in ("trip", "nothing-here", "bad%20id!", "x" * 65):
                assert client.delete(f"/api/conversations/{wrong}").status_code == 404, wrong

            # A command waiting for the owner's approval: nothing is deleted.
            ask(harness.COMMAND, "work")
            pending = harness.wait_for(lambda: client.get("/api/approvals").json(), 60, "the approval request")
            for path in ("/api/conversations/work", "/api/conversations"):
                refused = client.delete(path)
                assert refused.status_code == 409, refused.text
                assert "still running" in refused.text
            assert _ids(client) == ["", "notes", "work"]

            # Denied, the command ends: now the whole history goes.
            run_id = pending[0]["run_id"]
            denied = client.post(f"/api/approvals/{pending[0]['id']}", json={"decision": "deny"})
            assert denied.status_code == 200, denied.text
            harness.wait_for(
                lambda: (
                    client.get(f"/api/runs/{run_id}").json()["status"]
                    not in ("queued", "running", "waiting_approval", "waiting_tool", "retrying")
                    or None
                ),
                120,
                "the denied run to end",
            )
            ask("Make a draft of the trip again", "trip")
            assert len(_drafts(engine)) == 1
            cleared = client.delete("/api/conversations")
            assert cleared.status_code == 200, cleared.text
            assert cleared.json()["conversations"] == 4
            assert _ids(client) == []
            assert _drafts(engine) == []
            assert client.get("/api/conversations/_").status_code == 404
            # Nothing left: clearing again is not an error.
            assert client.delete("/api/conversations").json() == {"conversations": 0, "runs": 0}

        # After a restart, on the same database: nothing comes back.
        with harness.running_engine(engine), engine.client() as client:
            assert _ids(client) == []

    harness.wait_for(lambda: not harness.pg_ctl_status(engine.data_dir) or None, 30, "Postgres to stop")


# 2. IN THE PAGE


TEXT = {
    "it": {
        "command": "Comando",
        "history": "CRONOLOGIA",
        "chat": "CONVERSAZIONE",
        "view": "Vista della conversazione",
        "remove": "Elimina la conversazione: ",
        "removeButton": "Elimina",
        "cancel": "Annulla",
        "removeTitle": "Eliminare questa conversazione?",
        "removed": "Conversazione eliminata.",
        "clear": "Cancella cronologia",
        "clearTitle": "Cancellare tutta la cronologia della chat?",
        "cleared": "Cronologia cancellata: 1 conversazione eliminata.",
        "none": "Ancora nessuna conversazione.",
        "list": "Conversazioni passate",
    },
    "en": {
        "command": "Command",
        "history": "HISTORY",
        "chat": "CONVERSATION",
        "view": "Conversation view",
        "remove": "Delete the conversation: ",
        "removeButton": "Delete",
        "cancel": "Cancel",
        "removeTitle": "Delete this conversation?",
        "removed": "Conversation deleted.",
        "clear": "Clear history",
        "clearTitle": "Clear the whole chat history?",
        "cleared": "History cleared: 1 conversation deleted.",
        "none": "No conversation yet.",
        "list": "Past conversations",
    },
}


@harness.requires_engine()
@harness.requires_browser()
@harness.window_sizes(tall=True)
def test_the_history_is_deleted_in_the_nucleo(tmp_path, language, size):
    from playwright.sync_api import expect

    say = TEXT[language]
    with HistoryModel() as model:
        engine = harness.Engine(tmp_path, model, harness.EXPORT, data_dir=tmp_path / "dati di Renée Æ")

        with harness.running_engine(engine):
            with browser_page(language, size, check_dialogs=True, init_script=harness.AGENT_ON) as (context, page):
                harness.onboard_page(page, engine)
                harness.set_language(context, engine, language)

                page.goto(f"{engine.origin}/")
                command = page.get_by_role("textbox", name=say["command"])
                expect(command).to_be_editable(timeout=30_000)

                def send(text: str) -> None:
                    command.fill(text)
                    command.press("Enter")
                    expect(page.get_by_text(f"Answer to: {text}").first).to_be_visible(timeout=60_000)

                # Two conversations: the first, then a new one on screen.
                send("Tell me about apples")
                history = page.get_by_role("button", name=say["history"])
                history.click()
                page.get_by_role(
                    "button", name="Nuova conversazione" if language == "it" else "New conversation"
                ).click()
                send("Tell me about pears")

                history.click()
                listed = page.get_by_role("list", name=say["list"])
                expect(listed.get_by_role("listitem")).to_have_count(2, timeout=30_000)

                # Cancel deletes nothing.
                page.get_by_role("button", name=say["remove"] + "Tell me about pears").click()
                dialog = page.get_by_role("dialog", name=say["removeTitle"])
                expect(dialog).to_be_visible()
                dialog.get_by_role("button", name=say["cancel"]).click()
                expect(dialog).to_have_count(0)
                expect(listed.get_by_role("listitem")).to_have_count(2)

                # The conversation on screen, deleted after the question.
                page.get_by_role("button", name=say["remove"] + "Tell me about pears").click()
                screenshot(page, f"history-delete-{language}-{size[0]}.png")
                dialog.get_by_role("button", name=say["removeButton"], exact=True).click()
                expect(page.get_by_text(say["removed"])).to_be_visible(timeout=30_000)
                expect(listed.get_by_role("listitem")).to_have_count(1)
                expect(listed.get_by_text("Tell me about pears")).to_have_count(0)

                # Its lines are gone; the next command starts a new conversation.
                page.get_by_role("group", name=say["view"]).get_by_role(
                    "button", name=re.compile(f"^{say['chat']}")
                ).click()
                expect(page.get_by_text("Answer to: Tell me about pears")).to_have_count(0)
                send("Tell me about plums")
                history.click()
                expect(listed.get_by_role("listitem")).to_have_count(2, timeout=30_000)
                expect(listed.get_by_text("Tell me about plums")).to_be_visible()

                # Clear history: everything goes, after the question.
                page.get_by_role("button", name=say["remove"] + "Tell me about plums").click()
                page.get_by_role("dialog").get_by_role("button", name=say["removeButton"], exact=True).click()
                expect(listed.get_by_role("listitem")).to_have_count(1, timeout=30_000)
                page.get_by_role("button", name=say["clear"]).click()
                clear = page.get_by_role("dialog", name=say["clearTitle"])
                expect(clear).to_be_visible()
                screenshot(page, f"history-clear-{language}-{size[0]}.png")
                clear.get_by_role("button", name=say["clear"]).click()
                expect(page.get_by_text(say["cleared"])).to_be_visible(timeout=30_000)
                expect(page.get_by_text(say["none"])).to_be_visible()
                expect(page.get_by_role("button", name=say["clear"])).to_have_count(0)

                # After a reload, nothing deleted comes back.
                page.reload()
                history = page.get_by_role("button", name=say["history"])
                history.click()
                expect(page.get_by_text(say["none"])).to_be_visible(timeout=30_000)
                expect(page.get_by_text("Answer to: Tell me about apples")).to_have_count(0)

    harness.wait_for(lambda: not harness.pg_ctl_status(engine.data_dir) or None, 30, "Postgres to stop")
