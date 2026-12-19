"""
@file tests/desktop/test_desktop_prices.py
@description The providers' published prices from LiteLLM (point 8 of the post-1.1.0 roadmap).

On the system the app is installed on (Windows and Linux), with the real
engine, real PostgreSQL and the static export in Chromium; LiteLLM's table
is served by the test (AEHUB_PRICE_CATALOG_URL), never downloaded:

- the engine reads the table by itself at start, keeps it in its data
  folder and prices with it a model that has no price of the owner's;
  the owner's price wins; a model in neither says "price unknown" and is
  the only one SETTINGS warns about;
- Update now: offline, an error page, a cut table and a table of another
  shape keep the last good copy, and say so; the copy is still there after
  a restart, without the network;
- off: nothing is downloaded and Update now is not offered;
- in the page: SETTINGS → Prices shows the price in use and its source, the
  line about LiteLLM and Update now, in Italian at 360 px and in English at
  1280 px.
"""

from __future__ import annotations

import json
import re
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Dict, List

import desktop_harness as harness
import pytest
from desktop_browser import launch_page, screenshot


def _entry(provider: str, input_price: float, output_price: float) -> Dict[str, Any]:
    return {
        "litellm_provider": provider,
        "mode": "chat",
        "input_cost_per_token": input_price,
        "output_cost_per_token": output_price,
    }


def litellm_table() -> Dict[str, Any]:
    """LiteLLM's shape, small: enough chat models to be the table."""
    table = {f"gpt-filler-{index}": _entry("openai", 1e-06, 2e-06) for index in range(25)}
    table["gpt-5.5"] = _entry("openai", 5e-06, 3e-05)
    table["mistral/mistral-large-latest"] = _entry("mistral", 7e-07, 2.1e-06)
    return table


class TableServer:
    """LiteLLM's raw file, as the test chooses: the table, an error, garbage."""

    def __init__(self) -> None:
        self.body = json.dumps(litellm_table()).encode()
        self.status = 200
        self.requests = 0
        owner = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args: Any) -> None:
                pass

            def do_GET(self) -> None:  # noqa: N802 - http.server API
                owner.requests += 1
                self.send_response(owner.status)
                self.send_header("Content-Length", str(len(owner.body)))
                self.end_headers()
                self.wfile.write(owner.body)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.server.server_address[1]}/model_prices_and_context_window.json"

    def __enter__(self) -> "TableServer":
        self.thread.start()
        return self

    def __exit__(self, *exc: object) -> None:
        self.server.shutdown()
        self.server.server_close()


def _roles(put: Any) -> None:
    """A chain with a LiteLLM-priced model, a priced local one and an unpriced one."""
    roles = {
        "architect": [f"local:{harness.WORKER}", "openai:gpt-5.5", "local:desk-new"],
        "research": [f"local:{harness.WORKER}"],
        "fast_worker": [f"local:{harness.WORKER}"],
        "triage": [f"local:{harness.WORKER}"],
        "critic": [f"local:{harness.CRITIC}"],
    }
    answer = put("/api/settings", {"values": {"AEHUB_MODEL_ROLES": json.dumps(roles)}})
    assert "settings" in answer, answer


def _prices(view: Dict[str, Any]) -> Dict[str, Any]:
    return {entry["model"]: entry["price"] for entry in view["models"]}


def _missing(view: Dict[str, Any]) -> List[str]:
    issue = next((issue for issue in view["issues"] if issue["code"] == "price_missing"), None)
    return sorted(issue["params"]["models"].split(", ")) if issue else []


# 1. THE ENGINE


@harness.requires_engine()
def test_the_engine_reads_the_table_by_itself_and_a_bad_update_keeps_the_last_copy(tmp_path):
    with harness.FakeModelServer() as model, TableServer() as table:
        env = {"AEHUB_PRICE_UPDATES": "on", "AEHUB_PRICE_CATALOG_URL": table.url}
        engine = harness.Engine(tmp_path, model, harness.EXPORT, env=env)
        with harness.running_engine(engine), engine.client() as client:
            put = lambda path, body: client.put(path, json=body).json()  # noqa: E731 - a short adapter
            harness.configure_models(put, lambda path: client.post(path).json())
            _roles(put)

            # At start, without being asked.
            state = harness.wait_for(
                lambda: (answer := client.get("/api/settings/prices").json())["state"] == "ok" and answer or None,
                60,
                "the prices to be read at start",
            )
            assert state["models"] == 27 and state["source_url"] == table.url
            assert (engine.data_dir / "prices-litellm.json").is_file()

            view = client.get("/api/settings").json()
            prices = _prices(view)
            assert prices["gpt-5.5"] == {"input": 5.0, "output": 30.0, "source": "litellm"}
            assert prices[harness.WORKER]["source"] == "manual"
            assert prices["desk-new"] == {"input": None, "output": None, "source": None}
            assert _missing(view) == ["desk-new"]

            # The owner's price wins.
            put("/api/settings", {"values": {"AEHUB_MODEL_PRICES": json.dumps({harness.WORKER: {"input": 1, "output": 2}, harness.CRITIC: {"input": 0.5, "output": 1}, "gpt-5.5": {"input": 4, "output": 20}})}})
            assert _prices(client.get("/api/settings").json())["gpt-5.5"] == {"input": 4.0, "output": 20.0, "source": "manual"}

            # Bad updates: each says why, and the copy stays.
            before = (engine.data_dir / "prices-litellm.json").read_bytes()
            good = table.body
            for status, body, expected in (
                (503, b"<html>busy</html>", "offline"),
                (200, b"<html>not the table</html>", "unexpected"),
                (200, good[: len(good) // 2], "unexpected"),
                (200, json.dumps({"gpt-5.5": _entry("openai", 1e-06, 1e-06)}).encode(), "unexpected"),
            ):
                table.status, table.body = status, body
                answer = client.post("/api/settings/prices/refresh").json()
                assert answer["state"] == expected, (status, body[:40], answer)
                assert answer["models"] == 27
                assert (engine.data_dir / "prices-litellm.json").read_bytes() == before
            assert [path.name for path in engine.data_dir.glob("*prices-litellm*")] == ["prices-litellm.json"]
            asked = table.requests

        # After a restart, with the table gone: the copy still prices, and a
        # fresh copy is not downloaded again within the day.
        table.status, table.body = 404, b"gone"
        with harness.running_engine(engine), engine.client() as client:
            put = lambda path, body: client.put(path, json=body).json()  # noqa: E731
            put("/api/settings", {"values": {"AEHUB_MODEL_PRICES": ""}})
            assert _prices(client.get("/api/settings").json())["gpt-5.5"]["source"] == "litellm"
            assert client.get("/api/settings/prices").json()["state"] == "ok"
            assert table.requests == asked

            # Off: no download, nothing offered.
            put("/api/settings", {"values": {"AEHUB_PRICE_UPDATES": "off"}})
            off = client.post("/api/settings/prices/refresh").json()
            assert off["state"] == "off" and off["enabled"] is False
            assert table.requests == asked

    harness.wait_for(lambda: not harness.pg_ctl_status(engine.data_dir) or None, 30, "Postgres to stop")


# 2. IN THE PAGE


TEXT = {
    "en": {
        "in_use": "In use",
        "litellm": "$5 / $30 · LiteLLM",
        "unknown": "price unknown",
        "line": re.compile(r"Prices from LiteLLM: updated .+, 27 models"),
        "update": "Update now",
    },
    "it": {
        "in_use": "In uso",
        "litellm": "$5 / $30 · LiteLLM",
        "unknown": "prezzo sconosciuto",
        "line": re.compile(r"Prezzi da LiteLLM: aggiornati .+, 27 modelli"),
        "update": "Aggiorna ora",
    },
}


@harness.requires_engine()
@harness.requires_browser()
@pytest.mark.parametrize(
    ("language", "size"), [("it", (360, 740)), ("en", (1280, 860))], ids=["italian-narrow", "english"]
)
def test_settings_shows_the_price_in_use_and_where_it_comes_from(tmp_path, language, size):
    from playwright.sync_api import expect, sync_playwright

    say = TEXT[language]
    with harness.FakeModelServer() as model, TableServer() as table:
        engine = harness.Engine(tmp_path, model, harness.EXPORT, env={"AEHUB_PRICE_UPDATES": "on", "AEHUB_PRICE_CATALOG_URL": table.url})

        with harness.running_engine(engine), sync_playwright() as playwright:
            errors: List[str] = []
            browser, context, page = launch_page(playwright, language, size, errors)

            def put(path: str, body: Dict[str, Any]) -> Any:
                return context.request.put(f"{engine.origin}{path}", data=body).json()

            try:
                page.goto(engine.launch_url)
                page.wait_for_url(f"{engine.origin}/control-plane**")
                harness.configure_models(put, lambda path: context.request.post(f"{engine.origin}{path}").json())
                _roles(put)
                assert context.request.put(
                    f"{engine.origin}/api/settings", data={"values": {"AEHUB_UI_LANGUAGE": language}}
                ).ok
                harness.wait_for(
                    lambda: context.request.get(f"{engine.origin}/api/settings/prices").json()["state"] == "ok" or None,
                    60,
                    "the prices to be read at start",
                )

                page.goto(f"{engine.origin}/control-plane/settings/")
                expect(page.get_by_role("columnheader", name=say["in_use"])).to_be_visible(timeout=30_000)
                expect(page.get_by_role("cell", name=say["litellm"])).to_be_visible()
                expect(page.get_by_role("cell", name=say["unknown"])).to_be_visible()
                expect(page.get_by_text(say["line"])).to_be_visible()

                asked = table.requests
                with page.expect_response(lambda answer: "/api/settings/prices/refresh" in answer.url):
                    page.get_by_role("button", name=say["update"]).click()
                assert table.requests == asked + 1
                expect(page.get_by_text(say["line"])).to_be_visible()

                page.get_by_role("columnheader", name=say["in_use"]).scroll_into_view_if_needed()
                screenshot(page, f"prices-{language}-{size[0]}.png")
            finally:
                context.close()
                browser.close()

            assert errors == []

    harness.wait_for(lambda: not harness.pg_ctl_status(engine.data_dir) or None, 30, "Postgres to stop")
