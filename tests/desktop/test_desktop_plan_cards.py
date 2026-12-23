"""
@file tests/desktop/test_desktop_plan_cards.py
@description SETTINGS → AI subscriptions and AI service keys on the desktop
app: every plan card the same size, Disconnect on the plans that a
provider's program signs in to (Claude Code here, with a fake `claude`), and
the "set" / "missing" labels of the keys that fit their word.

The real engine on real PostgreSQL (a `.cmd` fake on Windows, as npm
installs Claude Code):

- Disconnect stops ÆHub from using the Claude plan: the roles skip it, a run
  moves to the next model without starting Claude Code, the choice survives a
  restart, and Claude Code itself stays signed in. Continue uses the plan
  again without a new sign-in; if Claude Code was signed out meanwhile,
  Continue starts its sign-in as before. Disconnecting twice is harmless.
- In a browser, English on a desktop window and Italian on a phone-sized
  one: side by side, the four cards have one height and their buttons sit
  at their foot (in one column each card fits its content, full width);
  each key's label holds its word, its dot is round, and it sits centred on
  its line; Disconnect takes two clicks, Continue brings the plan back.

Needs PostgreSQL with pgvector; the browser parts need the static export
(frontend/out) and Playwright's Chromium (AEHUB_BROWSER_SMOKE=1 makes them
required).
"""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any, Dict, List

import desktop_harness as harness
from desktop_browser import browser_page
from test_desktop_claude_code import calls_of, fake_claude, plan_env, set_state, state_of, use_plan

TEXT = {
    "en": {
        "plans": "AI subscriptions",
        "claude": "Claude plan (Claude Code)",
        "keys": "Keys",
        "disconnect": "Disconnect",
        "confirm": "Click again to disconnect",
        "paused": "ÆHub does not use this plan",
        "continue": "Continue with Claude",
        "using": "Using Claude plan · Claude Code 2.1.346",
    },
    "it": {
        "plans": "Abbonamenti AI",
        "claude": "Piano Claude (Claude Code)",
        "keys": "Chiavi",
        "disconnect": "Scollega",
        "confirm": "Clicca di nuovo per scollegare",
        "paused": "ÆHub non usa questo piano",
        "continue": "Continua con Claude",
        "using": "Piano Claude in uso · Claude Code 2.1.346",
    },
}


def wait_until(check: Any, seconds: float, what: str) -> Any:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        value = check()
        if value:
            return value
        time.sleep(0.2)
    raise AssertionError(f"timed out waiting for {what}")


# DISCONNECT IN ÆHUB ONLY: THE ROLES SKIP THE PLAN, CLAUDE CODE STAYS SIGNED IN


@harness.requires_engine()
def test_disconnecting_the_claude_plan(tmp_path):
    folder = tmp_path / "claude-code"
    program = fake_claude(folder, signed_in=True)

    with harness.FakeModelServer() as model:
        engine = harness.Engine(tmp_path / "app", model, harness.EXPORT, env=plan_env(program))
        with harness.running_engine(engine):
            with engine.client() as client:
                put = harness.onboard_client(client)
                status = client.get("/api/models/claude-code", params={"refresh": "true"}).json()
                assert status["disconnected"] is False and status["check"]["plan"] is True
                configured = use_plan(put)
                assert configured["providers"]["claude_code"] == {"key": True, "needs_key": False}

                # 1. Disconnect: twice is the same as once.
                for _ in range(2):
                    gone = client.delete("/api/models/claude-code")
                    assert gone.status_code == 200, gone.text
                    assert gone.json() == {"disconnected": True}
                status = client.get("/api/models/claude-code", params={"refresh": "true"}).json()
                assert status["disconnected"] is True
                assert status["check"]["plan"] is True, "Claude Code itself stays signed in"
                assert state_of(folder)["method"] == "claude.ai"
                providers = client.get("/api/settings").json()["providers"]
                assert providers["claude_code"]["key"] is False

                # 2. A run skips the plan without starting Claude Code.
                run = harness.approved_run(client)
                assert run["status"] == "completed", run
                assert calls_of(folder) == [], "Claude Code ran a turn while disconnected"
                assert any(body["model"] == harness.WORKER for body in model.requests), "the run moved on"

            # 3. The choice survives a restart of the engine.
            engine.close()
            engine.start()
            with engine.client() as client:
                status = client.get("/api/models/claude-code", params={"refresh": "true"}).json()
                assert status["disconnected"] is True
                assert client.get("/api/settings").json()["providers"]["claude_code"]["key"] is False

                # 4. Continue: still signed in, nothing to open, the plan is back.
                again = client.post("/api/models/claude-code/login", json={})
                assert again.status_code == 200, again.text
                assert again.json() == {"opened": False, "command": ""}
                assert "login_args" not in state_of(folder), "no new sign-in was needed"
                status = client.get("/api/models/claude-code").json()
                assert status["disconnected"] is False
                assert client.get("/api/settings").json()["providers"]["claude_code"]["key"] is True
                run = harness.approved_run(client)
                assert run["status"] == "completed", run
                assert calls_of(folder), "the plan answered again"

                # 5. Disconnected, then signed out of Claude Code elsewhere:
                # Continue starts Claude Code's own sign-in, as at first.
                assert client.delete("/api/models/claude-code").status_code == 200
                set_state(folder, method=None)
                started = client.post("/api/models/claude-code/login", json={}).json()
                assert started["opened"] is True and started["command"].endswith("auth login --claudeai")
                wait_until(lambda: state_of(folder).get("login_args"), 30, "Claude Code's sign-in")
                status = client.get("/api/models/claude-code", params={"refresh": "true"}).json()
                assert status["disconnected"] is False and status["check"]["plan"] is True


# THE CARDS ON SCREEN


def _card_boxes(page: Any, region: str) -> List[Dict[str, float]]:
    boxes: List[Dict[str, float]] = page.evaluate(
        """(name) => {
            const section = document.querySelector(`section[aria-label="${name}"]`);
            const cards = [...section.querySelectorAll(":scope > div > section")];
            return cards.map((card) => {
                const box = card.getBoundingClientRect();
                const rows = [...card.children].filter((child) => child.querySelector("button"));
                const last = rows[rows.length - 1].getBoundingClientRect();
                return { width: box.width, height: box.height, gap: box.bottom - last.bottom };
            });
        }""",
        region,
    )
    return boxes


def _same_size(boxes: List[Dict[str, float]]) -> None:
    heights = [box["height"] for box in boxes]
    assert max(heights) - min(heights) <= 1, heights
    gaps = [box["gap"] for box in boxes]
    assert max(gaps) - min(gaps) <= 1, gaps


def _shot(page: Any, locator: Any, path: Path) -> None:
    """Centred in the window, so the sticky navigation covers none of it."""
    locator.evaluate("(element) => element.scrollIntoView({ block: 'center' })")
    page.wait_for_timeout(100)
    locator.screenshot(path=str(path))


def _key_labels(page: Any, name: str) -> List[Dict[str, Any]]:
    labels: List[Dict[str, Any]] = page.evaluate(
        """(name) => {
            const list = document.querySelector(`ul[aria-label="${name}"]`);
            return [...list.querySelectorAll(":scope > li")].map((line) => {
                const badge = line.lastElementChild;
                const outer = line.getBoundingClientRect();
                const box = badge.getBoundingClientRect();
                const dot = getComputedStyle(badge, "::before");
                return {
                    text: badge.textContent,
                    fits: badge.scrollWidth <= badge.clientWidth + 0.5,
                    inside: box.left >= outer.left - 0.5 && box.right <= outer.right + 0.5,
                    offCentre: Math.abs((box.top + box.bottom) / 2 - (outer.top + outer.bottom) / 2),
                    height: box.height,
                    dot: [parseFloat(dot.width), parseFloat(dot.height)],
                };
            });
        }""",
        name,
    )
    return labels


@harness.requires_engine()
@harness.requires_browser()
@harness.window_sizes(tall=True)
def test_plan_cards_and_key_labels_on_screen(tmp_path, language, size):
    from playwright.sync_api import expect

    t = TEXT[language]
    folder = tmp_path / "claude-code"
    program = fake_claude(folder, signed_in=True)
    shots = Path(tmp_path)

    with harness.FakeModelServer() as model:
        engine = harness.Engine(tmp_path / "app", model, harness.EXPORT, env=plan_env(program))
        with harness.running_engine(engine):
            with browser_page(language, size, init_script=harness.AGENT_ON) as (_, page):
                put = harness.onboard_page(page, engine)
                put("/api/settings", {"values": {"AEHUB_UI_LANGUAGE": language}})
                page.goto(f"{engine.origin}/control-plane/settings")
                card = page.get_by_role("region", name=t["claude"])
                expect(card.get_by_text(t["using"])).to_be_visible(timeout=30_000)
                expect(card.get_by_role("button", name=t["disconnect"])).to_be_visible()

                # Side by side, every card has one height and the buttons sit at its foot.
                side_by_side = size[0] > 760
                boxes = _card_boxes(page, t["plans"])
                assert len(boxes) == 4, boxes
                if side_by_side:
                    _same_size(boxes)
                else:
                    widths = [box["width"] for box in boxes]
                    assert max(widths) - min(widths) <= 1, widths
                _shot(page, page.get_by_role("region", name=t["plans"]), shots / f"plans-{language}.png")

                # Each key's label holds its word, centred, with a round dot.
                _shot(page, page.get_by_role("list", name=t["keys"]), shots / f"keys-{language}.png")
                labels = _key_labels(page, t["keys"])
                assert labels, "the keys are listed"
                for label in labels:
                    assert label["fits"], label
                    assert label["inside"], label
                    assert label["offCentre"] <= 1.5, label
                    assert label["height"] < 30, label
                    assert label["dot"] == [5, 5], label
                assert len({round(label["height"]) for label in labels}) == 1, labels

                # Disconnect takes two clicks; the card says the program stays signed in.
                card.get_by_role("button", name=t["disconnect"]).click()
                card.get_by_role("button", name=t["confirm"]).click()
                expect(card.get_by_text(t["paused"])).to_be_visible(timeout=30_000)
                expect(card.get_by_role("button", name=t["disconnect"])).to_have_count(0)
                assert state_of(folder)["method"] == "claude.ai"
                if side_by_side:
                    _same_size(_card_boxes(page, t["plans"]))
                _shot(page, card, shots / f"disconnected-{language}.png")

                # Continue: the plan is back without a sign-in.
                card.get_by_role("button", name=t["continue"]).click()
                expect(card.get_by_text(t["using"])).to_be_visible(timeout=30_000)
                assert "login_args" not in state_of(folder)
                width = page.evaluate("() => document.documentElement.scrollWidth")
                assert width <= size[0], width
