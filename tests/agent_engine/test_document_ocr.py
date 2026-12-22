"""
@file tests/agent_engine/test_document_ocr.py
@description Z7 (ADR-071): optional OCR of scanned PDFs. With the setting on
and Tesseract installed, a page that is only a picture is read and cited;
a scan indexed before is read again once OCR is on, and a scan with no text
even then is not read again at every sync. The pictures come out of the PDF
as files Tesseract reads, and a failing Tesseract gives no text, not a crash.
"""

from __future__ import annotations

import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api import documents as documents_api
from app.core.security import Principal, RoleEnum, resolve_principal
from app.documents import ocr
from app.documents.index import DocumentIndex, extract_chunks

SCAN = Path(__file__).resolve().parents[1] / "fixtures" / "scanned-receipt.pdf"
WORKSPACE = "workspace-ocr"
needs_tesseract = pytest.mark.skipif(ocr.tesseract_path() is None, reason="Tesseract is not installed")


@pytest.fixture
def folder(tmp_path):
    root = tmp_path / "workspace"
    root.mkdir()
    (root / "ricevuta.pdf").write_bytes(SCAN.read_bytes())
    return root


@needs_tesseract
def test_a_scanned_page_is_read_only_with_ocr_on(monkeypatch):
    monkeypatch.setenv("AEHUB_DOCUMENTS_OCR", "off")
    assert extract_chunks("ricevuta.pdf", SCAN.read_bytes()) == []

    monkeypatch.setenv("AEHUB_DOCUMENTS_OCR", "on")
    [(locator, text)] = extract_chunks("ricevuta.pdf", SCAN.read_bytes())
    assert locator == "p1"
    assert "7741" in text and "318 euro" in text


@needs_tesseract
def test_a_scan_indexed_before_is_read_once_ocr_is_on(agent_infrastructure, folder, monkeypatch):
    monkeypatch.setenv("AEHUB_DOCUMENTS_OCR", "off")
    index = DocumentIndex(WORKSPACE, root=folder)
    assert index.sync().added == ["ricevuta.pdf"]
    assert index.search("ricevuta 7741") == []

    monkeypatch.setenv("AEHUB_DOCUMENTS_OCR", "on")
    assert index.sync().updated == ["ricevuta.pdf"]
    [hit] = index.search("ricevuta 7741")
    assert hit.citation == "[doc: ricevuta.pdf#p1]"
    assert index.sync().unchanged == 1


def test_a_scan_without_text_even_with_ocr_is_not_read_at_every_sync(agent_infrastructure, folder, monkeypatch):
    monkeypatch.setenv("AEHUB_DOCUMENTS_OCR", "on")
    monkeypatch.setattr(ocr, "tesseract_path", lambda: "/usr/bin/tesseract")
    reads = []
    monkeypatch.setattr(ocr, "page_text", lambda page: reads.append(page) or "")

    index = DocumentIndex(WORKSPACE, root=folder)
    report = index.sync()
    assert report.failed == [{"path": "ricevuta.pdf", "error": "no text found, also with OCR"}]
    assert index.sync().unchanged == 1
    assert len(reads) == 1


class FakeImage(dict):
    def __init__(self, data: bytes, **entries):
        super().__init__(entries)
        self.data = data

    def get_data(self) -> bytes:
        return self.data

    def get_object(self):
        return self


def test_raw_pictures_become_pnm_files():
    gray = FakeImage(
        bytes(range(6)), **{"/Width": 3, "/Height": 2, "/BitsPerComponent": 8, "/ColorSpace": "/DeviceGray"}
    )
    assert ocr._pnm(gray) == b"P5 3 2 255\n" + bytes(range(6))

    rgb = FakeImage(b"\x01" * 6, **{"/Width": 1, "/Height": 2, "/BitsPerComponent": 8, "/ColorSpace": "/DeviceRGB"})
    assert ocr._pnm(rgb).startswith(b"P6 1 2 255\n")

    # 1 bit: a PDF 0 (black) is a PBM 1 (black).
    bits = FakeImage(b"\x00\xff", **{"/Width": 8, "/Height": 2, "/BitsPerComponent": 1, "/ColorSpace": "/DeviceGray"})
    assert ocr._pnm(bits) == b"P4 8 2\n\xff\x00"

    cmyk = FakeImage(b"\x00" * 8, **{"/Width": 1, "/Height": 2, "/BitsPerComponent": 8, "/ColorSpace": "/DeviceCMYK"})
    assert ocr._pnm(cmyk) is None


def test_the_pictures_of_a_page_are_taken_out():
    jpeg = FakeImage(b"\xff\xd8jpeg", **{"/Subtype": "/Image", "/Width": 900, "/Height": 300, "/Filter": "/DCTDecode"})
    icon = FakeImage(b"\xff\xd8tiny", **{"/Subtype": "/Image", "/Width": 16, "/Height": 16, "/Filter": "/DCTDecode"})
    jbig2 = FakeImage(b"jb2", **{"/Subtype": "/Image", "/Width": 900, "/Height": 900, "/Filter": "/JBIG2Decode"})
    form = FakeImage(b"", **{"/Subtype": "/Form"})
    page = {"/Resources": {"/XObject": FakeImage(b"", **{"/A": jpeg, "/B": icon, "/C": jbig2, "/D": form})}}

    assert ocr.page_images(page) == [b"\xff\xd8jpeg"]
    assert ocr.page_images({}) == []


def test_a_failing_tesseract_gives_no_text(monkeypatch):
    ocr.languages.cache_clear()
    monkeypatch.setattr(
        subprocess,
        "run",
        lambda args, **kwargs: (
            SimpleNamespace(returncode=1, stdout=b"", stderr=b"bad image")
            if "stdin" in args
            else SimpleNamespace(stdout="List of languages:\neng\nita\nosd\n")
        ),
    )
    assert ocr.languages("/x/tesseract") == "ita+eng"
    assert ocr.read_picture("/x/tesseract", b"picture") == ""

    def broken(*args, **kwargs):
        raise subprocess.TimeoutExpired("tesseract", 120)

    monkeypatch.setattr(subprocess, "run", broken)
    assert ocr.read_picture("/x/tesseract", b"picture") == ""
    ocr.languages.cache_clear()
    assert ocr.languages("/y/tesseract") == "eng"
    ocr.languages.cache_clear()


def test_the_page_says_whether_ocr_can_run(agent_infrastructure, folder, monkeypatch):
    monkeypatch.setenv("AEHUB_ALLOWED_DIRS", str(folder))
    monkeypatch.setenv("AEHUB_DOCUMENTS_OCR", "on")
    monkeypatch.setattr(ocr, "tesseract_path", lambda: None)
    app = FastAPI()
    app.include_router(documents_api.router)
    app.dependency_overrides[resolve_principal] = lambda: Principal(id="o", role=RoleEnum.ADMIN, workspace_id=WORKSPACE)

    assert TestClient(app).get("/api/documents").json()["ocr"] == {"enabled": True, "available": False}
    # Without the program, OCR does not run: the scan stays without text, with no error.
    report = DocumentIndex(WORKSPACE, root=folder).sync()
    assert report.added == ["ricevuta.pdf"] and report.failed == []
