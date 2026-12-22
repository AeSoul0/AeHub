"""
@file tests/unit/test_backend_messages.py
@description Z2: the messages the backend shows to the user follow the
language of the interface.

The backend writes its messages in English: logs, the database and the
model read them so. They are translated where they leave for the user
(app.core.messages): HTTP errors, a run's stop reason and errors, the
failures of a command in the Nucleo.

The scan below finds, in the backend's source, every message that can reach
the user: the detail of an HTTP error, the message of the errors the API
passes on as they are, a run's stop reasons, the answers of the settings
checks. Each one must have its Italian version, with the same values in it.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional, Tuple

import pytest
from fastapi import HTTPException

from app.core import messages
from app.core.messages import translate, translate_detail
from app.core.messages_it import ITALIAN

APP = Path(__file__).resolve().parents[2] / "backend" / "app"

# The errors whose message the API or the run's history shows as it is.
USER_FACING_ERRORS = {
    "ApprovalClosedError",
    "ApprovalRequiredError",
    "AppConfigError",
    "AudioTooLarge",
    "BackupError",
    "BudgetExceededError",
    "CatalogUnavailable",
    "DeviceConfigError",
    "DraftError",
    "GoogleError",
    "HubError",
    "GoogleNotConnected",
    "GuardrailException",
    "KeyStoreUnavailable",
    "ManualError",
    "MqttError",
    "MqttNotConfigured",
    "RoutingConfigError",
    "RunCancelledError",
    "RunLimitExceededError",
    "SkillFetchError",
    "SkillFormatError",
    "SystemCommandError",
    "TaskTimeoutError",
    "TrashError",
    "UnknownDevice",
    "VoiceDownloadError",
    "VoiceUnavailable",
    "WakeModelUnavailable",
}
# Plain errors, in the modules whose ValueError or similar the API shows.
PLAIN_ERRORS = {"ValueError", "FileExistsError", "RuntimeError", "LookupError"}
PLAIN_ERROR_MODULES = (
    "llm_config/pricing.py",
    "documents/",
    "files/",
    "google/",
    "home/",
    "instant/apps.py",
    "memory/store.py",
    "skills/",
    "system/",
    "voice/",
)
# Errors only the start of ÆHub raises, written to the log, never to a page.
NOT_SHOWN = ("skills/registry.py",)
# Where a run's stop reason, a tool's error or the failure of a command is
# written: `reason=`, `error=`, or {"error": ...} / {"detail": ...} in an event.
REASON_MODULES = (
    "agent_engine/",
    "contracts/",
    "core/guardrails.py",
    "llm_config/",
    "runtime/",
    "api/runs.py",
    "api/approvals.py",
    "api/home.py",
    "agents/orchestrator.py",
    "agents/command/",
)
REASON_NAMES = {"reason", "error"}
# A value in a message: an f-string field becomes its expression between these.
VALUE = "\x00"
_FIELD = re.compile("\x00([^\x00]*)\x00")


def _template(node: ast.AST) -> List[str]:
    """The message(s) a node writes, its f-string fields as VALUE."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return [node.value]
    if isinstance(node, ast.JoinedStr):
        parts = []
        for value in node.values:
            parts.append(
                value.value if isinstance(value, ast.Constant) else f"{VALUE}{ast.unparse(value.value)}{VALUE}"
            )
        return ["".join(parts)]
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        left, right = _template(node.left), _template(node.right)
        return [a + b for a in left for b in right] if left and right else []
    if isinstance(node, ast.IfExp):
        return _template(node.body) + _template(node.orelse)
    if isinstance(node, ast.BoolOp):
        return [text for value in node.values for text in _template(value)]
    if isinstance(node, ast.Call) and _name(node.func) == "translate" and node.args:
        return _template(node.args[0])
    if isinstance(node, ast.Call) and _name(node.func) == "failure_detail" and node.args:
        # failure_detail(prefix, exc): "<prefix>: <reason>", the reason being
        # the exception's text or INTERNAL (app/core/public_errors.py, ADR-058).
        from app.core.public_errors import INTERNAL

        return [f"{text}: {VALUE}exc{VALUE}" for text in _template(node.args[0])] + [INTERNAL]
    if isinstance(node, ast.Dict):
        # {"message": ..., "errors": ...}: the messages in it.
        return [text for value in node.values for text in _template(value)]
    return []


def _name(func: ast.AST) -> str:
    return ast.unparse(func).rsplit(".", 1)[-1]


def _in(relative: str, places: Tuple[str, ...]) -> bool:
    return any(relative.startswith(place) for place in places)


def user_messages() -> Iterator[Tuple[str, str]]:
    """(where, message) for every message of the backend that reaches the user."""
    for path in [*sorted(APP.rglob("*.py")), APP.parent / "main.py"]:
        relative = path.relative_to(APP).as_posix() if path.is_relative_to(APP) else path.name
        if relative.startswith("desktop/"):
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        constants = {
            target.id: stmt.value
            for stmt in tree.body
            if isinstance(stmt, ast.Assign)
            for target in stmt.targets
            if isinstance(target, ast.Name) and target.id.isupper()
        }
        for node in ast.walk(tree):
            # Settings validators return their error text directly to the form.
            if (
                relative == "core/settings_validation.py"
                and isinstance(node, ast.FunctionDef)
                and node.name.startswith("_check_")
            ):
                for inner in ast.walk(node):
                    if isinstance(inner, ast.Return) and inner.value is not None:
                        for text in _template(inner.value):
                            yield f"{relative}:{inner.lineno}", text
            if _in(relative, REASON_MODULES):
                # error = "...", reason = x or "...", def stop_all(reason="...").
                if isinstance(node, ast.Assign) and any(
                    isinstance(target, ast.Name) and target.id in REASON_NAMES for target in node.targets
                ):
                    for text in _template(node.value):
                        yield f"{relative}:{node.lineno}", text
                if isinstance(node, ast.arguments):
                    named = node.args[len(node.args) - len(node.defaults) :]
                    for argument, default in zip(
                        named + node.kwonlyargs, node.defaults + node.kw_defaults, strict=True
                    ):
                        if argument.arg in REASON_NAMES and default is not None:
                            for text in _template(default):
                                yield f"{relative}:{default.lineno}", text
            if isinstance(node, ast.Dict) and _in(relative, REASON_MODULES):
                # The payload of an event: {"error": ...} or {"detail": ...}.
                for key, value in zip(node.keys, node.values, strict=True):
                    if isinstance(key, ast.Constant) and key.value in ("error", "detail"):
                        for text in _template(value):
                            yield f"{relative}:{node.lineno}", text
            if not isinstance(node, ast.Call):
                continue
            name = _name(node.func)
            found: List[str] = []
            if name == "HTTPException":
                for keyword in node.keywords:
                    if keyword.arg == "detail":
                        found += _template(keyword.value)
            elif name == "require_admin" and len(node.args) == 2:
                detail = node.args[1]
                found += _template(constants.get(detail.id, detail) if isinstance(detail, ast.Name) else detail)
            elif name == "sign_in" and relative.startswith("api/"):
                # The CLI login routes pass the 403 and 404 details to plan_login.
                for keyword in node.keywords:
                    if keyword.arg in {"forbidden", "missing"}:
                        found += _template(keyword.value)
            elif name == "JSONResponse":
                # The errors the middleware answers with, before any route.
                for keyword in node.keywords:
                    if keyword.arg == "content" and isinstance(keyword.value, ast.Dict):
                        for key, value in zip(keyword.value.keys, keyword.value.values, strict=True):
                            if isinstance(key, ast.Constant) and key.value == "detail":
                                found += _template(value)
            elif node.args and (
                name in USER_FACING_ERRORS
                or (name in PLAIN_ERRORS and _in(relative, PLAIN_ERROR_MODULES) and not _in(relative, NOT_SHOWN))
            ):
                found += _template(node.args[0])
            if _in(relative, REASON_MODULES):
                for keyword in node.keywords:
                    # The Settings card translates this API code into display text.
                    if (
                        relative == "llm_config/provider_limits.py"
                        and name == "ProviderLimit"
                        and keyword.arg == "reason"
                    ):
                        continue
                    if keyword.arg in REASON_NAMES:
                        found += _template(keyword.value)
                if name == "_audit_and_fail" and len(node.args) > 1:
                    found += _template(node.args[1])
            for text in found:
                yield f"{relative}:{node.lineno}", text


def _example(template: str) -> Tuple[str, List[str]]:
    """The message with sample values (one per expression), and the values."""
    samples: Dict[str, str] = {}

    def value(match: re.Match) -> str:
        return samples.setdefault(match.group(1), f"«v{len(samples) + 1}»")

    return _FIELD.sub(value, template), list(dict.fromkeys(samples.values()))


def _shown(template: str) -> str:
    return _FIELD.sub("{…}", template)


# EVERY MESSAGE HAS ITS ITALIAN VERSION


def test_the_scan_finds_the_messages():
    found = {_shown(text) for _, text in user_messages()}
    assert "Only an admin can change settings." in found
    assert "Only the owner can see the trash." in found
    assert "Only the owner can sign Claude Code in." in found
    assert "The Antigravity CLI is not installed." in found
    assert "Vibe is not installed." in found
    assert "Skill not found." in found
    assert "The voice failed: {…}" in found
    assert "Enter a number between 0 and 1." in found
    assert "Enter a whole number." in found
    assert "Role routing is not valid JSON." in found
    assert "Stopped by the global kill switch ({…})." in found
    assert len(found) > 150


def test_every_message_has_its_italian_version():
    missing: List[str] = []
    for where, template in user_messages():
        text, values = _example(template)
        italian = translate(text, "it")
        if italian == text or any(value not in italian for value in values):
            missing.append(f"{where}: {_shown(template)!r}")
    assert not missing, "No Italian version:\n" + "\n".join(sorted(set(missing)))


def test_the_catalog_has_no_message_the_backend_no_longer_writes():
    found = [_example(template)[0] for _, template in user_messages()]
    unused = [english for english in ITALIAN if not any(messages.matches(english, text) for text in found)]
    assert not unused, "Not written by the backend any more:\n" + "\n".join(unused)


def test_both_versions_have_the_same_values():
    for english, italian in ITALIAN.items():
        assert sorted(messages.fields(english)) == sorted(messages.fields(italian)), english


# THE TRANSLATION


def test_english_stays_english():
    assert translate("Skill not found.", "en") == "Skill not found."


def test_a_message_and_its_values():
    assert translate("Skill not found.", "it") == "Skill non trovata."
    assert translate("Stopped by the global kill switch (owner).", "it") == "Fermata da FERMA TUTTO (owner)."
    # A value that is itself a message is translated too.
    assert (
        translate("The voice failed: ELEVENLABS_API_KEY is not set.", "it")
        == "La voce non ha funzionato: ELEVENLABS_API_KEY non è impostata."
    )


def test_an_unknown_message_stays_as_it_is():
    assert translate("Something only a library says.", "it") == "Something only a library says."
    assert translate("", "it") == ""


def test_the_detail_of_an_error():
    assert translate_detail({"message": "Settings not saved.", "errors": {"X": "Enter a number."}}, "it") == {
        "message": "Impostazioni non salvate.",
        "errors": {"X": "Inserisci un numero."},
    }
    assert translate_detail(["Skill not found."], "it") == ["Skill non trovata."]
    assert translate_detail(42, "it") == 42


def test_the_language_of_the_interface_is_the_default(monkeypatch):
    from app.core import interface

    monkeypatch.setattr(interface, "interface_language", lambda: "it")
    assert translate("Skill not found.") == "Skill non trovata."


# WHERE THE MESSAGES LEAVE


@pytest.fixture
def italian(monkeypatch):
    from app.core import interface

    monkeypatch.setattr(interface, "interface_language", lambda: "it")


def test_an_http_error_is_translated(italian):
    from fastapi.testclient import TestClient

    from main import app

    @app.get("/__test_message")
    async def fails() -> None:
        raise HTTPException(status_code=404, detail="Skill not found.")

    try:
        response = TestClient(app).get("/__test_message", headers={"Host": "testserver"})
    finally:
        app.router.routes = [route for route in app.router.routes if getattr(route, "path", "") != "/__test_message"]
    assert response.status_code == 404
    assert response.json() == {"detail": "Skill non trovata."}


def test_a_stopped_command_says_why_in_the_chosen_language(italian):
    from app.agents.orchestrator import _stopped_note

    note: Optional[str] = _stopped_note(
        {"status": "BUDGET_EXCEEDED", "reason": "Monthly budget exhausted: 30.1000 USD of 30 USD."}
    )
    assert note == "Comando fermato: budget raggiunto (Budget mensile esaurito: 30.1000 USD su 30 USD)."


async def test_a_failed_command_reaches_the_nucleo_in_the_chosen_language(italian, monkeypatch):
    from app.agents.command import live

    published: List[tuple] = []

    async def publish(session_id: str, event_type: str, data: Any, workspace_id: str = "") -> None:
        published.append((event_type, data))

    monkeypatch.setattr(live.event_bus, "publish", publish)
    await live._publish_outcome((), {"session_id": "s"}, "answer.failed", {"detail": "The command was cancelled."})
    assert published == [("answer.failed", {"detail": "Il comando è stato annullato."})]


def test_the_error_of_a_tool_call_is_read_in_the_chosen_language(italian):
    from types import SimpleNamespace

    from app.api.audit import audit_entry

    row = SimpleNamespace(
        id=1,
        timestamp=None,
        session_id="s",
        run_id="r",
        tool_call_id="c",
        principal_id="p",
        tool_name="home_set_light",
        risk="high",
        decision="DENY",
        success=False,
        duration=0.0,
        error="Tool approval was denied.",
        execution_result=None,
    )
    assert audit_entry(row)["error"] == "L'approvazione dello strumento è stata negata."


def test_an_error_inside_a_configuration_issue_is_translated(italian):
    from app.core.settings_service import ConfigIssue

    issue = ConfigIssue("home_devices_invalid", "warning", "x", params={"error": "Unknown device."})
    assert issue.to_dict()["params"] == {"error": "Dispositivo sconosciuto."}
