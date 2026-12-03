"""Text extraction from PDF, DOCX, DOC and TXT."""

import pytest

from app.services.text_extraction import ExtractionError, extract_document, normalize_text
from tests.factory import PEOPLE, build_doc, make_doc, make_docx, make_pdf, make_scanned_like_pdf, make_txt

P = PEOPLE[0]


def test_pdf_extraction_text_and_layout(tmp):
    doc = extract_document(make_pdf(tmp / "r.pdf", P), "pdf")
    assert doc.method == "pymupdf"
    assert P.email in doc.text
    assert "REFERENCES" in doc.text
    # Layout hints: the name is the largest text on the first page.
    biggest = max(doc.blocks, key=lambda b: b.size or 0)
    assert biggest.text == P.name
    assert biggest.bold


def test_pdf_without_text_layer_fails_clearly(tmp):
    with pytest.raises(ExtractionError, match="no extractable text"):
        extract_document(make_scanned_like_pdf(tmp / "scan.pdf"), "pdf")


def test_corrupt_pdf_fails(tmp):
    bad = tmp / "bad.pdf"
    bad.write_bytes(b"%PDF-1.7\n this is not really a pdf")
    with pytest.raises(ExtractionError):
        extract_document(bad, "pdf")


def test_docx_extraction_includes_tables_and_title_style(tmp):
    doc = extract_document(make_docx(tmp / "r.docx", P), "docx")
    assert P.email in doc.text and P.phone in doc.text  # contact details live in a table
    assert any(b.style == "Title" and b.text == P.name for b in doc.blocks)


def test_doc_extraction_compressed_and_unicode_pieces(tmp):
    path = make_doc(tmp / "r.doc", P, unicode_tail="Languages: Bahasa Melayu, 中文, Español — fluent")
    doc = extract_document(path, "doc")
    assert doc.method == "ole-piece-table"
    assert P.email in doc.text
    assert "中文" in doc.text and "Español" in doc.text


def test_doc_field_codes_are_stripped(tmp):
    path = tmp / "f.doc"
    path.write_bytes(build_doc("Jane Field Tester\n\x13 HYPERLINK \"mailto:x@y.z\" \x14jane@example.com\x15\n"))
    doc = extract_document(path, "doc")
    assert "HYPERLINK" not in doc.text
    assert "jane@example.com" in doc.text


def test_invalid_doc_fails(tmp):
    bad = tmp / "bad.doc"
    bad.write_bytes(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\x00" * 600)
    with pytest.raises(ExtractionError):
        extract_document(bad, "doc")


@pytest.mark.parametrize("encoding", ["utf-8", "utf-16", "cp1252"])
def test_txt_encodings(tmp, encoding):
    doc = extract_document(make_txt(tmp / "r.txt", P, encoding=encoding), "txt")
    assert P.email in doc.text


def test_empty_txt_fails(tmp):
    p = tmp / "e.txt"
    p.write_text("   \n  ")
    with pytest.raises(ExtractionError):
        extract_document(p, "txt")


def test_normalize_text():
    raw = "Jane  Doe​\r\n\r\n\r\n\r\n• Skilled   in Python\x07\nﬁnance"
    out = normalize_text(raw)
    assert out == "Jane Doe\n\nSkilled in Python\nfinance"
