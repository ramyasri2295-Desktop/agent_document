"""Reusable python-docx template with Arcadis logo header/footer, page numbers, and branded styling."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Iterable, Sequence

from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT, WD_ALIGN_VERTICAL
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement, parse_xml
from docx.oxml.ns import nsdecls, qn
from docx.shared import Inches, Mm, Pt, RGBColor

from templates.branding import (
    ARCADIS_BRANDING,
    DEFAULT_DOCX_BASE_PATH,
    ArcadisBranding,
    get_logo_path,
    split_bold_spans,
)


def _add_rich_runs(
    paragraph,
    text: str,
    *,
    font_name: str,
    font_size_pt: float,
    color: RGBColor,
) -> None:
    """Append runs to a DOCX paragraph, rendering ``**bold**`` spans as bold."""
    for seg, is_bold in split_bold_spans(text):
        if not seg:
            continue
        run = paragraph.add_run(seg)
        run.bold = is_bold
        run.font.name = font_name
        run.font.size = Pt(font_size_pt)
        run.font.color.rgb = color


def _rgb(hex_or_tuple: tuple[int, int, int]) -> RGBColor:
    return RGBColor(*hex_or_tuple)


def _set_cell_shading(cell, fill_hex: str) -> None:
    hex_clean = fill_hex.lstrip("#")
    shading = parse_xml(f'<w:shd {nsdecls("w")} w:fill="{hex_clean}"/>')
    cell._tc.get_or_add_tcPr().append(shading)


def _set_cell_margins(cell, top: int = 100, bottom: int = 100, left: int = 140, right: int = 140) -> None:
    tc_pr = cell._tc.get_or_add_tcPr()
    tc_mar = OxmlElement("w:tcMar")
    for side, value in (("top", top), ("bottom", bottom), ("left", left), ("right", right)):
        node = OxmlElement(f"w:{side}")
        node.set(qn("w:w"), str(value))
        node.set(qn("w:type"), "dxa")
        tc_mar.append(node)
    tc_pr.append(tc_mar)


def _set_cell_borders(
    cell,
    *,
    top: tuple[str, int] | None = None,
    bottom: tuple[str, int] | None = None,
    left: tuple[str, int] | None = None,
    right: tuple[str, int] | None = None,
) -> None:
    tc_pr = cell._tc.get_or_add_tcPr()
    tc_borders = OxmlElement("w:tcBorders")
    for side, spec in (("top", top), ("bottom", bottom), ("left", left), ("right", right)):
        border = OxmlElement(f"w:{side}")
        if spec is None:
            border.set(qn("w:val"), "nil")
        else:
            color_hex, sz = spec
            border.set(qn("w:val"), "single")
            border.set(qn("w:sz"), str(sz))
            border.set(qn("w:space"), "0")
            border.set(qn("w:color"), color_hex.lstrip("#"))
        tc_borders.append(border)
    tc_pr.append(tc_borders)


def _set_paragraph_bottom_border(paragraph, color_hex: str, size: int = 12) -> None:
    p_pr = paragraph._p.get_or_add_pPr()
    p_bdr = OxmlElement("w:pBdr")
    bottom = OxmlElement("w:bottom")
    bottom.set(qn("w:val"), "single")
    bottom.set(qn("w:sz"), str(size))
    bottom.set(qn("w:space"), "4")
    bottom.set(qn("w:color"), color_hex.lstrip("#"))
    p_bdr.append(bottom)
    p_pr.append(p_bdr)


def _append_field(paragraph, field_name: str, font_size_pt: float = 8.5, color: RGBColor | None = None) -> None:
    """Insert a dynamic Word field (e.g., PAGE or NUMPAGES) into a paragraph."""
    run = paragraph.add_run()
    run.font.name = ARCADIS_BRANDING.font_family_sans
    run.font.size = Pt(font_size_pt)
    if color is not None:
        run.font.color.rgb = color

    fld_begin = OxmlElement("w:fldChar")
    fld_begin.set(qn("w:fldCharType"), "begin")
    instr = OxmlElement("w:instrText")
    instr.set(qn("xml:space"), "preserve")
    instr.text = f" {field_name} "
    fld_sep = OxmlElement("w:fldChar")
    fld_sep.set(qn("w:fldCharType"), "separate")
    fld_end = OxmlElement("w:fldChar")
    fld_end.set(qn("w:fldCharType"), "end")

    run._r.append(fld_begin)
    run._r.append(instr)
    run._r.append(fld_sep)
    run._r.append(fld_end)


def _clear_header_or_footer(hf) -> None:
    for paragraph in list(hf.paragraphs):
        p = paragraph._element
        p.getparent().remove(p)
    for table in list(hf.tables):
        t = table._element
        t.getparent().remove(t)


def _configure_section_chrome(
    doc: Document,
    *,
    title: str,
    document_type: str,
    footer_note: str,
    logo_path: Path,
    branding: ArcadisBranding = ARCADIS_BRANDING,
) -> None:
    """Populate header (Arcadis logo + metadata) and footer (note + Page X of Y) on all sections."""
    orange_rgb = _rgb(branding.primary_orange_rgb)
    muted_rgb = _rgb(branding.muted_gray_rgb)

    for section in doc.sections:
        section.page_width = Mm(210)
        section.page_height = Mm(297)
        section.top_margin = Mm(24)
        section.bottom_margin = Mm(20)
        section.left_margin = Mm(18)
        section.right_margin = Mm(18)
        section.header_distance = Mm(9)
        section.footer_distance = Mm(9)

        # Header table: left logo, right doc type + title, orange bottom border
        header = section.header
        header.is_linked_to_previous = False
        _clear_header_or_footer(header)

        htable = header.add_table(rows=1, cols=2, width=Inches(6.85))
        htable.alignment = WD_TABLE_ALIGNMENT.CENTER
        htable.autofit = False
        left_cell, right_cell = htable.rows[0].cells
        left_cell.width = Inches(2.4)
        right_cell.width = Inches(4.45)

        for cell in (left_cell, right_cell):
            cell.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
            _set_cell_margins(cell, top=20, bottom=80, left=0, right=0)
            _set_cell_borders(cell, bottom=(branding.primary_orange_hex, 12))

        lp = left_cell.paragraphs[0]
        lp.paragraph_format.space_before = Pt(0)
        lp.paragraph_format.space_after = Pt(0)
        lp.add_run().add_picture(str(logo_path), height=Inches(0.32))

        rp = right_cell.paragraphs[0]
        rp.alignment = WD_ALIGN_PARAGRAPH.RIGHT
        rp.paragraph_format.space_before = Pt(0)
        rp.paragraph_format.space_after = Pt(0)
        type_run = rp.add_run(document_type.upper() + "\n")
        type_run.bold = True
        type_run.font.name = branding.font_family_sans
        type_run.font.size = Pt(8.5)
        type_run.font.color.rgb = orange_rgb

        short_title = title if len(title) <= 60 else f"{title[:57]}..."
        title_run = rp.add_run(short_title)
        title_run.font.name = branding.font_family_sans
        title_run.font.size = Pt(8.5)
        title_run.font.color.rgb = muted_rgb

        # Footer table: left note + date, right Page X of Y
        footer = section.footer
        footer.is_linked_to_previous = False
        _clear_header_or_footer(footer)

        ftable = footer.add_table(rows=1, cols=2, width=Inches(6.85))
        ftable.alignment = WD_TABLE_ALIGNMENT.CENTER
        ftable.autofit = False
        f_left, f_right = ftable.rows[0].cells
        f_left.width = Inches(5.15)
        f_right.width = Inches(1.7)

        for cell in (f_left, f_right):
            cell.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
            _set_cell_margins(cell, top=80, bottom=20, left=0, right=0)
            _set_cell_borders(cell, top=(branding.border_gray_hex, 6))

        flp = f_left.paragraphs[0]
        flp.paragraph_format.space_before = Pt(0)
        flp.paragraph_format.space_after = Pt(0)
        note_run = flp.add_run(f"{footer_note}  |  {date.today().isoformat()}")
        note_run.font.name = branding.font_family_sans
        note_run.font.size = Pt(8.5)
        note_run.font.color.rgb = muted_rgb

        frp = f_right.paragraphs[0]
        frp.alignment = WD_ALIGN_PARAGRAPH.RIGHT
        frp.paragraph_format.space_before = Pt(0)
        frp.paragraph_format.space_after = Pt(0)
        r1 = frp.add_run("Page ")
        r1.font.name = branding.font_family_sans
        r1.font.size = Pt(8.5)
        r1.font.color.rgb = muted_rgb
        _append_field(frp, "PAGE", font_size_pt=8.5, color=muted_rgb)
        r2 = frp.add_run(" of ")
        r2.font.name = branding.font_family_sans
        r2.font.size = Pt(8.5)
        r2.font.color.rgb = muted_rgb
        _append_field(frp, "NUMPAGES", font_size_pt=8.5, color=muted_rgb)


def _configure_base_styles(doc: Document, branding: ArcadisBranding = ARCADIS_BRANDING) -> None:
    normal = doc.styles["Normal"]
    normal.font.name = branding.font_family_sans
    normal.font.size = Pt(10.5)
    normal.font.color.rgb = _rgb(branding.charcoal_rgb)
    normal.paragraph_format.space_after = Pt(6)
    normal.paragraph_format.line_spacing = 1.2

    h1 = doc.styles["Heading 1"]
    h1.font.name = branding.font_family_sans
    h1.font.size = Pt(14)
    h1.font.bold = True
    h1.font.color.rgb = _rgb(branding.charcoal_rgb)
    h1.paragraph_format.space_before = Pt(12)
    h1.paragraph_format.space_after = Pt(4)

    h2 = doc.styles["Heading 2"]
    h2.font.name = branding.font_family_sans
    h2.font.size = Pt(11.5)
    h2.font.bold = True
    h2.font.color.rgb = _rgb(branding.primary_orange_rgb)
    h2.paragraph_format.space_before = Pt(8)
    h2.paragraph_format.space_after = Pt(3)


def build_arcadis_docx_base(
    output_path: str | Path = DEFAULT_DOCX_BASE_PATH,
    logo_path: str | Path | None = None,
    branding: ArcadisBranding = ARCADIS_BRANDING,
) -> Path:
    """Create and save the reusable Arcadis base .docx template file."""
    target = Path(output_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    resolved_logo = get_logo_path(logo_path)

    doc = Document()
    _configure_base_styles(doc, branding=branding)
    _configure_section_chrome(
        doc,
        title="Arcadis Document Template",
        document_type="Briefing Report",
        footer_note=branding.default_footer_note,
        logo_path=resolved_logo,
        branding=branding,
    )
    doc.save(str(target))
    return target


class ArcadisDocxTemplate:
    """Reusable Arcadis-branded DOCX builder wrapping python-docx and arcadis_base.docx."""

    def __init__(
        self,
        title: str = "Arcadis Analytical Brief",
        subtitle: str = "",
        document_type: str = "Briefing Report",
        footer_note: str = ARCADIS_BRANDING.default_footer_note,
        base_template_path: str | Path | None = DEFAULT_DOCX_BASE_PATH,
        logo_path: str | Path | None = None,
        branding: ArcadisBranding = ARCADIS_BRANDING,
    ) -> None:
        self.title = title
        self.subtitle = subtitle
        self.document_type = document_type
        self.footer_note = footer_note
        self.branding = branding
        self.resolved_logo_path = get_logo_path(logo_path)

        base_path = Path(base_template_path) if base_template_path is not None else None
        if base_path is not None and not base_path.exists():
            build_arcadis_docx_base(base_path, logo_path=self.resolved_logo_path, branding=branding)

        self.doc = Document(str(base_path)) if base_path is not None else Document()
        _configure_base_styles(self.doc, branding=branding)
        _configure_section_chrome(
            self.doc,
            title=self.title,
            document_type=self.document_type,
            footer_note=self.footer_note,
            logo_path=self.resolved_logo_path,
            branding=branding,
        )

    def add_title_block(
        self,
        title: str | None = None,
        subtitle: str | None = None,
        metadata: Sequence[tuple[str, str]] | None = None,
    ) -> None:
        """Add a branded title, subtitle, metadata line, and orange divider."""
        resolved_title = title or self.title
        resolved_subtitle = subtitle if subtitle is not None else self.subtitle

        p_title = self.doc.add_paragraph()
        p_title.paragraph_format.space_before = Pt(2)
        p_title.paragraph_format.space_after = Pt(4)
        run_t = p_title.add_run(resolved_title)
        run_t.bold = True
        run_t.font.name = self.branding.font_family_sans
        run_t.font.size = Pt(20)
        run_t.font.color.rgb = _rgb(self.branding.charcoal_rgb)

        if resolved_subtitle:
            p_sub = self.doc.add_paragraph()
            p_sub.paragraph_format.space_after = Pt(4)
            run_s = p_sub.add_run(resolved_subtitle)
            run_s.font.name = self.branding.font_family_sans
            run_s.font.size = Pt(11)
            run_s.font.color.rgb = _rgb(self.branding.muted_gray_rgb)

        p_rule = self.doc.add_paragraph()
        p_rule.paragraph_format.space_before = Pt(0)
        p_rule.paragraph_format.space_after = Pt(8)
        if metadata:
            for idx, (key, value) in enumerate(metadata):
                if idx > 0:
                    sep = p_rule.add_run("   |   ")
                    sep.font.size = Pt(9)
                    sep.font.color.rgb = _rgb(self.branding.muted_gray_rgb)
                rk = p_rule.add_run(f"{key}: ")
                rk.bold = True
                rk.font.size = Pt(9)
                rk.font.color.rgb = _rgb(self.branding.charcoal_rgb)
                rv = p_rule.add_run(value)
                rv.font.size = Pt(9)
                rv.font.color.rgb = _rgb(self.branding.muted_gray_rgb)
        _set_paragraph_bottom_border(p_rule, self.branding.primary_orange_hex, size=14)

    def add_heading(self, text: str, level: int = 1) -> None:
        """Add a branded heading."""
        self.doc.add_heading(text, level=level)

    def add_paragraph(self, text: str) -> None:
        """Add a body paragraph."""
        p = self.doc.add_paragraph()
        _add_rich_runs(
            p,
            text,
            font_name=self.branding.font_family_sans,
            font_size_pt=10.5,
            color=_rgb(self.branding.charcoal_rgb),
        )

    def add_bullets(self, items: Iterable[str]) -> None:
        """Add styled bullet paragraphs."""
        for item in items:
            p = self.doc.add_paragraph(style="List Bullet")
            p.paragraph_format.space_after = Pt(3)
            _add_rich_runs(
                p,
                item,
                font_name=self.branding.font_family_sans,
                font_size_pt=10.5,
                color=_rgb(self.branding.charcoal_rgb),
            )

    def add_callout(self, title: str, body: str) -> None:
        """Add an Arcadis-tinted callout box with a left orange accent border."""
        table = self.doc.add_table(rows=1, cols=1)
        table.alignment = WD_TABLE_ALIGNMENT.CENTER
        cell = table.rows[0].cells[0]
        cell.width = Inches(6.85)
        _set_cell_shading(cell, self.branding.accent_tint_hex)
        _set_cell_margins(cell, top=120, bottom=120, left=180, right=140)
        _set_cell_borders(cell, left=(self.branding.primary_orange_hex, 24))

        p = cell.paragraphs[0]
        p.paragraph_format.space_after = Pt(2)
        rt = p.add_run(title + "\n")
        rt.bold = True
        rt.font.name = self.branding.font_family_sans
        rt.font.size = Pt(10.5)
        rt.font.color.rgb = _rgb(self.branding.primary_orange_rgb)

        rb = p.add_run(body)
        rb.font.name = self.branding.font_family_sans
        rb.font.size = Pt(10)
        rb.font.color.rgb = _rgb(self.branding.charcoal_rgb)

        spacer = self.doc.add_paragraph()
        spacer.paragraph_format.space_before = Pt(0)
        spacer.paragraph_format.space_after = Pt(4)

    def add_styled_table(
        self,
        headers: Sequence[str],
        rows: Sequence[Sequence[str]],
        col_widths_inches: Sequence[float] | None = None,
    ) -> None:
        """Add a branded table with charcoal header, orange underline, and striped rows."""
        table = self.doc.add_table(rows=1 + len(rows), cols=len(headers))
        table.alignment = WD_TABLE_ALIGNMENT.CENTER
        table.autofit = False

        # Repeat header row on page breaks
        tr_pr = table.rows[0]._tr.get_or_add_trPr()
        tr_pr.append(OxmlElement("w:tblHeader"))

        for col_idx, header_text in enumerate(headers):
            cell = table.rows[0].cells[col_idx]
            if col_widths_inches is not None:
                cell.width = Inches(col_widths_inches[col_idx])
            cell.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
            _set_cell_shading(cell, self.branding.charcoal_hex)
            _set_cell_margins(cell, top=110, bottom=110, left=120, right=120)
            _set_cell_borders(
                cell,
                top=(self.branding.charcoal_hex, 4),
                bottom=(self.branding.primary_orange_hex, 16),
                left=(self.branding.border_gray_hex, 4),
                right=(self.branding.border_gray_hex, 4),
            )
            p = cell.paragraphs[0]
            p.paragraph_format.space_before = Pt(0)
            p.paragraph_format.space_after = Pt(0)
            run = p.add_run(str(header_text))
            run.bold = True
            run.font.name = self.branding.font_family_sans
            run.font.size = Pt(9.5)
            run.font.color.rgb = RGBColor(255, 255, 255)

        for row_idx, row_values in enumerate(rows, start=1):
            bg = self.branding.light_surface_hex if row_idx % 2 == 0 else "#FFFFFF"
            for col_idx, value in enumerate(row_values):
                cell = table.rows[row_idx].cells[col_idx]
                if col_widths_inches is not None:
                    cell.width = Inches(col_widths_inches[col_idx])
                cell.vertical_alignment = WD_ALIGN_VERTICAL.TOP
                _set_cell_shading(cell, bg)
                _set_cell_margins(cell, top=90, bottom=90, left=120, right=120)
                _set_cell_borders(
                    cell,
                    top=(self.branding.border_gray_hex, 4),
                    bottom=(self.branding.border_gray_hex, 4),
                    left=(self.branding.border_gray_hex, 4),
                    right=(self.branding.border_gray_hex, 4),
                )
                p = cell.paragraphs[0]
                p.paragraph_format.space_before = Pt(0)
                p.paragraph_format.space_after = Pt(0)
                run = p.add_run(str(value))
                run.font.name = self.branding.font_family_sans
                run.font.size = Pt(9.5)
                run.font.color.rgb = _rgb(self.branding.charcoal_rgb)

        spacer = self.doc.add_paragraph()
        spacer.paragraph_format.space_before = Pt(0)
        spacer.paragraph_format.space_after = Pt(4)

    def save(self, output_path: str | Path) -> Path:
        """Save the generated DOCX document to output_path."""
        target = Path(output_path)
        target.parent.mkdir(parents=True, exist_ok=True)
        self.doc.save(str(target))
        return target
