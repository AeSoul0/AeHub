"""
@file tests/agent_engine/test_office_documents.py
@description Z7 (ADR-070): Word, Excel and PowerPoint in the document index
and in read_file. The text comes out with its structure (table rows, slides,
sheets), each is cited where it is, and a hostile archive (a ZIP bomb, an
XML entity, a broken file) is refused with an error, not a crash.
"""

from __future__ import annotations

import io
import zipfile

import pytest

from app.documents import office
from app.documents.index import DocumentIndex, extract_chunks

W = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
A = 'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"'
S = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'
R = 'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"'
REL = 'xmlns="http://schemas.openxmlformats.org/package/2006/relationships"'


def _zip(parts):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, text in parts.items():
            archive.writestr(name, text)
    return buffer.getvalue()


def docx(*paragraphs, table=()):
    body = "".join(f"<w:p><w:r><w:t>{text}</w:t></w:r></w:p>" for text in paragraphs)
    rows = "".join(
        "<w:tr>" + "".join(f"<w:tc><w:p><w:r><w:t>{cell}</w:t></w:r></w:p></w:tc>" for cell in row) + "</w:tr>"
        for row in table
    )
    if rows:
        body += f"<w:tbl>{rows}</w:tbl>"
    return _zip({"word/document.xml": f"<w:document {W}><w:body>{body}</w:body></w:document>"})


def pptx(*slides):
    parts = {}
    for number, lines in enumerate(slides, start=1):
        paragraphs = "".join(f"<a:p><a:r><a:t>{line}</a:t></a:r></a:p>" for line in lines)
        parts[f"ppt/slides/slide{number}.xml"] = f'<p:sld xmlns:p="urn:p" {A}><p:txBody>{paragraphs}</p:txBody></p:sld>'
    return _zip(parts)


def xlsx():
    return _zip(
        {
            "xl/workbook.xml": f'<workbook {S} {R}><sheets><sheet name="Spese" r:id="rId1"/><sheet name="Note" r:id="rId2"/></sheets></workbook>',
            "xl/_rels/workbook.xml.rels": f'<Relationships {REL}><Relationship Id="rId1" Target="worksheets/sheet1.xml"/><Relationship Id="rId2" Target="worksheets/sheet2.xml"/></Relationships>',
            "xl/sharedStrings.xml": f"<sst {S}><si><t>Voce</t></si><si><t>Importo</t></si><si><t>Affitto</t></si></sst>",
            "xl/worksheets/sheet1.xml": f'<worksheet {S}><sheetData><row><c t="s"><v>0</v></c><c t="s"><v>1</v></c></row><row><c t="s"><v>2</v></c><c><v>850</v></c></row></sheetData></worksheet>',
            "xl/worksheets/sheet2.xml": f'<worksheet {S}><sheetData><row><c t="inlineStr"><is><t>Pagare entro il 5</t></is></c><c t="b"><v>1</v></c></row></sheetData></worksheet>',
        }
    )


def test_word_paragraphs_and_table_rows_are_lines():
    lines = office.docx_lines(
        docx("Contratto di affitto", "Canone mensile", table=[("Mese", "Euro"), ("Gennaio", "850")])
    )

    assert lines == ["Contratto di affitto", "Canone mensile", "Mese | Euro", "Gennaio | 850"]
    assert extract_chunks("casa.docx", docx("Uno", "Due")) == [("L1-2", "Uno\nDue")]


def test_each_slide_is_a_page():
    chunks = extract_chunks("talk.pptx", pptx(["Titolo", "Agenda"], [], ["Budget 2027"]))

    # The empty slide 2 has no chunk; slide 3 keeps its number.
    assert chunks == [("p1", "Titolo\nAgenda"), ("p3", "Budget 2027")]


def test_each_sheet_is_a_page_with_its_name():
    assert office.xlsx_sheets(xlsx()) == [
        ("Spese", "Voce | Importo\nAffitto | 850"),
        ("Note", "Pagare entro il 5 | TRUE"),
    ]
    chunks = extract_chunks("conti.xlsx", xlsx())
    assert chunks[0] == ("p1", "Spese\nVoce | Importo\nAffitto | 850")
    assert chunks[1][0] == "p2"


def test_hostile_or_broken_files_are_refused():
    entity = '<!DOCTYPE d [<!ENTITY a "aaaa">]>'
    with pytest.raises(office.OfficeFileError, match="DOCTYPE"):
        office.docx_lines(_zip({"word/document.xml": f"{entity}<w:document {W}><w:body/></w:document>"}))
    with pytest.raises(office.OfficeFileError, match="valid"):
        office.docx_lines(b"not a zip")
    with pytest.raises(office.OfficeFileError, match="missing"):
        office.docx_lines(_zip({"other.xml": "<x/>"}))

    bomb = io.BytesIO()
    with zipfile.ZipFile(bomb, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("word/document.xml", b"0" * (office.UNPACKED_LIMIT + 1))
    with pytest.raises(office.OfficeFileError, match="too much"):
        office.docx_lines(bomb.getvalue())


def test_office_files_are_indexed_searched_and_cited(agent_infrastructure, tmp_path):
    root = tmp_path / "workspace"
    root.mkdir()
    (root / "contratto.docx").write_bytes(docx("Il canone mensile dell'affitto è di 850 euro."))
    (root / "slide.pptx").write_bytes(pptx(["Agenda"], ["Il lancio del prodotto è il 3 giugno."]))
    (root / "conti.xlsx").write_bytes(xlsx())
    (root / "rotto.docx").write_bytes(b"PK broken")

    index = DocumentIndex("workspace-office", root=root)
    report = index.sync()

    assert sorted(report.added) == ["conti.xlsx", "contratto.docx", "rotto.docx", "slide.pptx"]
    assert [item["path"] for item in report.failed] == ["rotto.docx"]
    assert index.search("canone affitto")[0].citation == "[doc: contratto.docx#L1-1]"
    assert index.search("lancio prodotto")[0].citation == "[doc: slide.pptx#p2]"
    assert index.search("affitto importo")[0].path in ("conti.xlsx", "contratto.docx")


def test_read_file_reads_office_files(tmp_path, monkeypatch):
    from app.skills import files_skill

    monkeypatch.setenv("AEHUB_ALLOWED_DIRS", str(tmp_path))
    (tmp_path / "talk.pptx").write_bytes(pptx(["Titolo"], ["Budget"]))
    (tmp_path / "rotto.xlsx").write_bytes(b"nope")

    assert files_skill._read(str(tmp_path / "talk.pptx")) == "[slide 1]\nTitolo\n\n[slide 2]\nBudget"
    assert "could not be read (OfficeFileError)" in files_skill._read(str(tmp_path / "rotto.xlsx"))
