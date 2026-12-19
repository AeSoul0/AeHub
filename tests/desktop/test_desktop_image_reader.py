"""
@file tests/desktop/test_desktop_image_reader.py
@description An image for a model that cannot read it (point 4b of the post-1.1.0 roadmap).

On the system the app is installed on (Windows and Linux), with the real
engine, real PostgreSQL and a Mistral server played by the test (its model
list says which model reads images, as Mistral's does with
`capabilities.vision`):

- the route the Nucleo asks names the role and the model that would answer,
  and whether it reads images: no, yes, or unknown for a model no provider
  describes;
- a run with an image on a model that cannot read it gives the model the
  image's name, not the image, so the request is not refused; on a model
  that reads images the image goes as an image;
- in the page (the static export in Chromium), Italian at 360 px and
  English at 1280 px: an image attached for a model that cannot read it
  shows the warning, naming the model; a document does not; a model that
  reads images makes it go away.

The engine needs PostgreSQL with pgvector, like the experience suite; the
browser part needs the static export and Playwright's Chromium
(AEHUB_BROWSER_SMOKE=1).
"""

from __future__ import annotations

import base64
import json
from pathlib import Path
from typing import Any, Dict, List

import desktop_harness as harness
import pytest
from desktop_browser import launch_page, screenshot

PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jRroAAAAASUVORK5CYII=")
BLIND = "mistral-text-only"
SEES = "mistral-vision"
ANSWER = "I looked at what you sent."

WARNING = {
    "it": f"Questo messaggio va a mistral:{BLIND}, che non legge le immagini: ne riceve solo il nome.",
    "en": f"This message goes to mistral:{BLIND}, which cannot read images: it gets only their names.",
}


class MistralServer(harness.FakeModelServer):
    """Mistral's chat answers in words; its model list says who reads images."""

    def __init__(self) -> None:
        super().__init__()
        chat = {"completion_chat": True, "function_calling": True}
        self.models = [
            {"id": BLIND, "capabilities": {**chat, "vision": False}},
            {"id": SEES, "capabilities": {**chat, "vision": True}},
        ]

    def answer(self, body: Dict[str, Any]) -> Dict[str, Any]:
        reply = super().answer(body)
        if body["model"] != harness.CRITIC:
            reply["choices"][0]["message"] = {"role": "assistant", "content": ANSWER}
        return reply

    def worker_requests(self, model: str) -> List[str]:
        return [json.dumps(body["messages"]) for body in list(self.requests) if body["model"] == model]


def _roles(first: str) -> Dict[str, Any]:
    """Every implementer on `first`; the Critic stays on the local model."""
    roles = {role: [first, f"local:{harness.WORKER}"] for role in ("architect", "research", "fast_worker", "triage")}
    roles["critic"] = [f"local:{harness.CRITIC}"]
    return {"values": {"AEHUB_MODEL_ROLES": json.dumps(roles)}}


def _engine(tmp_path: Path, model: MistralServer) -> harness.Engine:
    return harness.Engine(
        tmp_path / "app",
        model,
        harness.EXPORT,
        env={"MISTRAL_API_KEY": "mistral-test-key", "MISTRAL_BASE_URL": model.base_url.removesuffix("/v1")},
    )


# 1. THE ROUTE, AND WHAT THE MODEL GETS


@harness.requires_engine()
def test_the_route_and_an_image_named_for_a_model_that_cannot_read_it(tmp_path):
    with MistralServer() as model:
        engine = _engine(tmp_path, model)
        with harness.running_engine(engine), engine.client() as client:
            harness.configure_models(lambda path, body: client.put(path, json=body).json(), lambda path: client.post(path).json())

            def route(text: str = "what is in this picture?", role: str = "") -> Dict[str, Any]:
                answer = client.post("/api/orchestrator/route", json={"text": text, "role": role})
                assert answer.status_code == 200, answer.text
                return dict(answer.json())

            # Every model local: nobody says whether it reads images.
            assert route()["images"] is None

            assert client.put("/api/settings", json=_roles(f"mistral:{BLIND}")).status_code == 200
            assert route() == {"role": "triage", "model": f"mistral:{BLIND}", "images": False}
            assert route(role="architect")["role"] == "architect"
            assert client.post("/api/orchestrator/route", json={"text": "x", "role": "pirate"}).status_code == 422

            # A run with an image: the model that cannot read it gets the name.
            asked = client.post(
                "/api/orchestrator/ask",
                data={"text": "What is in this picture?"},
                files=[("attachments", ("holiday.png", PNG, "image/png"))],
            )
            assert asked.status_code == 200, asked.text
            assert ANSWER in json.dumps(asked.json())
            sent = model.worker_requests(BLIND)
            assert sent, "the model was never asked"
            assert "holiday.png" in sent[-1] and "cannot read images" in sent[-1]
            assert "image_url" not in sent[-1] and base64.b64encode(PNG).decode() not in sent[-1]

            # A model that reads images gets the image.
            assert client.put("/api/settings", json=_roles(f"mistral:{SEES}")).status_code == 200
            assert route()["images"] is True
            asked = client.post(
                "/api/orchestrator/ask",
                data={"text": "And now?"},
                files=[("attachments", ("holiday.png", PNG, "image/png"))],
            )
            assert asked.status_code == 200, asked.text
            assert "image_url" in model.worker_requests(SEES)[-1]
            assert "mistral-test-key" not in engine.log.read_text(encoding="utf-8", errors="replace")

    harness.wait_for(lambda: not harness.pg_ctl_status(engine.data_dir) or None, 30, "Postgres to stop")


# 2. THE WARNING IN THE PAGE


@harness.requires_engine()
@harness.requires_browser()
@pytest.mark.parametrize(
    ("language", "size"), [("it", (360, 740)), ("en", (1280, 860))], ids=["italian-narrow", "english"]
)
def test_the_nucleo_warns_before_an_image_goes_to_a_model_that_cannot_read_it(tmp_path, language, size):
    from playwright.sync_api import expect, sync_playwright

    image = tmp_path / "holiday.png"
    image.write_bytes(PNG)
    notes = tmp_path / "notes.txt"
    notes.write_text("Some notes.", encoding="utf-8")

    with MistralServer() as model:
        engine = _engine(tmp_path, model)
        with harness.running_engine(engine), sync_playwright() as playwright:
            errors: List[str] = []
            browser, context, page = launch_page(playwright, language, size, errors, init_script=harness.AGENT_ON, set_language=False)

            def put(path: str, body: Dict[str, Any]) -> Any:
                return context.request.put(f"{engine.origin}{path}", data=body).json()

            try:
                page.goto(engine.launch_url)
                page.wait_for_url(f"{engine.origin}/control-plane**")
                harness.configure_models(put, lambda path: context.request.post(f"{engine.origin}{path}").json())
                put("/api/settings", {"values": {"AEHUB_UI_LANGUAGE": language}})
                put("/api/settings", _roles(f"mistral:{BLIND}"))

                page.goto(f"{engine.origin}/")
                command = page.get_by_role("textbox", name="Comando" if language == "it" else "Command")
                expect(command).to_be_editable(timeout=30_000)
                warning = page.get_by_text(WARNING[language])

                # A document: every model reads its text, no warning.
                page.locator("input[type=file]").set_input_files(str(notes))
                expect(page.get_by_text("notes.txt")).to_be_visible(timeout=10_000)
                page.wait_for_timeout(1_000)
                expect(warning).to_have_count(0)

                # An image: the warning names the model.
                page.locator("input[type=file]").set_input_files(str(image))
                expect(warning).to_be_visible(timeout=10_000)
                command.fill("What is in this picture?")
                expect(warning).to_be_visible()
                # The warning fits the window.
                width = page.evaluate("() => document.documentElement.scrollWidth")
                assert width <= size[0], width
                screenshot(page, f"image-warning-{language}-{size[0]}.png")

                # A model that reads images: the warning goes once the text changes.
                put("/api/settings", _roles(f"mistral:{SEES}"))
                command.fill("What is in this picture, please?")
                expect(warning).to_have_count(0, timeout=10_000)
            finally:
                context.close()
                browser.close()

            assert errors == []

    harness.wait_for(lambda: not harness.pg_ctl_status(engine.data_dir) or None, 30, "Postgres to stop")
