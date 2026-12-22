"""
@file tests/desktop/test_desktop_terminal_commands.py
@description PR 3 of the architecture plan: Aurora's base commands read like
a simplified terminal, from one registry (app.commands), on the system the
app runs on (Windows and Fedora).

Where that goes wrong:

- a command typed with no slash ("timer 10", "volume giù") read as a
  sentence and sent to the model, or answered in the wrong language;
- a bare word that is also a command name ("indietro", "ferma", "blocca",
  "cerca il meteo") run at once: only an instant command followed by its
  words is read without the slash;
- a path typed on Windows ("C:\\Users\\Renée", "\\\\NAS\\musica") or Fedora
  ("/home/renée/Scaricati", "~/Musica") read as a command;
- a natural variation of a control ("alza un po' il volume") missed now
  that no embeddings recognize it, or a near miss guessed: an ambiguous
  sentence ("cambia il volume"), one with other words ("manda lo screenshot
  a Marco"), a question, a long sentence;
- the registry contradicting itself: one sentence for two controls, a
  command with no usage line, a fixed sentence the matcher does not know,
  or the help and the slash menu missing a command.

Needs no PostgreSQL and no model.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Optional

import pytest

from app.commands import lexicon
from app.commands.parser import parse, parse_bare, terminal_sentence
from app.commands.registry import ACTIONS, BY_NAME, COMMANDS
from app.instant import runner, slash
from app.instant.matcher import InstantCommand, match, normalize


@pytest.fixture(params=["win32", "linux"])
def desktop(request, monkeypatch: pytest.MonkeyPatch) -> str:
    """The desktop app with instant commands on, nothing declared and no installed app found."""
    monkeypatch.setattr(runner, "enabled", lambda: True)
    monkeypatch.setattr(runner, "in_container", lambda: False)
    monkeypatch.setattr(runner, "_home_devices", lambda: ([], []))
    monkeypatch.setattr(runner, "configured_apps", lambda: [])
    nothing = SimpleNamespace(app=None, candidates=[], ambiguous=False)
    monkeypatch.setattr(runner.installed_apps, "resolve", lambda words: nothing)
    monkeypatch.setattr(runner, "interface_language", lambda: "it")
    return str(request.param)


def _recognized(text: str) -> Optional[InstantCommand]:
    return runner.recognize(text)


# TERMINAL LINES


@pytest.mark.parametrize(
    "text, tool, arguments, language",
    [
        ("timer 10", "set_timer", {"minutes": 10.0}, "it"),
        ("Timer 1", "set_timer", {"minutes": 1.0}, "it"),
        ("timer 30 secondi", "set_timer", {"minutes": 0.5}, "it"),
        ("volume su", "media_control", {"action": "volume_up"}, "it"),
        ("volume GIÙ", "media_control", {"action": "volume_down"}, "it"),
        ("volume giu", "media_control", {"action": "volume_down"}, "it"),
        ("volume muto", "media_control", {"action": "mute"}, "it"),
        ("volume up", "media_control", {"action": "volume_up"}, "en"),
        ("volume mute", "media_control", {"action": "mute"}, "en"),
        ("ricordami alle 18 di chiamare Renée", "set_reminder", {"text": "chiamare Renée", "at": "18:00"}, "it"),
        ("remind in 10 minutes to call Zoë", "set_reminder", {"text": "call Zoë", "minutes": 10.0}, "en"),
    ],
)
def test_a_command_typed_with_no_slash_runs_at_once(desktop, text, tool, arguments, language):
    command = _recognized(text)
    assert command is not None, text
    assert (command.tool, command.arguments, command.language) == (tool, arguments, language)


def test_a_timer_with_no_language_of_its_own_answers_in_the_interfaces(desktop, monkeypatch):
    assert terminal_sentence("timer 10", "en") == "timer for 10 minutes"
    monkeypatch.setattr(runner, "interface_language", lambda: "en")
    command = _recognized("timer 10")
    assert command is not None and command.language == "en" and command.arguments == {"minutes": 10.0}


@pytest.mark.parametrize(
    "text",
    [
        "indietro",  # /indietro is the previous song, but a bare word is a sentence
        "avanti",
        "ferma",
        "stop",
        "blocca",
        "aiuto",
        "nuova",
        "cerca il meteo a Lisbona",  # a model command: the engine answers it
        "riassumi",
        "timer",  # no words: not a command line
        "volume",
        "volume forte e chiaro",
    ],
)
def test_a_bare_word_is_not_a_command(desktop, text):
    assert parse_bare(text) is None or terminal_sentence(text, "it") is None
    assert _recognized(text) is None, text


@pytest.mark.parametrize(
    "text",
    [
        "C:\\Users\\Renée\\Documents\\note.txt",
        "\\\\NAS\\musica\\playlist.m3u",
        "/home/renée/Scaricati/foto.png",
        "~/Musica/album",
        "/mnt/c/Users/Renée",
        "timer.exe 10",
    ],
)
def test_a_path_is_never_a_command(desktop, text):
    assert parse(text) is None and parse_bare(text) is None
    assert _recognized(text) is None, text


def test_a_slash_line_and_a_bare_line_are_the_same_command():
    for text in ("timer 10", "volume su", "apri Spotify", "ricordami tra 5 minuti di bere"):
        slashed, bare = parse(f"/{text}"), parse_bare(text)
        assert slashed is not None and bare is not None
        assert (slashed.command, slashed.args, slashed.language) == (bare.command, bare.args, bare.language)


# NATURAL VARIATIONS, BY THEIR WORDS


@pytest.mark.parametrize(
    "sentence, tool, arguments, language",
    [
        ("alza un po' il volume", "media_control", {"action": "volume_up"}, "it"),
        ("Aurora, alza un po’ il volume per favore", "media_control", {"action": "volume_up"}, "it"),
        ("metti il volume più alto", "media_control", {"action": "volume_up"}, "it"),
        ("metti il volume più basso", "media_control", {"action": "volume_down"}, "it"),
        ("togli il suono", "media_control", {"action": "mute"}, "it"),
        ("fai una cattura dello schermo", "take_screenshot", {}, "it"),
        ("blocca il mio schermo", "lock_screen", {}, "it"),
        ("metti in pausa la musica", "media_control", {"action": "play_pause"}, "it"),
        ("salta questa canzone", "media_control", {"action": "next"}, "it"),
        ("turn the sound up a bit", "media_control", {"action": "volume_up"}, "en"),
        ("skip this track please", "media_control", {"action": "next"}, "en"),
        ("inizia un pomodoro adesso", "start_pomodoro", {"language": "it"}, "it"),
    ],
)
def test_a_natural_variation_runs_without_embeddings(sentence, tool, arguments, language):
    command = match(sentence)
    assert command is not None, sentence
    assert (command.tool, command.arguments, command.language) == (tool, arguments, language)


@pytest.mark.parametrize(
    "sentence",
    [
        "cambia il volume",  # up or down?
        "alza il volume e abbassa la musica",
        "manda lo screenshot a Marco",
        "che volume c'è?",
        "come si fa uno screenshot",
        "quanto è alto il volume",
        "alza il volume della tv in salotto quando arrivo a casa stasera",
        "volume 140%",  # no such level
        "il volume",
        "schermo",
    ],
)
def test_a_near_miss_goes_to_the_engine(sentence):
    assert match(sentence) is None, sentence


def test_the_lexicon_never_contradicts_a_fixed_sentence():
    for ident, action in ACTIONS.items():
        for phrases in action.phrases.values():
            for phrase in phrases:
                found = lexicon.recognize(normalize(phrase).split())
                assert found is None or found[0] == ident, phrase


# THE REGISTRY


def test_one_sentence_means_one_control():
    owners: dict[str, str] = {}
    for ident, action in ACTIONS.items():
        for phrases in action.phrases.values():
            for phrase in phrases:
                assert owners.setdefault(phrase, ident) == ident, f"{phrase!r}: {owners[phrase]} and {ident}"
                assert phrase == normalize(phrase), f"{phrase!r} is not in the matcher's form"


def test_every_fixed_sentence_runs_its_control():
    for action in ACTIONS.values():
        for language, phrases in action.phrases.items():
            for phrase in phrases:
                command = match(phrase)
                assert command is not None and command.tool == action.tool, phrase
                assert command.language == language or phrase in action.phrases["it" if language == "en" else "en"]


def test_every_command_says_how_it_is_used_and_is_in_the_help():
    for command in COMMANDS:
        assert BY_NAME[command.it][0] is command and BY_NAME[command.en][0] is command
        if command.args == "required":
            assert command.usage and set(command.usage) == {"it", "en"}, command.id
        if command.kind == "instant" and command.sentence:
            assert set(command.sentence) == {"it", "en"}
            for said in command.sentence.values():
                if "{args}" not in said:
                    assert match(said) is not None, said
    for language in ("it", "en"):
        help_text = slash._help(language)
        assert all(f"/{command.name(language)}" in help_text for command in COMMANDS)
