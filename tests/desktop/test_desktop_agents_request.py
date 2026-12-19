"""
@file tests/desktop/test_desktop_agents_request.py
@description Asked for agents in the Nucleo, Aurora uses them or says why not.

The real engine on real PostgreSQL, the static export in Chromium, a
scripted model. In one session, as the owner would type them:

- "Use agents to…": the worker is shown delegate_task and told to use it;
  it hands a part to a subagent, and the answer comes with no extra line;
- the same request, the model working alone: the answer ends saying that no
  subagent was used although they were asked for;
- with delegation turned off in the settings ("Subagents per run" 0): the
  answer says that delegation is off;
- a request that names no agents: answered as before, with no line.

Needs the static export (frontend/out), Playwright's Chromium and
PostgreSQL with pgvector, like the experience suite (AEHUB_BROWSER_SMOKE=1
makes them required).
"""

from __future__ import annotations

import json
from typing import Any

import desktop_harness as harness
from desktop_browser import launch_chromium

ASKED = "explicitly asked you to use subagents"
SUBAGENT_TASK = "Explain in one line why the sky is blue."
SUBAGENT_ANSWER = "Rayleigh scattering makes the sky blue."
DELEGATED_ANSWER = "Summary from the subagent: Rayleigh scattering."
ALONE_ANSWER = "Summary written alone: Rayleigh scattering."
NOT_USED = "I did not use subagents, although you asked for them"
TURNED_OFF = "I did not use subagents: delegation is turned off in the settings"


class AgentsModel(harness.FakeModelServer):
    """
    The worker delegates when told to and `delegate` is on; a subagent (its
    task arrives without the instruction) answers at once; the Critic
    accepts.
    """

    def __init__(self) -> None:
        super().__init__()
        self.delegate = True

    def answer(self, body: dict[str, Any]) -> dict[str, Any]:
        reply = super().answer(body)
        if body["model"] == harness.CRITIC:
            return reply
        messages = body["messages"]
        system = " ".join(str(item.get("content") or "") for item in messages if item.get("role") == "system")
        message: dict[str, Any] = {"role": "assistant", "content": None}
        if any(item.get("role") == "tool" for item in messages):
            message["content"] = DELEGATED_ANSWER
        elif ASKED in system and self.delegate:
            message["tool_calls"] = [
                {
                    "id": "call_delegate_1",
                    "type": "function",
                    "function": {"name": "delegate_task", "arguments": json.dumps({"task": SUBAGENT_TASK})},
                }
            ]
        elif ASKED in system:
            message["content"] = ALONE_ANSWER
        elif str(messages[-1].get("content") or "").rstrip().endswith(SUBAGENT_TASK):
            # The subagent's own task (recalled memories may come before it).
            message["content"] = SUBAGENT_ANSWER
        else:
            message["content"] = ALONE_ANSWER
        reply["choices"][0]["message"] = message
        return reply


@harness.requires_engine()
@harness.requires_browser()
def test_asked_for_agents_aurora_uses_them_or_says_why_not(tmp_path):
    from playwright.sync_api import expect, sync_playwright

    with AgentsModel() as model:
        engine = harness.Engine(tmp_path, model, harness.EXPORT)
        engine.start()
        try:
            with sync_playwright() as playwright:
                browser = launch_chromium(playwright)
                context = browser.new_context(viewport={"width": 1280, "height": 860})
                context.add_init_script(harness.AGENT_ON)
                page = context.new_page()
                try:
                    page.goto(engine.launch_url)
                    page.wait_for_url(f"{engine.origin}/control-plane**")

                    def put(path: str, body: dict[str, Any]) -> Any:
                        return context.request.put(f"{engine.origin}{path}", data=body).json()

                    harness.configure_models(put, lambda path: context.request.post(f"{engine.origin}{path}").json())
                    page.goto(f"{engine.origin}/")
                    command = page.get_by_role("textbox", name="Command")
                    expect(command).to_be_editable(timeout=30_000)
                    conversation = page.get_by_role("complementary", name="Conversation")
                    # What is on screen, not the screen reader's copy of the last answer.
                    on_screen = page.locator(":not([data-testid=answer-announcement])")

                    def line(text: str) -> Any:
                        return conversation.get_by_text(text).and_(on_screen)

                    def ask(text: str, answer: str) -> None:
                        before = line(answer).count()
                        command.fill(text)
                        page.get_by_role("button", name="SEND").click()
                        expect(line(answer)).to_have_count(before + 1, timeout=60_000)

                    # 1. Asked, and the model delegates: a subagent ran, no extra line.
                    seen = len(model.requests)
                    ask("Use agents to summarise why the sky is blue.", DELEGATED_ANSWER)
                    sent = model.requests[seen:]
                    first = next(request for request in sent if request["model"] != harness.CRITIC)
                    assert "delegate_task" in json.dumps(first.get("tools") or []), "the run may delegate"
                    assert ASKED in json.dumps(first["messages"]), "the worker is told to delegate"
                    assert any(
                        str(request["messages"][-1].get("content") or "").rstrip().endswith(SUBAGENT_TASK)
                        and ASKED not in json.dumps(request["messages"])
                        for request in sent
                    ), "a subagent ran, and it is not told to delegate again"
                    expect(line(NOT_USED)).to_have_count(0)

                    # 2. Asked, and the model works alone: the answer says so.
                    model.delegate = False
                    ask("Usa gli agenti per riassumere perché il cielo è blu.", ALONE_ANSWER)
                    expect(line(NOT_USED)).to_be_visible(timeout=30_000)
                    # Spoken (the voice is on), the paragraphs join with one full stop.
                    expect(line("Rayleigh scattering.. .")).to_have_count(0)
                    expect(line(f"Rayleigh scattering. {NOT_USED}")).to_be_visible()

                    # 3. Delegation off in the settings: the answer says why.
                    put("/api/settings", {"values": {"AEHUB_RUN_MAX_SUBAGENTS": "0"}})
                    seen = len(model.requests)
                    ask("Split the work between subagents: why is the sky blue?", ALONE_ANSWER)
                    expect(line(TURNED_OFF)).to_be_visible(timeout=30_000)
                    first = next(request for request in model.requests[seen:] if request["model"] != harness.CRITIC)
                    assert "delegate_task" not in json.dumps(first.get("tools") or []), "off is off"

                    # 4. No agents named: answered as before.
                    shown = line(TURNED_OFF).count() + line(NOT_USED).count()
                    seen = len(model.requests)
                    ask("Summarise why the sky is blue, briefly.", ALONE_ANSWER)
                    first = next(request for request in model.requests[seen:] if request["model"] != harness.CRITIC)
                    assert ASKED not in json.dumps(first["messages"])
                    harness.wait_for(lambda: not page.get_by_text("THINKING").count() or None, 30, "the answer to end")
                    after = line(TURNED_OFF).count() + line(NOT_USED).count()
                    assert after == shown, "a request without agents gets no line"
                finally:
                    context.close()
                    browser.close()
        finally:
            engine.close()

    harness.wait_for(lambda: not harness.pg_ctl_status(engine.data_dir) or None, 60, "Postgres to stop")
