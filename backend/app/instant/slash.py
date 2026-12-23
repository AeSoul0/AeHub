"""
@file backend/app/instant/slash.py
@description Slash commands (roadmap point 13, ADR-113): "/timer 10",
"/apri Spotify", "/volume su". Typed at the start of a command, they say
exactly what to do, so they never need a model to be understood.

Three kinds:
- **instant**: run at once through the instant commands' path (ADR-035:
  Tool Gateway, policy, audit), with no model, no Critic, no cost. They run
  with no model connected at all. When one cannot run (an unknown app, a
  computer control in a container, words it does not take) the answer says
  why and how it is used: it never falls to the engine, which may have no
  model.
- **model**: a short way to ask the engine ("/cerca", "/riassumi"); they
  need a model, and the menu says so.
  "/ferma" ("/stop") stops this conversation's running work, like the
  Stop button of each run (the old "/stop" only said it did).
- **interface**: done by the app itself ("/nuova", "/voce", "/aiuto"). The
  Nucleo runs them without sending anything; one that reaches the engine
  anyway (by voice, or from another client) is answered here.

Each command has an Italian and an English name; both work in either
language, and the answer follows the name used (the interface's language
when the two are the same word, like "/timer"). The commands themselves are
listed in app.commands.registry, read by app.commands.parser.
"""

from __future__ import annotations

import time
from typing import Any, Dict, Optional, Tuple

from app.commands.parser import Parsed, model_prompt, parse, sentence
from app.commands.registry import COMMANDS, Slash

REPLIES: Dict[str, Dict[str, str]] = {
    "it": {
        "unknown": "Non conosco il comando /{name}. Scrivi /aiuto per vedere quelli che ci sono.",
        "usage": "Si usa così: {usage}.",
        "no_words": "/{name} non vuole altre parole: scrivi solo /{name}.",
        "computer": "/{name} agisce sul computer, ma qui ÆHub non è sul tuo PC.",
        "not_found": "Non trovo un'app o una cartella chiamata «{args}».",
        "not_instant": "/{name} non si può fare subito qui: scrivilo senza la barra e lo chiedo al modello.",
        "app_only": "/{name} si usa dalla barra dei comandi dell'app.",
        "help": "Comandi: {names}. Quelli che usano il modello: {model}.",
        "stopped": "Fermo il lavoro in corso di questa conversazione ({count}).",
        "nothing_to_stop": "Niente da fermare: in questa conversazione non c'è lavoro in corso.",
        "apps": "App che posso aprire ({count}): {names}{more}. Scrivi apri e il nome.",
        "more_apps": " e altre {count}",
        "no_apps": "Nessuna app contiene «{args}».",
        "no_apps_at_all": "Non trovo app da aprire su questo computer.",
        "not_open": "Non vedo «{args}» aperta.",
    },
    "en": {
        "unknown": "I don't know the command /{name}. Type /help to see the ones there are.",
        "usage": "Use it like this: {usage}.",
        "no_words": "/{name} takes no other words: type just /{name}.",
        "computer": "/{name} acts on the computer, but here ÆHub is not on your PC.",
        "not_found": "I can't find an app or a folder called “{args}”.",
        "not_instant": "/{name} can't run at once here: type it without the slash and I'll ask the model.",
        "app_only": "/{name} works from the app's command bar.",
        "help": "Commands: {names}. The ones that use the model: {model}.",
        "stopped": "Stopping the work running in this conversation ({count}).",
        "nothing_to_stop": "Nothing to stop: no work is running in this conversation.",
        "apps": "Apps I can open ({count}): {names}{more}. Type open and the name.",
        "more_apps": " and {count} more",
        "no_apps": "No app contains “{args}”.",
        "no_apps_at_all": "I can't find apps to open on this computer.",
        "not_open": "I don't see “{args}” open.",
    },
}

# The usage line of each command that takes words, per language.
USAGE: Dict[str, Dict[str, str]] = {
    language: {command.id: command.usage[language] for command in COMMANDS if command.usage}
    for language in ("it", "en")
}


def _answer(text: str, tool: str, started: float, success: bool = False) -> Dict[str, Any]:
    """An answer in the instant commands' shape (ADR-035), made here with no tool run."""
    return {
        "text": text,
        "tool": tool,
        "arguments": {},
        "success": success,
        "audit_id": None,
        "ms": round((time.perf_counter() - started) * 1000),
    }


def _wrong_words(command: Slash, language: str) -> str:
    replies = REPLIES[language]
    name = command.name(language)
    if command.args == "none":
        return replies["no_words"].format(name=name)
    return replies["usage"].format(usage=USAGE[language].get(command.id, f"/{name}"))


def _stop(principal: Any, session_id: str, language: str, started: float) -> Dict[str, Any]:
    """Cancel this conversation's live runs of this principal, like each run's Stop."""
    from app.agent_engine.control import run_registry

    workspace = getattr(principal, "workspace_id", "") or ""
    owner = str(getattr(principal, "id", "") or "")
    runs = [
        live for live in run_registry.active(workspace) if live.session_id == session_id and live.principal_id == owner
    ]
    for live in runs:
        run_registry.cancel(live.run_id, reason=f"Stopped with /stop by {owner}.")
    if not runs:
        return _answer(REPLIES[language]["nothing_to_stop"], "slash_stop", started, success=True)
    return _answer(REPLIES[language]["stopped"].format(count=len(runs)), "slash_stop", started, success=True)


_FORCE_CLOSE = {
    "it": "Chiudi forzatamente l'app {app} con force_close_app: non risponde.",
    "en": "Force-close the app {app} with force_close_app: it does not answer.",
}
MAX_LISTED_APPS = 30


async def _apps(words: str, language: str) -> str:
    """The apps "/apri" can open: the owner's list and the installed ones, those that contain the words."""
    import asyncio

    from app.instant import installed_apps
    from app.instant.apps import configured_apps

    found = await asyncio.to_thread(installed_apps.installed)
    names = sorted({*configured_apps(), *(app.name for app in found)}, key=str.lower)
    wanted = installed_apps.spoken(words)
    names = [name for name in names if wanted in installed_apps.spoken(name)] if wanted else names
    replies = REPLIES[language]
    if not names:
        return replies["no_apps"].format(args=words) if wanted else replies["no_apps_at_all"]
    shown = ", ".join(names[:MAX_LISTED_APPS])
    more = replies["more_apps"].format(count=len(names) - MAX_LISTED_APPS) if len(names) > MAX_LISTED_APPS else ""
    return replies["apps"].format(count=len(names), names=shown, more=more)


def _help(language: str) -> str:
    names = ", ".join(f"/{command.name(language)}" for command in COMMANDS)
    model = ", ".join(f"/{command.name(language)}" for command in COMMANDS if command.kind == "model")
    return REPLIES[language]["help"].format(names=names, model=model)


CommandResult = Tuple[Optional[Dict[str, Any]], Optional[str]]


def _interface_or_model(parsed: Parsed, command: Slash, language: str, started: float) -> CommandResult:
    """Only model commands with valid arguments may produce a prompt here."""
    if command.kind == "interface":
        if command.id == "help":
            return _answer(_help(language), "slash_help", started, success=True), None
        message = REPLIES[language]["app_only"].format(name=parsed.name)
        return _answer(message, "slash_interface", started), None

    prompt = model_prompt(parsed, language)
    if prompt is None:
        return _answer(_wrong_words(command, language), "slash_usage", started), None
    return None, prompt


def _unmatched(parsed: Parsed, command: Slash, language: str, started: float) -> Dict[str, Any]:
    """Explain an unmatched explicit command without falling back to a model."""
    replies = REPLIES[language]
    if command.id == "open":
        return _answer(replies["not_found"].format(args=parsed.args), "slash_not_found", started)
    if command.id == "close":
        return _answer(replies["not_open"].format(args=parsed.args), "slash_not_open", started)
    if command.id in ("timer", "remind"):
        return _answer(_wrong_words(command, language), "slash_usage", started)
    return _answer(replies["not_instant"].format(name=parsed.name), "slash_not_instant", started)


async def _app_command(parsed: Parsed, command: Slash, language: str, started: float) -> Optional[CommandResult]:
    """Handle app listing and forced closure. A normal close continues to the instant runner."""
    from app.instant.apps import in_container

    if in_container():
        message = REPLIES[language]["computer"].format(name=parsed.name)
        return _answer(message, "slash_computer", started), None
    if command.id == "apps":
        return _answer(await _apps(parsed.args, language), "slash_apps", started, success=True), None

    words = parsed.args.split()
    if words[:1] != ["-f"]:
        return None
    # A forced close can lose unsaved work. The engine asks for approval.
    if not words[1:]:
        return _answer(_wrong_words(command, language), "slash_usage", started), None
    return None, _FORCE_CLOSE[language].format(app=" ".join(words[1:]))


async def run(parsed: Parsed, principal: Any, session_id: str, input_channel: str = "text") -> CommandResult:
    """
    (answer, None) when the command is done or refused here, with no model;
    (None, prompt) when it is a model command: the prompt goes to the engine.
    """
    from app.core.interface import interface_language
    from app.instant.apps import in_container
    from app.instant.runner import try_instant

    started = time.perf_counter()
    language = parsed.language or interface_language()
    replies = REPLIES[language]
    command = parsed.command
    if command is None:
        return _answer(replies["unknown"].format(name=parsed.name), "slash_unknown", started), None

    if command.kind in {"interface", "model"}:
        return _interface_or_model(parsed, command, language, started)

    if command.id == "stop":
        if parsed.args:
            return _answer(_wrong_words(command, language), "slash_usage", started), None
        return _stop(principal, session_id, language, started), None

    if command.id in {"apps", "close"}:
        result = await _app_command(parsed, command, language, started)
        if result is not None:
            return result

    said = sentence(parsed, language)
    if said is None:
        return _answer(_wrong_words(command, language), "slash_usage", started), None
    if command.where == "computer" and in_container():
        return _answer(replies["computer"].format(name=parsed.name), "slash_computer", started), None

    done = await try_instant(said, principal, session_id, input_channel, explicit=True)
    return done if done is not None else _unmatched(parsed, command, language, started), None


__all__ = ["COMMANDS", "REPLIES", "USAGE", "Parsed", "Slash", "model_prompt", "parse", "run", "sentence"]
