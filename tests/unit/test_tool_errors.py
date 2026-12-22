"""
@file tests/unit/test_tool_errors.py
@description Z8 (ADR-074): the errors of the tools say what went wrong and
what to do, and read in the language of the interface (the RUN pages and
the Nucleo translate them).
"""

from __future__ import annotations

import pytest

from app.core.messages import translate

CASES = [
    (
        "Path rejected: 'C:/x' is outside the allowed directories: use a path inside one, or add its folder in TOOLS.",
        "STRUMENTI",
    ),
    ("/tmp/a is not in an allowed folder: add its folder in TOOLS first.", "STRUMENTI"),
    ("The working folder /w does not exist: create it, or choose another one when ÆHub starts.", "creala"),
    ("The screenshot was not saved: check that the working folder can be written.", "controlla"),
    ("The search query cannot be empty: say what to look for in the documents.", "cosa cercare"),
    ("Search query cannot be empty: say what to search for.", "cosa cercare"),
    ("Semantic memory content cannot be empty: say what to remember.", "cosa ricordare"),
    (
        "The run has no budget left for a subagent: do the rest in the run itself, or raise the run budget in SETTINGS.",
        "IMPOSTAZIONI",
    ),
    (
        "No enabled imported skill is called 'x': check the name (find_skill searches them), or turn the skill on in SKILLS.",
        "attiva la skill",
    ),
    ("There is no plan yet: write it with plan_steps.", "scrivilo"),
]


@pytest.mark.parametrize(("english", "italian_part"), CASES)
def test_a_tool_error_says_what_to_do_in_both_languages(english, italian_part):
    # The English one says it after the colon; the Italian one too.
    assert ": " in english
    italian = translate(english, "it")
    assert italian != english and italian_part in italian
    assert translate(english, "en") == english
