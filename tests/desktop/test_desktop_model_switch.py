"""
@file tests/desktop/test_desktop_model_switch.py
@description Switching model mid-conversation (point 6 of the post-1.1.0 roadmap).

On the system the app is installed on (Windows and Linux), with the real
engine, real PostgreSQL and the static export in Chromium:

- through the API: a model chosen for a command answers first, and its
  role's chain follows only if it fails; the conversation records which
  model wrote each answer; a model the Critic reviews with, a provider that
  does not exist and a malformed choice are refused (422), on /ask and on
  /listen, before anything runs; a model with a smaller context window than
  the chains' gets the conversation cut to its window (recent turns and the
  summary of the older ones), and the new message whole;
- in the page: SETTINGS' chains are offered in the Nucleo (never the
  Critic's), in the picker under the command bar with the provider's logo,
  inside the window at both sizes; the choice is noted in the conversation
  as one quiet line with the two models' logos (as T3 Code draws its context
  handoff), whose tooltip and accessible name carry the whole sentence, and
  which fits the narrow pane without scrolling sideways; it is sent with the
  next commands, it is still there after a reload, and a past conversation
  shows where the model changed with the same line.

In Italian at 360 px and in English at 1280 px. The browser parts need the
static export (frontend/out) and Playwright's Chromium (AEHUB_BROWSER_SMOKE=1);
the engine needs PostgreSQL with pgvector, like the experience suite.
"""

from __future__ import annotations

import json
from typing import Any, Dict, List

import desktop_harness as harness
from desktop_browser import browser_page, screenshot

OTHER = "desk-other"
SMALL = "desk-small"
# What the small model can read: far less than the chains' local window.
SMALL_WINDOW = 4_000


class TalkingModel(harness.FakeModelServer):
    """Every model answers in words, saying who it is; the Critic accepts."""

    long = False

    def answer(self, body: Dict[str, Any]) -> Dict[str, Any]:
        reply = super().answer(body)
        if body["model"] != harness.CRITIC:
            text = f"{body['model']} answers number {len(self.requests)}."
            if self.long:
                # A long answer: the conversation grows past a small window.
                text += " " + " ".join(f"detail{index}" for index in range(900))
            reply["choices"][0]["message"] = {"role": "assistant", "content": text}
        return reply

    def workers(self, words: str = "") -> List[Dict[str, Any]]:
        """The answering models' requests (not the Critic's) carrying these words."""
        return [
            body
            for body in list(self.requests)
            if body["model"] != harness.CRITIC and words in json.dumps(body["messages"])
        ]


def _chains(put: harness.PutSettings) -> None:
    """Use two models in every implementer's chain after onboarding."""
    roles: Dict[str, List[str]] = {
        role: [f"local:{harness.WORKER}", f"local:{OTHER}"]
        for role in ("architect", "research", "fast_worker", "triage")
    }
    roles["critic"] = [f"local:{harness.CRITIC}"]
    price = {"input": 1.0, "output": 2.0}
    configured = put(
        "/api/settings",
        {
            "values": {
                "AEHUB_MODEL_ROLES": json.dumps(roles),
                "AEHUB_MODEL_PRICES": json.dumps(
                    {harness.WORKER: price, OTHER: price, SMALL: price, harness.CRITIC: {"input": 0.5, "output": 1.0}}
                ),
            }
        },
    )
    assert configured["ready"] is True, configured["issues"]


# 1. THROUGH THE API


@harness.requires_engine()
def test_the_chosen_model_answers_and_a_smaller_one_gets_the_conversation_cut_to_its_window(tmp_path):
    with TalkingModel() as model:
        engine = harness.Engine(tmp_path, model, harness.EXPORT)
        with harness.running_engine(engine), engine.client() as client:
            _chains(harness.onboard_client(client))

            def ask(text: str, chosen: str = "") -> Any:
                return client.post(
                    "/api/orchestrator/ask", data={"text": text, "conversation": "trip", "model": chosen}
                )

            # Refused before anything runs: the Critic's model, an unknown
            # provider, no model after the provider, on /ask and on /listen.
            before = len(model.requests)
            for wrong in (f"local:{harness.CRITIC}", "nowhere:some-model", "local:", "  :  "):
                refused = ask("Hello", wrong)
                assert refused.status_code == 422, (wrong, refused.text)
            critic = ask("Hello", f"local:{harness.CRITIC}").json()["detail"]
            assert "Critic" in json.dumps(critic), critic
            listened = client.post(
                "/api/orchestrator/listen",
                data={"model": f"local:{harness.CRITIC}"},
                files={"audio": ("voice.webm", b"\x1a\x45\xdf\xa3", "audio/webm")},
            )
            assert listened.status_code == 422, listened.text
            assert len(model.requests) == before, "A refused choice reached a model."

            # Automatic: the chain's first model answers.
            model.long = True
            for number in range(3):
                answered = ask(f"Plan day {number} of the trip.")
                assert answered.status_code == 200, answered.text
            assert all(body["model"] == harness.WORKER for body in model.workers("Plan day"))

            # The second model of the chain, chosen: it answers first.
            asked = len(model.workers())
            answered = ask("Now the museums.", f"local:{OTHER}")
            assert answered.status_code == 200, answered.text
            assert f"{OTHER} answers" in answered.text
            assert model.workers()[asked]["model"] == OTHER

            # A model with a smaller window, not in any chain: the conversation
            # is cut to what it reads; the new message goes whole.
            windowed = client.put(
                "/api/settings", json={"values": {"AEHUB_MODEL_CONTEXT": json.dumps({SMALL: SMALL_WINDOW})}}
            )
            assert windowed.status_code == 200, windowed.text
            message = "Now the restaurants: " + " ".join(f"wish{index}" for index in range(600))
            answered = ask(message, f"local:{SMALL}")
            assert answered.status_code == 200, answered.text
            small = [body for body in model.workers() if body["model"] == SMALL]
            assert small, "The small model was never asked."
            sent = json.dumps(small[0]["messages"])
            assert "wish599" in sent and "wish0 " in sent, "The new message was cut."
            # About 4 characters a token: what it got fits its window.
            assert len(sent) < SMALL_WINDOW * 4, len(sent)
            larger = json.dumps(model.workers("museums")[0]["messages"])
            assert len(sent) - len(message) < len(larger), "The small model got as much as the large one."

            # The conversation says which model wrote each answer.
            turns = client.get("/api/conversations/trip").json()["turns"]
            assert [turn["model"] for turn in turns] == [f"local:{harness.WORKER}"] * 3 + [
                f"local:{OTHER}",
                f"local:{SMALL}",
            ]

    harness.wait_for(lambda: not harness.pg_ctl_status(engine.data_dir) or None, 30, "Postgres to stop")


# 2. IN THE PAGE


TEXT = {
    "en": {
        "command": "Command",
        "picker": "Model for the next messages",
        "switched": f"Model changed: from Automatic (by role) to local:{OTHER}.",
        "before": f"Model changed here: from local:{harness.WORKER} to local:{OTHER}.",
        "files": "Files attached to earlier messages do not go over",
        "automatic": "Automatic (by role)",
        "history": "HISTORY",
    },
    "it": {
        "command": "Comando",
        "picker": "Modello per i prossimi messaggi",
        "switched": f"Modello cambiato: da Automatico (per ruolo) a local:{OTHER}.",
        "before": f"Qui il modello è cambiato: da local:{harness.WORKER} a local:{OTHER}.",
        "files": "I file allegati ai messaggi precedenti non passano",
        "automatic": "Automatico (per ruolo)",
        "history": "CRONOLOGIA",
    },
}


@harness.requires_engine()
@harness.requires_browser()
@harness.window_sizes()
def test_the_model_is_chosen_in_the_nucleo_and_the_conversation_shows_where_it_changed(tmp_path, language, size):
    from playwright.sync_api import expect

    say = TEXT[language]
    with TalkingModel() as model:
        engine = harness.Engine(tmp_path, model, harness.EXPORT)

        with harness.running_engine(engine):
            with browser_page(language, size, init_script=harness.AGENT_ON) as (context, page):
                _chains(harness.onboard_page(page, engine))
                harness.set_language(context, engine, language)

                page.goto(f"{engine.origin}/")
                expect(page.get_by_test_id("engine-state").locator("[data-state='live']")).to_have_count(
                    1, timeout=30_000
                )
                picker = page.get_by_role("combobox", name=say["picker"])
                expect(picker).to_have_value("")
                # The chains' models, once each; never the Critic's.
                expect(picker.locator("option")).to_have_count(3, timeout=30_000)
                assert picker.locator("option", has_text=harness.CRITIC).count() == 0
                _picker_by_the_command_bar(page, picker, say, size)

                command = page.get_by_role("textbox", name=say["command"])
                command.fill("Tell me about apples")
                command.press("Enter")
                expect(page.get_by_text(f"{harness.WORKER} answers").first).to_be_visible(timeout=60_000)

                picker.select_option(f"local:{OTHER}")
                # The picker's logo follows the choice: a model of the local server.
                expect(page.locator("footer svg[data-provider]")).to_have_attribute("data-provider", "local")
                switched = page.get_by_role("note", name=say["switched"], exact=False)
                expect(switched).to_have_count(1)
                expect(switched).to_be_visible()
                _switch_line(switched, say, say["automatic"], OTHER, ["automatic", "local"])
                assert say["files"] in (switched.get_attribute("title") or "")
                switched.scroll_into_view_if_needed()
                screenshot(page, f"model-switched-{language}-{size[0]}.png")

                command.fill("Tell me about pears")
                command.press("Enter")
                expect(page.get_by_text(f"{OTHER} answers").first).to_be_visible(timeout=60_000)
                assert model.workers("pears")[0]["model"] == OTHER

                # After a reload the choice is still the conversation's.
                page.reload()
                expect(picker).to_have_value(f"local:{OTHER}", timeout=30_000)

                # The past conversation shows where the model changed.
                page.get_by_role("button", name=say["history"]).click()
                page.get_by_role("button", name="Tell me about apples").first.click()
                before = page.get_by_role("note", name=say["before"], exact=True)
                expect(before).to_be_visible(timeout=30_000)
                expect(before).to_have_count(1)
                _switch_line(before, say, harness.WORKER, OTHER, ["local", "local"])
                before.scroll_into_view_if_needed()
                screenshot(page, f"model-history-{language}-{size[0]}.png")

    harness.wait_for(lambda: not harness.pg_ctl_status(engine.data_dir) or None, 30, "Postgres to stop")


def _picker_by_the_command_bar(page: Any, picker: Any, say: Dict[str, str], size: Any) -> None:
    """The picker is under the command field, not in the conversation's tabs, inside the window."""
    assert picker.evaluate("node => !!node.closest('footer')"), "The picker is not by the command bar."
    assert page.locator("#nucleo-chat select").count() == 0, "The picker is still in the conversation's tabs."
    field = page.get_by_role("textbox", name=say["command"]).bounding_box()
    box = picker.bounding_box()
    assert field and box
    assert box["y"] >= field["y"] + field["height"] - 1, (box, field)
    assert 0 <= box["x"] and box["x"] + box["width"] <= size[0], (box, size)
    logo = page.locator("footer svg[data-provider]")
    assert logo.count() == 1
    assert logo.get_attribute("data-provider") == "automatic"


def _switch_line(note: Any, say: Dict[str, str], before: str, after: str, logos: List[str]) -> None:
    """One quiet line: the switch's mark, a logo and a name on each side, no words, no sideways scroll."""
    text = note.inner_text()
    assert before in text and after in text, text
    assert text.index(before) < text.index(after), text
    assert [logo.get_attribute("data-provider") for logo in note.locator("svg[data-provider]").all()] == logos
    # Not the long sentence on screen: it is the tooltip and the accessible name.
    assert len(text) < 60, text
    assert note.locator("svg").count() == 4  # the switch, the arrow, the two logos
    fits = note.evaluate(
        "node => { const list = node.closest('ol');"
        " return node.scrollWidth <= node.clientWidth + 1 && list.scrollWidth <= list.clientWidth + 1; }"
    )
    assert fits, "The switch line scrolls sideways."
