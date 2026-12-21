"""
@file scripts/translate.py
@description ADR-080: an interface language generated from English by the
fast worker.

    python scripts/translate.py --lang fr            translate what is missing
                                                     or changed in English
    python scripts/translate.py --lang fr --check    only say what is missing

It reads `frontend/src/locales/en.json` (every English text of the
interface, written by `tests/translations.test.ts`) and writes:

- `frontend/src/locales/fr.json`: "area.key" -> text, with the {0}, {1}...
  placeholders of the English one;
- `frontend/src/locales/fr.sources.json`: the English each text was made
  from, so a text changed in English is translated again;
- `frontend/src/locales/index.ts`: the generated languages, for the pages.

Only what is missing or changed is sent to the model, in batches, at the
lowest effort, with the glossary (`scripts/translate_glossary.json`): names
that stay as they are and the terms each language must use. A translation
that loses a placeholder is asked again once, then left out: it stays
English until the next run.

To offer the language: one line in LANGS (`frontend/src/lib/i18n.tsx`) and
its code in INTERFACE_LANGUAGES (`backend/app/core/setting_specs.py`). The
fast worker's provider and key are the ones of the settings (keyring or
environment), as for ÆHub itself.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import re
import sys
from pathlib import Path
from typing import Awaitable, Callable, Dict, List, Optional, Tuple

ROOT = Path(__file__).resolve().parents[1]
LOCALES = ROOT / "frontend" / "src" / "locales"
GLOSSARY = ROOT / "scripts" / "translate_glossary.json"
BATCH = 60

_CODE = re.compile(r"[a-z]{2,3}")
_PLACEHOLDER = re.compile(r"\{\d+\}")
_FENCE = re.compile(r"^```(?:json)?\s*|\s*```$")

Ask = Callable[[str, str], Awaitable[str]]


def placeholders(text: str) -> List[str]:
    return sorted(set(_PLACEHOLDER.findall(text)))


def read(path: Path) -> Dict[str, str]:
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def write(path: Path, table: Dict[str, str]) -> None:
    path.write_text(json.dumps(dict(sorted(table.items())), indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def to_translate(english: Dict[str, str], table: Dict[str, str], sources: Dict[str, str]) -> List[str]:
    """The keys with no translation, or one made from an English that changed."""
    return [key for key, text in english.items() if key not in table or sources.get(key) != text]


def system_prompt(lang: str, glossary: Dict[str, object]) -> str:
    keep = ", ".join(str(name) for name in glossary.get("keep", []))  # type: ignore[union-attr]
    terms = glossary.get("terms", {}).get(lang, {})  # type: ignore[union-attr]
    lines = [
        f"You translate the interface of ÆHub, a personal AI assistant, from English into the language with code '{lang}'.",
        "You get a JSON object: key -> English text. Reply with the same JSON object, every key, with the text translated.",
        "Keep every placeholder such as {0} or {1} exactly, once each; move it where the sentence needs it.",
        "Keep the tone short and plain, as in the English. Keep markdown, punctuation marks such as · and →, and keys as they are.",
        f"Never translate these names: {keep}.",
        "Reply with the JSON only.",
    ]
    if terms:
        lines.append("Use these terms: " + "; ".join(f"{en} -> {xx}" for en, xx in terms.items()) + ".")
    return "\n".join(lines)


def parse(reply: str) -> Dict[str, str]:
    """The JSON object of a reply, or {} when it is not one."""
    try:
        data = json.loads(_FENCE.sub("", reply.strip()))
    except ValueError:
        return {}
    return {str(key): value for key, value in data.items() if isinstance(value, str)} if isinstance(data, dict) else {}


def accepted(english: Dict[str, str], reply: Dict[str, str]) -> Dict[str, str]:
    """The translations that keep the placeholders of their English text."""
    return {
        key: text.strip()
        for key, text in reply.items()
        if key in english and text.strip() and placeholders(text) == placeholders(english[key])
    }


async def translate_keys(english: Dict[str, str], keys: List[str], prompt: str, ask: Ask) -> Dict[str, str]:
    """Every key the model translated well; a batch's misses are asked once more, alone."""
    done: Dict[str, str] = {}
    for start in range(0, len(keys), BATCH):
        batch = {key: english[key] for key in keys[start : start + BATCH]}
        done.update(accepted(batch, parse(await ask(prompt, json.dumps(batch, ensure_ascii=False)))))
        missed = {key: text for key, text in batch.items() if key not in done}
        if missed:
            done.update(accepted(missed, parse(await ask(prompt, json.dumps(missed, ensure_ascii=False)))))
        print(f"  {min(start + BATCH, len(keys))}/{len(keys)}", flush=True)
    return done


def write_index(locales: Path = LOCALES) -> List[str]:
    """src/locales/index.ts with every generated language there is."""
    langs = sorted(path.stem for path in locales.glob("*.json") if _CODE.fullmatch(path.stem) and path.stem != "en")
    imports = "".join(f'import {lang} from "./{lang}.json";\n' for lang in langs)
    entries = ", ".join(langs)
    (locales / "index.ts").write_text(
        "/**\n"
        " * @file frontend/src/locales/index.ts\n"
        " * @description Written by scripts/translate.py (ADR-080): the generated\n"
        " * catalogs, by language. English and Italian are written by hand next to the\n"
        " * code; every other language is here.\n"
        " */\n"
        'import type { Table } from "@/lib/translations";\n'
        + (imports and "\n" + imports)
        + f"\nexport const GENERATED: Record<string, Table> = {{{(' ' + entries + ' ') if entries else ''}}};\n",
        encoding="utf-8",
    )
    return langs


async def fast_worker(system: str, prompt: str) -> str:
    """One answer of the fast worker, at the lowest effort."""
    sys.path.insert(0, str(ROOT / "backend"))
    from app.agent_engine.adapters.pydantic_ai_adapter import QUICK_EFFORT
    from app.agent_engine.routing import ModelRouter, Role

    result = (
        await ModelRouter()
        .provider_for(Role.FAST_WORKER)
        .generate({"system_prompt": system, "prompt": prompt, "effort": QUICK_EFFORT})
    )
    return str(result.get("output") or "")


async def run(lang: str, check: bool, ask: Ask = fast_worker, locales: Path = LOCALES) -> Tuple[int, int]:
    """(texts translated now, texts still missing)."""
    english = read(locales / "en.json")
    if not english:
        raise SystemExit(
            "frontend/src/locales/en.json is missing: AEHUB_WRITE_LOCALES=1 npx vitest run tests/translations.test.ts"
        )
    table = {key: text for key, text in read(locales / f"{lang}.json").items() if key in english}
    sources = {key: text for key, text in read(locales / f"{lang}.sources.json").items() if key in english}
    keys = to_translate(english, table, sources)
    print(f"{lang}: {len(english)} texts, {len(keys)} to translate")
    if check or not keys:
        return 0, len(keys)

    glossary = read(GLOSSARY) if locales == LOCALES else {}
    done = await translate_keys(english, keys, system_prompt(lang, glossary), lambda s, p: ask(s, p))
    table.update(done)
    sources.update({key: english[key] for key in done})
    write(locales / f"{lang}.json", table)
    write(locales / f"{lang}.sources.json", sources)
    write_index(locales)
    return len(done), len(keys) - len(done)


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Generate an interface language from English (ADR-080).")
    parser.add_argument("--lang", required=True, help="the language code, such as fr, de, es")
    parser.add_argument("--check", action="store_true", help="only say how many texts are missing")
    args = parser.parse_args(argv)
    lang = args.lang.strip().lower()
    if not _CODE.fullmatch(lang) or lang in ("en", "it"):
        parser.error("--lang is a code of two or three letters, not en or it (written by hand)")

    translated, missing = asyncio.run(run(lang, args.check))
    if args.check:
        return 1 if missing else 0
    print(f"{lang}: {translated} translated, {missing} still English (run again to retry).")
    print(
        "To offer it: one line in LANGS (frontend/src/lib/i18n.tsx), e.g.\n"
        f'    {{ value: "{lang}", label: "…", locale: "{lang}-…" }},\n'
        f'and "{lang}" in INTERFACE_LANGUAGES (backend/app/core/setting_specs.py).'
    )
    return 1 if missing else 0


if __name__ == "__main__":
    sys.exit(main())
