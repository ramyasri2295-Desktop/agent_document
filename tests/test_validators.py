"""Tests for PDF, DOCX, PPTX, and XLSX validators."""

from __future__ import annotations

from pathlib import Path

from docx import Document
from openpyxl import Workbook
from pptx import Presentation
from pptx.util import Inches

from document_agent.validators import validate_document
from templates.pdf_template import ArcadisPdfTemplate


def test_validate_pptx_and_xlsx_valid_files(tmp_path: Path) -> None:
    pptx_path = tmp_path / "deck.pptx"
    prs = Presentation()
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    box = slide.shapes.add_textbox(Inches(1), Inches(1), Inches(8), Inches(1.5))
    box.text_frame.text = "Top 5 Congested Areas in Bengaluru"
    prs.save(str(pptx_path))

    pptx_result = validate_document(pptx_path, expected_format="pptx")
    assert pptx_result.valid, pptx_result.errors
    assert pptx_result.details["slide_count"] == 1

    xlsx_path = tmp_path / "data.xlsx"
    wb = Workbook()
    ws = wb.active
    ws.title = "Congestion"
    ws.append(["Rank", "Area", "Peak Delay (min)"])
    ws.append([1, "Central Silk Board", 45])
    wb.save(str(xlsx_path))

    xlsx_result = validate_document(xlsx_path, expected_format="xlsx")
    assert xlsx_result.valid, xlsx_result.errors
    assert xlsx_result.details["sheet_count"] == 1
    assert xlsx_result.details["non_empty_cells"] == 6


def test_validators_reject_missing_and_corrupted_files(tmp_path: Path) -> None:
    missing = validate_document(tmp_path / "missing.pdf")
    assert not missing.valid
    assert any("does not exist" in err for err in missing.errors)

    bad_pdf = tmp_path / "broken.pdf"
    bad_pdf.write_bytes(b"NOT_A_PDF")
    bad_pdf_res = validate_document(bad_pdf)
    assert not bad_pdf_res.valid

    empty_doc = tmp_path / "empty.docx"
    Document().save(str(empty_doc))
    empty_doc_res = validate_document(empty_doc)
    assert not empty_doc_res.valid


def test_validator_rejects_mismatched_extension(tmp_path: Path) -> None:
    pdf_path = tmp_path / "sample.pdf"
    template = ArcadisPdfTemplate(title="Test")
    story = []
    template.add_paragraph(story, "Sample body text.")
    template.build(pdf_path, story)

    res = validate_document(pdf_path, expected_format="docx")
    assert not res.valid
    assert any("Expected extension .docx" in err for err in res.errors)
