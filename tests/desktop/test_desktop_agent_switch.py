"""
@file tests/desktop/test_desktop_agent_switch.py
@description PR 7 of the architecture plan: the agent switch next to "+" in
the Nucleo (ADR-117), on the system the app is installed on (Windows and
Linux), with the real engine, real PostgreSQL and the static export in
Chromium.

Where that goes wrong:

- a new window that sends its commands to the agents when nothing was
  chosen (Chat is the default), or a Chat answer that reaches the Critic or
  offers the model tools;
- a request with several steps answered in Chat instead of asked about
  (with the reason in words, not its key):
  the proposal must show above the bar without a model call, and stay
  inside a narrow window (360 px);
- "Usa gli agenti" / "Use the agents" that does not run the agents for that
  request, or "Rispondi tu" / "Just answer" that runs them anyway; the card
  left on screen after an answer;
- Ctrl+Shift+A that does nothing, or a switch forgotten after a reload (a
  crash or a restart of the window): the commands after it go to the
  agents.

In Italian at 360 px and in English at 1280 px. Needs the static export
(frontend/out) and Playwright's Chromium (AEHUB_BROWSER_SMOKE=1), and
PostgreSQL with pgvector, like the experience suite.
"""

from __future__ import annotations

import json
from typing import Any, Dict, List

import desktop_harness as harness
import pytest
from desktop_browser import launch_page, screenshot


class TalkingModel(harness.FakeModelServer):
    """Every model answers in words, saying what it was asked; the Critic accepts."""

    def answer(self, body: Dict[str, Any]) -> Dict[str, Any]:
        reply = super().answer(body)
        if body["model"] != harness.CRITIC:
            asked = body["messages"][-1].get("content") or ""
            words = asked if isinstance(asked, str) else json.dumps(asked)
            reply["choices"][0]["message"] = {
                "role": "assistant",
                "content": f"Answer {len(self.requests)}: {words[-60:]}",
            }
        return reply

    def critics(self) -> int:
        return sum(1 for body in list(self.requests) if body["model"] == harness.CRITIC)


TEXT = {
    "en": {
        "command": "Command",
        "plain": "Tell me about apples",
        "steps": "Book the flights, then the hotel, then the dinner",
        "steps_again": "Pack the bags, then call a taxi, then check in",
        "after": "Tell me about pears",
        "yes": "Use the agents",
        "no": "Just answer",
        "proposal": "Aurora proposes the agents",
        "reason": "it has several steps",
    },
    "it": {
        "command": "Comando",
        "plain": "Parlami delle mele",
        "steps": "Prenota i voli, poi l'hotel, poi la cena",
        "steps_again": "Fai le valigie, poi chiama un taxi, poi fai il check-in",
        "after": "Parlami delle pere",
        "yes": "Usa gli agenti",
        "no": "Rispondi tu",
        "proposal": "Aurora propone gli agenti",
        "reason": "ha più passi",
    },
}


@harness.requires_engine()
@harness.requires_browser()
@pytest.mark.parametrize(
    ("language", "size"), [("it", (360, 740)), ("en", (1280, 860))], ids=["italian-narrow", "english"]
)
def test_chat_by_default_the_proposal_and_the_switch(tmp_path, language, size):
    from playwright.sync_api import expect, sync_playwright

    say = TEXT[language]
    with TalkingModel() as model:
        engine = harness.Engine(tmp_path, model, harness.EXPORT)

        with harness.running_engine(engine), sync_playwright() as playwright:
            errors: List[str] = []
            browser, context, page = launch_page(playwright, language, size, errors)

            try:
                page.goto(engine.launch_url)
                page.wait_for_url(f"{engine.origin}/control-plane**")
                harness.configure_models(
                    lambda path, body: context.request.put(f"{engine.origin}{path}", data=body).json(),
                    lambda path: context.request.post(f"{engine.origin}{path}").json(),
                )
                language_set = context.request.put(
                    f"{engine.origin}/api/settings", data={"values": {"AEHUB_UI_LANGUAGE": language}}
                )
                assert language_set.ok, language_set.text()

                page.goto(f"{engine.origin}/")
                expect(page.get_by_test_id("engine-state").locator("[data-state='live']")).to_have_count(
                    1, timeout=30_000
                )
                switch = page.get_by_test_id("agent-switch")
                # Nothing chosen in this window: Chat.
                expect(switch).to_have_attribute("aria-pressed", "false")
                expect(switch).to_be_in_viewport()
                command = page.get_by_role("textbox", name=say["command"])

                # A plain question: one model call, no tools, no Critic.
                command.fill(say["plain"])
                command.press("Enter")
                expect(page.get_by_text(say["plain"]).last).to_be_visible()
                harness.wait_for(lambda: model.requests or None, 60, "the Chat answer")
                expect(page.get_by_text(f"{say['plain']}").last).to_be_visible(timeout=30_000)
                expect(page.get_by_text("Answer ").first).to_be_visible(timeout=30_000)
                assert model.critics() == 0
                # (A streamed request and, as this fake does not stream, the same one again.)
                offered = {tool["function"]["name"] for body in model.requests for tool in body.get("tools") or []}
                assert offered == {"serve_agente"}, f"The model in Chat was offered tools: {offered}"
                asked = len(model.requests)

                # Several steps: asked about, with no model call.
                command.fill(say["steps"])
                command.press("Enter")
                card = page.get_by_test_id("agent-proposal")
                expect(card).to_be_visible(timeout=30_000)
                expect(card).to_contain_text(say["proposal"])
                # The reason in words, never its key.
                expect(card).to_contain_text(say["reason"])
                yes = card.get_by_role("button", name=say["yes"])
                expect(yes).to_be_in_viewport()
                assert len(model.requests) == asked, "The proposal called the model."
                screenshot(page, f"agent-proposal-{language}-{size[0]}.png")

                # Yes: the agents run that request, the Critic reviews it, the card goes.
                yes.click()
                expect(card).to_have_count(0)
                harness.wait_for(lambda: model.critics() >= 1 or None, 90, "the agents and their Critic")
                expect(page.get_by_text(say["steps"][-20:]).last).to_be_visible(timeout=60_000)
                expect(switch).to_have_attribute("aria-pressed", "false")

                # Asked again, and no: answered in Chat, no Critic.
                critics = model.critics()
                command.fill(say["steps_again"])
                command.press("Enter")
                expect(card).to_be_visible(timeout=30_000)
                card.get_by_role("button", name=say["no"]).click()
                expect(card).to_have_count(0)
                expect(page.get_by_text(say["steps_again"][-20:]).last).to_be_visible(timeout=60_000)
                assert model.critics() == critics, "'Just answer' ran the agents."

                # Ctrl+Shift+A: the agents, remembered after a reload.
                page.keyboard.press("ControlOrMeta+Shift+A")
                expect(switch).to_have_attribute("aria-pressed", "true")
                page.reload()
                expect(page.get_by_test_id("engine-state").locator("[data-state='live']")).to_have_count(
                    1, timeout=30_000
                )
                expect(switch).to_have_attribute("aria-pressed", "true")
                command.fill(say["after"])
                command.press("Enter")
                harness.wait_for(lambda: model.critics() > critics or None, 90, "the agents after the switch")
                expect(page.get_by_text(say["after"][-12:]).last).to_be_visible(timeout=60_000)
                expect(card).to_have_count(0)
                screenshot(page, f"agent-switch-on-{language}-{size[0]}.png")
            finally:
                context.close()
                browser.close()

            assert errors == []

    harness.wait_for(lambda: not harness.pg_ctl_status(engine.data_dir) or None, 30, "Postgres to stop")
