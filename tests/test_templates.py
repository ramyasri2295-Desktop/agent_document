"""Tests for Arcadis branding assets and reusable PDF / DOCX templates."""

from __future__ import annotations

from pathlib import Path

from docx import Document
from pypdf import PdfReader

from document_agent.validators import validate_docx, validate_pdf
from templates.branding import ARCADIS_BRANDING, get_logo_path
from templates.docx_template import ArcadisDocxTemplate, build_arcadis_docx_base
from templates.pdf_template import ArcadisPdfTemplate


def test_arcadis_logo_asset_exists_and_is_valid() -> None:
    logo = get_logo_path()
    assert logo.is_file()
    assert logo.name == "arcadis_logo.png"
    assert ARCADIS_BRANDING.primary_orange_hex == "#E76A25"


def test_arcadis_pdf_template_builds_valid_multi_page_pdf(tmp_path: Path) -> None:
    out_pdf = tmp_path / "bengaluru_congestion.pdf"
    template = ArcadisPdfTemplate(
        title="Top 5 Congested Areas in Bengaluru",
        subtitle="Urban Mobility & Traffic Bottleneck Assessment",
        document_type="Traffic Brief",
    )
    story = []
    template.add_title_banner(
        story,
        metadata=[("City", "Bengaluru"), ("Scope", "Top 5 Bottlenecks")],
    )
    template.add_heading(story, "1. Executive Summary", level=1)
    template.add_paragraph(
        story,
        "Bengaluru experiences severe peak-hour congestion across Outer Ring Road and major junctions.",
    )
    template.add_callout(
        story,
        "Key Finding",
        "Central Silk Board and KR Puram consistently rank among the highest-delay corridors.",
    )
    template.add_styled_table(
        story,
        headers=["Rank", "Area / Corridor", "Primary Cause"],
        rows=[
            ["1", "Central Silk Board Junction", "ORR & Hosur Road arterial convergence + metro interchange"],
            ["2", "KR Puram / Tin Factory", "Hanging bridge bottleneck and IT corridor spillover"],
            ["3", "Marathahalli Bridge", "High tech-park commuter volume along Outer Ring Road"],
            ["4", "Hebbal Flyover", "Airport highway merge with Ring Road traffic"],
            ["5", "Whitefield / ITPB Main Road", "Concentrated tech campuses and narrow feeder roads"],
        ],
        col_widths=[45, 175, 270],
    )
    # Force a second page to verify page numbering on multi-page output
    for idx in range(25):
        template.add_paragraph(story, f"Corridor observation #{idx + 1}: Peak evening delay remains elevated.")

    built_path = template.build(out_pdf, story)
    assert built_path == out_pdf

    validation = validate_pdf(out_pdf)
    assert validation.valid, validation.errors
    assert validation.details["page_count"] >= 2
    assert validation.details["image_count"] >= 2  # Arcadis logo on every page

    reader = PdfReader(str(out_pdf))
    combined_text = "\n".join(page.extract_text() or "" for page in reader.pages)
    assert "Central Silk Board" in combined_text
    assert "Page 1 of" in combined_text
    assert f"Page {len(reader.pages)} of {len(reader.pages)}" in combined_text


def test_arcadis_docx_template_builds_valid_branded_docx(tmp_path: Path) -> None:
    base_path = tmp_path / "arcadis_base_test.docx"
    build_arcadis_docx_base(base_path)
    assert base_path.is_file()

    out_docx = tmp_path / "bengaluru_congestion.docx"
    template = ArcadisDocxTemplate(
        title="Top 5 Congested Areas in Bengaluru",
        subtitle="Urban Mobility & Traffic Bottleneck Assessment",
        document_type="Traffic Brief",
        base_template_path=base_path,
    )
    template.add_title_block(metadata=[("City", "Bengaluru"), ("Format", "DOCX")])
    template.add_heading("1. Key Findings", level=1)
    template.add_paragraph("Peak commuter bottlenecks concentrate along Outer Ring Road and eastern corridors.")
    template.add_bullets(["Central Silk Board", "KR Puram", "Marathahalli", "Hebbal", "Whitefield"])
    template.add_callout("Recommendation", "Prioritize multimodal signal synchronization and metro integration.")
    template.add_styled_table(
        headers=["Rank", "Location", "Impact"],
        rows=[["1", "Central Silk Board", "Severe peak-hour delay"]],
        col_widths_inches=[0.7, 2.3, 3.85],
    )
    saved_path = template.save(out_docx)
    assert saved_path == out_docx

    validation = validate_docx(out_docx)
    assert validation.valid, validation.errors
    assert validation.details["header_footer_image_count"] >= 1

    doc = Document(str(out_docx))
    footer_xml = doc.sections[0].footer._element.xml
    assert "PAGE" in footer_xml
    assert "NUMPAGES" in footer_xml
