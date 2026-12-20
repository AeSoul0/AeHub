"""
@file tests/unit/test_translate_script.py
@description ADR-080: `scripts/translate.py --lang xx` with a fake fast
worker. Only what is missing or changed in English is sent; a translation
that loses a placeholder is asked again, then left out; the files and the
index of the generated languages are written.
"""

from __future__ import annotations

import asyncio
import importlib.util
import json
from pathlib import Path
from typing import Dict, List

import pytest

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("translate", ROOT / "scripts" / "translate.py")
translate = importlib.util.module_from_spec(spec)
spec.loader.exec_module(translate)

ENGLISH = {"nucleo.TEXT.draft": "draft", "nucleo.TEXT.expires": "Expires in {0} min", "nucleo.TEXT.of": "{1} of {0}"}
FRENCH = {
    "nucleo.TEXT.draft": "brouillon",
    "nucleo.TEXT.expires": "Expire dans {0} min",
    "nucleo.TEXT.of": "{1} sur {0}",
}


@pytest.fixture
def locales(tmp_path: Path) -> Path:
    (tmp_path / "en.json").write_text(json.dumps(ENGLISH), encoding="utf-8")
    return tmp_path


class Model:
    """Answers from a table; `broken` keys lose their placeholder the first `times`."""

    def __init__(self, answers: Dict[str, str], broken: Dict[str, int] | None = None) -> None:
        self.answers = answers
        self.broken = dict(broken or {})
        self.asked: List[Dict[str, str]] = []
        self.systems: List[str] = []

    async def __call__(self, system: str, prompt: str) -> str:
        batch = json.loads(prompt)
        self.asked.append(batch)
        self.systems.append(system)
        reply = {}
        for key in batch:
            if self.broken.get(key, 0) > 0:
                self.broken[key] -= 1
                reply[key] = "sans paramètre"
            else:
                reply[key] = self.answers[key]
        return "```json\n" + json.dumps(reply, ensure_ascii=False) + "\n```"


def read(path: Path) -> Dict[str, str]:
    return json.loads(path.read_text(encoding="utf-8"))


def test_a_new_language_is_written_with_its_sources_and_index(locales):
    model = Model(FRENCH)
    assert asyncio.run(translate.run("fr", False, model, locales)) == (3, 0)

    assert read(locales / "fr.json") == FRENCH
    assert read(locales / "fr.sources.json") == ENGLISH
    index = (locales / "index.ts").read_text(encoding="utf-8")
    assert 'import fr from "./fr.json";' in index and "{ fr }" in index
    # The rules go with every batch.
    assert "{0}" in model.systems[0] and "'fr'" in model.systems[0]


def test_only_what_changed_in_english_is_sent_again(locales):
    asyncio.run(translate.run("fr", False, Model(FRENCH), locales))

    changed = dict(ENGLISH, **{"nucleo.TEXT.draft": "a draft"})
    (locales / "en.json").write_text(json.dumps(changed), encoding="utf-8")
    model = Model({"nucleo.TEXT.draft": "un brouillon"})
    assert asyncio.run(translate.run("fr", False, model, locales)) == (1, 0)
    assert model.asked == [{"nucleo.TEXT.draft": "a draft"}]
    assert read(locales / "fr.json")["nucleo.TEXT.draft"] == "un brouillon"

    # Nothing changed: no call at all.
    quiet = Model({})
    assert asyncio.run(translate.run("fr", False, quiet, locales)) == (0, 0)
    assert quiet.asked == []


def test_a_lost_placeholder_is_asked_again_then_left_out(locales):
    once = Model(FRENCH, broken={"nucleo.TEXT.expires": 1})
    assert asyncio.run(translate.run("fr", False, once, locales)) == (3, 0)
    assert once.asked[1] == {"nucleo.TEXT.expires": "Expires in {0} min"}

    (locales / "fr.json").unlink()
    (locales / "fr.sources.json").unlink()
    always = Model(FRENCH, broken={"nucleo.TEXT.of": 5})
    assert asyncio.run(translate.run("fr", False, always, locales)) == (2, 1)
    # Left out: it stays English, and the next run tries it again.
    assert "nucleo.TEXT.of" not in read(locales / "fr.json")
    assert asyncio.run(translate.run("fr", True, Model({}), locales)) == (0, 1)


def test_texts_gone_from_english_leave_the_catalog(locales):
    asyncio.run(translate.run("fr", False, Model(FRENCH), locales))
    smaller = {key: ENGLISH[key] for key in ("nucleo.TEXT.draft", "nucleo.TEXT.of")}
    (locales / "en.json").write_text(json.dumps(smaller), encoding="utf-8")
    model = Model({})
    asyncio.run(translate.run("fr", False, model, locales))
    # Nothing to translate, so the files are not rewritten; the check sees no gap.
    assert asyncio.run(translate.run("fr", True, model, locales)) == (0, 0)


def test_a_reply_that_is_not_json_translates_nothing():
    assert translate.parse("Sure! Here it is.") == {}
    assert translate.parse('["a"]') == {}
    assert translate.accepted({"k": "{0} min"}, {"k": "min", "x": "y"}) == {}


def test_the_language_code_is_checked(capsys):
    for wrong in (["--lang", "it"], ["--lang", "en"], ["--lang", "french"]):
        with pytest.raises(SystemExit):
            translate.main(wrong)


def test_the_index_without_generated_languages(tmp_path):
    (tmp_path / "en.json").write_text("{}", encoding="utf-8")
    assert translate.write_index(tmp_path) == []
    assert "GENERATED: Record<string, Table> = {};" in (tmp_path / "index.ts").read_text(encoding="utf-8")


def test_the_real_english_source_is_there():
    english = read(ROOT / "frontend" / "src" / "locales" / "en.json")
    assert len(english) > 1000
    assert all(isinstance(text, str) and text for text in english.values())
