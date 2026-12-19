"""
@file tests/desktop/test_desktop_usage.py
@description The USAGE page (point 7 of the post-1.1.0 roadmap).

On the system the app is installed on (Windows and Linux), with the real
engine, real PostgreSQL and the static export in Chromium:

- through the API: after a real command, GET /api/runs/stats says what each
  model was asked (calls, tokens, cost, last use) with its provider from the
  routing; a model whose price was removed says so (`priced` false) instead
  of passing the estimate off as a price; a period out of range is refused;
  the time of the reading is there;
- in the page: the Nucleo's Limits menu opens USAGE; USAGE shows
  the limits card (no provider with a key: it says so) and the table, with
  "price unknown" where it applies, another period and Read again; SETTINGS
  no longer has the card and links to USAGE; the navigation has USAGE.

In Italian at 360 px and in English at 1280 px. The browser parts need the
static export (frontend/out) and Playwright's Chromium (AEHUB_BROWSER_SMOKE=1);
the engine needs PostgreSQL with pgvector, like the experience suite.
"""

from __future__ import annotations

import json
import re
from typing import Any, Dict, List

import desktop_harness as harness
import pytest
from desktop_browser import launch_page, screenshot


class TalkingModel(harness.FakeModelServer):
    """The worker answers in words at once; the Critic accepts."""

    def answer(self, body: Dict[str, Any]) -> Dict[str, Any]:
        reply = super().answer(body)
        if body["model"] != harness.CRITIC:
            reply["choices"][0]["message"] = {"role": "assistant", "content": "Apples are fruit."}
        return reply


def _only_the_worker_priced(put: Any) -> None:
    """The Critic's price removed: its cost becomes an estimate."""
    priced = put("/api/settings", {"values": {"AEHUB_MODEL_PRICES": json.dumps({harness.WORKER: {"input": 1.0, "output": 2.0}})}})
    assert "settings" in priced, priced


# 1. THROUGH THE API


@harness.requires_engine()
def test_the_stats_say_what_each_model_was_asked_and_never_pass_an_estimate_off_as_a_price(tmp_path):
    with TalkingModel() as model:
        engine = harness.Engine(tmp_path, model, harness.EXPORT)
        with harness.running_engine(engine), engine.client() as client:
            put = lambda path, body: client.put(path, json=body).json()  # noqa: E731 - a short adapter
            harness.configure_models(put, lambda path: client.post(path).json())

            # Nothing asked yet: no rows, and still the time of the reading.
            empty = client.get("/api/runs/stats").json()
            assert empty["usage_by_model"] == []
            assert empty["read_at"]

            asked = client.post("/api/orchestrator/ask", data={"text": "Tell me about apples."})
            assert asked.status_code == 200, asked.text
            _only_the_worker_priced(put)

            stats = client.get("/api/runs/stats", params={"days": 1}).json()
            rows = {row["model"]: row for row in stats["usage_by_model"]}
            assert set(rows) == {harness.WORKER, harness.CRITIC}, rows
            worker, critic = rows[harness.WORKER], rows[harness.CRITIC]
            assert worker["provider"] == "local" and critic["provider"] == "local"
            assert worker["calls"] >= 1 and critic["calls"] >= 1
            # The fake model reports 100 input and 120 total tokens a call.
            assert worker["total_tokens"] == 120 * worker["calls"]
            assert worker["input_tokens"] == 100 * worker["calls"]
            assert worker["priced"] is True and worker["cost"] > 0
            assert critic["priced"] is False
            assert worker["last_at"] and worker["last_at"] <= stats["read_at"]
            assert worker["plan"] is False

            for wrong in ("0", "367", "a week"):
                assert client.get("/api/runs/stats", params={"days": wrong}).status_code == 422

    harness.wait_for(lambda: not harness.pg_ctl_status(engine.data_dir) or None, 30, "Postgres to stop")


# 2. IN THE PAGE


TEXT = {
    "en": {
        "command": "Command",
        "title": "USAGE",
        "limits": "Limits per provider",
        "none": "No provider in use yet",
        "unknown": "price unknown",
        "period": "Period",
        "week": "last 7 days",
        "again": "Read again",
        "read": re.compile(r"^read at "),
        "moved": "is on USAGE",
        "chip": "Limits",
        "all": "All providers and usage \u2192",
    },
    "it": {
        "command": "Comando",
        "title": "UTILIZZO",
        "limits": "Limiti per provider",
        "none": "Nessun provider in uso",
        "unknown": "prezzo sconosciuto",
        "period": "Periodo",
        "week": "ultimi 7 giorni",
        "again": "Leggi di nuovo",
        "read": re.compile(r"^letto alle "),
        "moved": "è in UTILIZZO",
        "chip": "Limiti",
        "all": "Tutti i provider e l'utilizzo \u2192",
    },
}


@harness.requires_engine()
@harness.requires_browser()
@pytest.mark.parametrize(
    ("language", "size"), [("it", (360, 740)), ("en", (1280, 860))], ids=["italian-narrow", "english"]
)
def test_usage_opens_from_the_nucleo_and_shows_limits_and_use(tmp_path, language, size):
    from playwright.sync_api import expect, sync_playwright

    say = TEXT[language]
    with TalkingModel() as model:
        engine = harness.Engine(tmp_path, model, harness.EXPORT)

        with harness.running_engine(engine), sync_playwright() as playwright:
            errors: List[str] = []
            browser, context, page = launch_page(playwright, language, size, errors, init_script=harness.AGENT_ON)

            def put(path: str, body: Dict[str, Any]) -> Any:
                return context.request.put(f"{engine.origin}{path}", data=body).json()

            try:
                page.goto(engine.launch_url)
                page.wait_for_url(f"{engine.origin}/control-plane**")
                harness.configure_models(put, lambda path: context.request.post(f"{engine.origin}{path}").json())
                language_set = context.request.put(
                    f"{engine.origin}/api/settings", data={"values": {"AEHUB_UI_LANGUAGE": language}}
                )
                assert language_set.ok, language_set.text()

                page.goto(f"{engine.origin}/")
                expect(page.get_by_test_id("engine-state").locator("[data-state='live']")).to_have_count(1, timeout=30_000)
                command = page.get_by_role("textbox", name=say["command"])
                command.fill("Tell me about apples")
                command.press("Enter")
                expect(page.get_by_text("Apples are fruit.").first).to_be_visible(timeout=60_000)
                _only_the_worker_priced(put)

                # The last line of the Nucleo's Limits menu opens USAGE.
                page.get_by_text(say["chip"], exact=True).click()
                page.get_by_role("link", name=say["all"]).click()
                page.wait_for_url(f"{engine.origin}/control-plane/usage**")
                expect(page.get_by_role("heading", name=say["title"], exact=True)).to_be_visible(timeout=30_000)
                limits = page.get_by_role("region", name=say["limits"])
                expect(limits.get_by_text(say["none"])).to_be_visible(timeout=30_000)

                table = page.get_by_role("table")
                expect(table.get_by_role("cell", name=harness.WORKER, exact=True)).to_be_visible(timeout=30_000)
                critic = table.get_by_role("row").filter(has_text=harness.CRITIC)
                expect(critic.get_by_role("cell", name=say["unknown"])).to_be_visible()
                expect(page.get_by_text(say["read"])).to_be_visible()
                screenshot(page, f"usage-{language}-{size[0]}.png", full_page=True)

                with page.expect_response(lambda answer: "/api/runs/stats?days=7" in answer.url):
                    page.get_by_label(say["period"]).select_option("7")
                expect(page.get_by_role("heading", name=re.compile(say["week"]))).to_be_visible()
                with page.expect_response(lambda answer: "/api/runs/stats?days=7" in answer.url):
                    page.get_by_role("button", name=say["again"]).click()

                # SETTINGS links to USAGE instead of keeping the card.
                page.goto(f"{engine.origin}/control-plane/settings/")
                moved = page.get_by_role("link", name=re.compile(say["moved"]))
                expect(moved).to_be_visible(timeout=30_000)
                expect(page.get_by_role("region", name=say["limits"])).to_have_count(0)
                moved.click()
                page.wait_for_url(f"{engine.origin}/control-plane/usage**")
                expect(page.get_by_role("link", name=say["title"], exact=True)).to_have_attribute("aria-current", "page")
            finally:
                context.close()
                browser.close()

            assert errors == []

    harness.wait_for(lambda: not harness.pg_ctl_status(engine.data_dir) or None, 30, "Postgres to stop")
