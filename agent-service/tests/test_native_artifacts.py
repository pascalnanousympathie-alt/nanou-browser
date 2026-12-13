from io import BytesIO
import zipfile

import pytest

from native_artifacts import render_native

# Native dependencies are optional, not part of the owner/Termux image.
for library in ("docx", "openpyxl", "pptx", "reportlab", "pypdf"):
    pytest.importorskip(library)


@pytest.mark.parametrize("kind,extension,payload", [
    ("document_create", "docx", {"title": "Validation Nanou", "paragraphs": ["Synthetic test report.", "Etat: verifie."]}),
    ("spreadsheet_create", "xlsx", {"title": "Usage", "headers": ["Name", "Value"], "rows": [["=SUM(1,2)", 42], ["Demo", 7]]}),
    ("presentation_create", "pptx", {"title": "Nanou", "slides": [{"title": "Validation", "bullets": ["Static checks completed", "No arbitrary code execution"]}]}),
    ("pdf_create", "pdf", {"title": "Validation Nanou", "paragraphs": ["Synthetic test report.", "Etat: verifie."]}),
])
def test_native_roundtrip(kind, extension, payload):
    data = render_native(kind, payload)
    assert 0 < len(data) <= 262144
    if extension == "docx":
        from docx import Document
        doc = Document(BytesIO(data))
        assert doc.paragraphs[0].text == payload["title"]
        assert doc.paragraphs[1].text == payload["paragraphs"][0]
    elif extension == "xlsx":
        from openpyxl import load_workbook
        sheet = load_workbook(BytesIO(data)).active
        assert sheet["A2"].value == "=SUM(1,2)" and sheet["A2"].data_type == "s"
        assert sheet["B2"].value == 42
    elif extension == "pptx":
        from pptx import Presentation
        deck = Presentation(BytesIO(data))
        assert len(deck.slides) == 1
        assert "Validation" in [s.text for s in deck.slides[0].shapes if s.has_text_frame]
    else:
        from pypdf import PdfReader
        doc = PdfReader(BytesIO(data))
        assert payload["title"] in doc.pages[0].extract_text()
    if extension != "pdf":
        with zipfile.ZipFile(BytesIO(data)) as package:
            assert package.testzip() is None
            assert not any("vbaProject" in n or "externalLinks" in n for n in package.namelist())


def test_invalid_and_bounded_inputs():
    for name, args in [
        ("document_create", {"title":"Demo", "paragraphs":["a"*1501]}),
        ("document_create", {"title":"Demo", "paragraphs":["bad\x00"]}),
        ("spreadsheet_create", {"title":"Demo", "headers":["a"], "rows":[[float("inf")]]}),
        ("spreadsheet_create", {"title":"Demo", "headers":["a"], "rows":[[1,2]]}),
        ("presentation_create", {"title":"Demo", "slides":[{"title":"Slide", "bullets":["a"]*6}]}),
        ("pdf_create", {"title":"Demo", "paragraphs":["\u6f22\u5b57"]}),
        ("pdf_create", {"title":"Demo", "paragraphs":["ok"], "template":"/etc/passwd"}),
    ]:
        with pytest.raises(ValueError):
            render_native(name, args)
