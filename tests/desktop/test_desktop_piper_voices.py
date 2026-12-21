"""
@file tests/desktop/test_desktop_piper_voices.py
@description The Piper voice browser in the desktop app (roadmap point 11,
ADR-111), on the system it runs on: the real engine with its own Postgres,
a Hugging Face served on this computer (AEHUB_PIPER_VOICES_URL), the voices
folder under a path with a space and a non-ASCII letter (as under
C:\\Users\\Renée), and a real Chromium on the static export, Italian on a
narrow window and English on a wide one.

- the catalogue, the chosen voice's language first, the sizes in MB;
- a download with percent and MB: both files on disk, the voice installed;
- a slow download cancelled, and one whose bytes do not match the
  catalogue (MD5): no file and no temporary folder left behind;
- the leftovers of a download stopped by a crash are cleaned;
- "Use" then Save: the setting changes; the voice in use cannot be deleted;
- delete from the app's own dialog: its files leave the disk;
- no grey browser dialog, no page error.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Dict, Iterator, List

import desktop_harness as harness
import pytest
from catalog_servers import MODEL, FakeHuggingFace
from desktop_browser import browser_page, screenshot


@pytest.fixture
def hugging_face() -> Iterator[FakeHuggingFace]:
    with FakeHuggingFace() as served:
        yield served


TEXT: Dict[str, Dict[str, str]] = {
    "it": {
        "title": "Voci Piper",
        "count": "4 di 5 voci",
        "download": "Scarica {} (0,4 MB)",
        "done": "Scaricata e controllata.",
        "progress": "100% · 0,4 di 0,4 MB",
        "cancel": "Annulla",
        "cancelled": "Annullato: non è stato tenuto nulla.",
        "failed": "Non scaricata: non è stato tenuto nulla.",
        "md5": "non corrisponde al catalogo (MD5)",
        "close": "Chiudi",
        "use": "Usa {}",
        "save": "Salva",
        "saved": "Salvato: vale dalla prossima frase.",
        "remove": "Elimina {}",
        "removeButton": "Elimina",
        "ask": "Eliminare {}?",
        "removed": "{} eliminata.",
        "language": "Lingua",
    },
    "en": {
        "title": "Piper voices",
        "count": "4 of 5 voices",
        "download": "Download {} (0.4 MB)",
        "done": "Downloaded and checked.",
        "progress": "100% · 0.4 of 0.4 MB",
        "cancel": "Cancel",
        "cancelled": "Cancelled: nothing was kept.",
        "failed": "Not downloaded: nothing was kept.",
        "md5": "does not match the catalogue (MD5)",
        "close": "Close",
        "use": "Use {}",
        "save": "Save",
        "saved": "Saved: it applies from the next sentence.",
        "remove": "Delete {}",
        "removeButton": "Delete",
        "ask": "Delete {}?",
        "removed": "{} deleted.",
        "language": "Language",
    },
}


def _on_disk(folder: Path) -> List[str]:
    return sorted(path.name for path in folder.iterdir()) if folder.is_dir() else []


@harness.requires_engine()
@harness.requires_browser()
@harness.window_sizes(tall=True)
def test_browse_download_cancel_use_and_delete_piper_voices(tmp_path, hugging_face, language, size):
    from playwright.sync_api import expect

    say = TEXT[language]
    voices = tmp_path / "Voci di Renée Æ" / "voice"
    piper = voices / "piper"
    # A download stopped by a crash in an earlier session.
    stale = piper / ".piper-download-old"
    stale.mkdir(parents=True)
    (stale / "it_IT-paola-medium.onnx").write_bytes(b"half")

    with harness.FakeModelServer() as model:
        engine = harness.Engine(tmp_path, model, harness.EXPORT, env=hugging_face.env(voices))
        with harness.running_engine(engine):
            with browser_page(language, size, check_dialogs=True) as (context, page):

                def setting(name: str) -> str:
                    view = context.request.get(f"{engine.origin}/api/settings").json()
                    return next(item["value"] for item in view["settings"] if item["name"] == name)

                harness.onboard_page(page, engine)
                harness.set_language(context, engine, language)

                page.goto(f"{engine.origin}/control-plane/voice/")
                card = page.get_by_role("region", name=say["title"])
                # The chosen voice (it_IT-paola-medium) is Italian: Italian first.
                expect(card.get_by_text(say["count"], exact=True)).to_be_visible(timeout=30_000)
                expect(card.get_by_label(say["language"])).to_have_value("it")

                # A download with progress: both files land, checked.
                card.get_by_role("button", name=say["download"].format("it_IT-riccardo-x_low")).click()
                expect(card.get_by_text(say["done"], exact=True)).to_be_visible(timeout=30_000)
                expect(card.get_by_text(say["progress"], exact=True)).to_be_visible()
                screenshot(card, f"piper-voices-{language}-{size[0]}.png", static_header=page)
                assert _on_disk(piper) == ["it_IT-riccardo-x_low.onnx", "it_IT-riccardo-x_low.onnx.json", "voices.json"]
                assert (piper / "it_IT-riccardo-x_low.onnx").read_bytes() == MODEL
                card.get_by_role("button", name=say["close"]).click()

                # Slow, then cancelled: nothing left, not even the temporary folder.
                card.get_by_role("button", name=say["download"].format("it_IT-slow-low")).click()
                expect(card.get_by_text(re.compile(r"^\d+% · "))).to_be_visible(timeout=30_000)
                card.get_by_role("button", name=say["cancel"]).click()
                expect(card.get_by_text(say["cancelled"], exact=True)).to_be_visible(timeout=30_000)
                hugging_face.release.set()
                harness.wait_for(
                    lambda: not any(name.startswith(".download-") for name in _on_disk(piper)) or None,
                    20,
                    "the cancelled download to clean up",
                )
                assert not any(name.startswith("it_IT-slow-low") for name in _on_disk(piper))
                card.get_by_role("button", name=say["close"]).click()

                # Bytes that do not match the catalogue: refused, nothing kept.
                card.get_by_role("button", name=say["download"].format("it_IT-broken-medium")).click()
                expect(card.get_by_text(say["failed"], exact=True)).to_be_visible(timeout=30_000)
                expect(card.get_by_role("alert")).to_contain_text(say["md5"])
                assert not any(name.startswith("it_IT-broken") for name in _on_disk(piper))
                card.get_by_role("button", name=say["close"]).click()
                assert not stale.exists()

                # Use + Save: it speaks the replies, and cannot be deleted.
                card.get_by_role("button", name=say["use"].format("it_IT-riccardo-x_low")).click()
                page.get_by_role("button", name=say["save"], exact=True).click()
                expect(page.get_by_text(say["saved"])).to_be_visible(timeout=30_000)
                assert setting("AEHUB_TTS_VOICE") == "it_IT-riccardo-x_low"
                remove = card.get_by_role("button", name=say["remove"].format("it_IT-riccardo-x_low"))
                expect(remove).to_be_disabled(timeout=30_000)
                refused = context.request.delete(f"{engine.origin}/api/voice/piper/voices/it_IT-riccardo-x_low")
                assert refused.status == 409

                # Back to Paola, then delete Riccardo from the app's own dialog.
                card.get_by_role("button", name=say["use"].format("it_IT-paola-medium")).click()
                page.get_by_role("button", name=say["save"], exact=True).click()
                expect(remove).to_be_enabled(timeout=30_000)
                remove.click()
                ask = page.get_by_role("dialog", name=say["ask"].format("it_IT-riccardo-x_low"))
                ask.get_by_role("button", name=say["removeButton"], exact=True).click()
                expect(card.get_by_text(say["removed"].format("it_IT-riccardo-x_low"))).to_be_visible(timeout=30_000)
                assert _on_disk(piper) == ["voices.json"]

    harness.wait_for(lambda: not harness.pg_ctl_status(engine.data_dir) or None, 30, "Postgres to stop")
