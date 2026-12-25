"""
@file tests/desktop/test_desktop_setup_model_key.py
@description The first start's "a model key is missing" warning, in the
desktop app on the system it runs on (the real engine with its own Postgres
and a real Chromium on the static export), where it went wrong:

- with local models (Ollama, as in a codespace with no key) the agent
  starts, so the page no longer says it cannot;
- the warning follows the providers the roles use, not the OpenAI and
  OpenRouter keys alone: the default roles with no key warn, the roles
  moved to a provider with no key (Groq here) warn again;
- what the page says matches the engine's own check (`provider_key_missing`);
- no grey browser dialog, no page error, nothing wider than the window.
"""

from __future__ import annotations

import json
from typing import Any, Dict

import desktop_harness as harness
from desktop_browser import browser_page

WARNING = {
    "it": "Manca ancora una chiave di un provider di modelli",
    "en": "A key of a model provider is still missing",
}
TITLE = {"it": "PRIMO AVVIO", "en": "FIRST START"}

LOCAL_ROLES = {role: [f"local:{harness.WORKER}"] for role in ("architect", "research", "fast_worker", "triage")}
LOCAL_ROLES["critic"] = [f"local:{harness.CRITIC}"]
GROQ_ROLES = {**LOCAL_ROLES, "triage": ["groq:llama-3.3-70b-versatile"]}


def _key_missing(view: Dict[str, Any]) -> bool:
    return any(issue["code"] == "provider_key_missing" for issue in view["issues"])


@harness.requires_engine()
@harness.requires_browser()
@harness.window_sizes(tall=True)
def test_the_key_warning_follows_the_models_the_roles_use(tmp_path, language, size):
    from playwright.sync_api import expect

    with harness.FakeModelServer() as model:
        engine = harness.Engine(tmp_path, model, harness.EXPORT)
        with harness.running_engine(engine):
            with browser_page(language, size, check_dialogs=True) as (context, page):
                request = context.request

                def settings(values: Dict[str, str]) -> Dict[str, Any]:
                    response = request.put(f"{engine.origin}/api/settings", data={"values": values})
                    assert response.ok, response.text()
                    view: Dict[str, Any] = response.json()
                    return view

                def open_setup() -> Any:
                    page.goto(f"{engine.origin}/control-plane/setup")
                    expect(page.get_by_text(TITLE[language], exact=True)).to_be_visible(timeout=30_000)
                    return page.get_by_text(WARNING[language])

                page.goto(engine.launch_url)
                page.wait_for_url(f"{engine.origin}/control-plane**")
                harness.set_language(context, engine, language)

                # A fresh install: the default roles use OpenAI, and no key is set.
                fresh = request.get(f"{engine.origin}/api/settings").json()
                assert _key_missing(fresh), fresh["issues"]
                expect(open_setup()).to_be_visible()

                # Local models, as a codespace with Ollama sets them: no key is
                # needed, the engine is ready and the page says nothing.
                local = settings(
                    {"AEHUB_MODEL_ROLES": json.dumps(LOCAL_ROLES), "AEHUB_CHECKER_MODEL": f"local:{harness.CRITIC}"}
                )
                assert not _key_missing(local), local["issues"]
                assert not any(
                    secret["configured"]
                    for secret in local["secrets"]
                    if secret["name"] in ("OPENAI_API_KEY", "OPENROUTER_API_KEY")
                )
                warning = open_setup()
                expect(warning).to_have_count(0)
                overflow = page.evaluate("() => document.documentElement.scrollWidth - innerWidth")
                assert overflow <= 0, f"{overflow} px wider than the window"

                # One role on a provider with no key (Groq): the warning is back.
                groq = settings({"AEHUB_MODEL_ROLES": json.dumps(GROQ_ROLES)})
                assert _key_missing(groq), groq["issues"]
                expect(open_setup()).to_be_visible()
