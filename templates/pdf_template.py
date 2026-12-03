"""Reusable ReportLab PDF template with Arcadis branding, logo header/footer, and page numbering."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Iterable, Sequence
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT, TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, StyleSheet1, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas
from reportlab.platypus import (
    Flowable,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

from templates.branding import ARCADIS_BRANDING, ArcadisBranding, get_logo_path, split_bold_spans


def _format_reportlab_rich_text(text: str) -> str:
    """Escape XML special characters while converting inline ``**bold**`` spans to ``<b>...</b>``."""
    return "".join(
        f"<b>{escape(seg)}</b>" if is_bold else escape(seg)
        for seg, is_bold in split_bold_spans(text)
    )


class _NumberedCanvas(canvas.Canvas):
    """Canvas that records page states so 'Page X of Y' can be rendered on every page."""

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self._saved_page_states: list[dict] = []

    def showPage(self) -> None:
        self._saved_page_states.append(dict(self.__dict__))
        self._startPage()

    def save(self) -> None:
        total_pages = len(self._saved_page_states)
        for state in self._saved_page_states:
            self.__dict__.update(state)
            self._draw_page_number(total_pages)
            super().showPage()
        super().save()

    def _draw_page_number(self, total_pages: int) -> None:
        page_width, _ = self._pagesize
        margin_x = getattr(self, "_arcadis_margin_x", 18 * mm)
        footer_y = getattr(self, "_arcadis_footer_text_y", 11 * mm)
        self.saveState()
        self.setFont(ARCADIS_BRANDING.pdf_font_regular, 8)
        self.setFillColor(colors.HexColor(ARCADIS_BRANDING.muted_gray_hex))
        self.drawRightString(page_width - margin_x, footer_y, f"Page {self._pageNumber} of {total_pages}")
        self.restoreState()


def build_arcadis_pdf_styles(branding: ArcadisBranding = ARCADIS_BRANDING) -> StyleSheet1:
    """Create a ReportLab stylesheet aligned with Arcadis brand typography and colors."""
    styles = getSampleStyleSheet()
    orange = colors.HexColor(branding.primary_orange_hex)
    charcoal = colors.HexColor(branding.charcoal_hex)
    muted = colors.HexColor(branding.muted_gray_hex)

    custom_styles = [
        ParagraphStyle(
            name="ArcadisTitle",
            parent=styles["Title"],
            fontName=branding.pdf_font_bold,
            fontSize=20,
            leading=25,
            textColor=charcoal,
            alignment=TA_LEFT,
            spaceAfter=4,
        ),
        ParagraphStyle(
            name="ArcadisSubtitle",
            parent=styles["Normal"],
            fontName=branding.pdf_font_regular,
            fontSize=11,
            leading=15,
            textColor=muted,
            alignment=TA_LEFT,
            spaceAfter=6,
        ),
        ParagraphStyle(
            name="ArcadisMeta",
            parent=styles["Normal"],
            fontName=branding.pdf_font_regular,
            fontSize=8.5,
            leading=12,
            textColor=muted,
            alignment=TA_LEFT,
            spaceAfter=10,
        ),
        ParagraphStyle(
            name="ArcadisHeading1",
            parent=styles["Heading1"],
            fontName=branding.pdf_font_bold,
            fontSize=14,
            leading=18,
            textColor=charcoal,
            spaceBefore=12,
            spaceAfter=6,
            keepWithNext=True,
        ),
        ParagraphStyle(
            name="ArcadisHeading2",
            parent=styles["Heading2"],
            fontName=branding.pdf_font_bold,
            fontSize=11.5,
            leading=15,
            textColor=orange,
            spaceBefore=8,
            spaceAfter=4,
            keepWithNext=True,
        ),
        ParagraphStyle(
            name="ArcadisBody",
            parent=styles["Normal"],
            fontName=branding.pdf_font_regular,
            fontSize=10,
            leading=14.5,
            textColor=charcoal,
            spaceAfter=6,
        ),
        ParagraphStyle(
            name="ArcadisBullet",
            parent=styles["Normal"],
            fontName=branding.pdf_font_regular,
            fontSize=10,
            leading=14,
            textColor=charcoal,
            leftIndent=14,
            bulletIndent=4,
            spaceAfter=4,
        ),
        ParagraphStyle(
            name="ArcadisCalloutTitle",
            parent=styles["Normal"],
            fontName=branding.pdf_font_bold,
            fontSize=10,
            leading=13,
            textColor=orange,
            spaceAfter=3,
        ),
        ParagraphStyle(
            name="ArcadisTableHeader",
            parent=styles["Normal"],
            fontName=branding.pdf_font_bold,
            fontSize=9,
            leading=12,
            textColor=colors.white,
            alignment=TA_LEFT,
        ),
        ParagraphStyle(
            name="ArcadisTableCell",
            parent=styles["Normal"],
            fontName=branding.pdf_font_regular,
            fontSize=9,
            leading=12.5,
            textColor=charcoal,
            alignment=TA_LEFT,
        ),
        ParagraphStyle(
            name="ArcadisTableCellRight",
            parent=styles["Normal"],
            fontName=branding.pdf_font_regular,
            fontSize=9,
            leading=12.5,
            textColor=charcoal,
            alignment=TA_RIGHT,
        ),
    ]
    for style in custom_styles:
        if style.name not in styles:
            styles.add(style)
    return styles


@dataclass
class ArcadisPdfTemplate:
    """Reusable Arcadis-branded PDF report builder using ReportLab Platypus."""

    title: str = "Arcadis Analytical Brief"
    subtitle: str = ""
    author: str = "Arcadis Document Agent"
    document_type: str = "Briefing Report"
    footer_note: str = ARCADIS_BRANDING.default_footer_note
    logo_in_footer: bool = False
    pagesize: tuple[float, float] = A4
    margin_x: float = 18 * mm
    top_margin: float = 28 * mm
    bottom_margin: float = 22 * mm
    logo_path: str | Path | None = None
    branding: ArcadisBranding = ARCADIS_BRANDING
    styles: StyleSheet1 = field(init=False)
    resolved_logo_path: Path = field(init=False)

    def __post_init__(self) -> None:
        self.styles = build_arcadis_pdf_styles(self.branding)
        self.resolved_logo_path = get_logo_path(self.logo_path)

    def _draw_chrome(self, canv: canvas.Canvas, doc: SimpleDocTemplate) -> None:
        """Draw the branded Arcadis header, footer, logo, and separator lines."""
        page_width, page_height = self.pagesize
        orange = colors.HexColor(self.branding.primary_orange_hex)
        muted = colors.HexColor(self.branding.muted_gray_hex)
        border = colors.HexColor(self.branding.border_gray_hex)

        canv._arcadis_margin_x = self.margin_x  # type: ignore[attr-defined]
        canv._arcadis_footer_text_y = 10.5 * mm  # type: ignore[attr-defined]

        canv.saveState()

        # Header logo (or footer logo if configured)
        logo_reader = ImageReader(str(self.resolved_logo_path))
        img_w, img_h = logo_reader.getSize()
        target_h = 8.5 * mm
        target_w = target_h * (img_w / img_h)

        header_line_y = page_height - 20 * mm
        if not self.logo_in_footer:
            canv.drawImage(
                logo_reader,
                self.margin_x,
                page_height - 16.5 * mm,
                width=target_w,
                height=target_h,
                mask="auto",
                preserveAspectRatio=True,
            )

        # Header right-aligned metadata
        canv.setFont(self.branding.pdf_font_bold, 8.5)
        canv.setFillColor(orange)
        canv.drawRightString(page_width - self.margin_x, page_height - 12 * mm, self.document_type.upper())
        canv.setFont(self.branding.pdf_font_regular, 8)
        canv.setFillColor(muted)
        header_title = self.title if len(self.title) <= 58 else f"{self.title[:55]}..."
        canv.drawRightString(page_width - self.margin_x, page_height - 16 * mm, header_title)

        # Header rule
        canv.setStrokeColor(orange)
        canv.setLineWidth(1.2)
        canv.line(self.margin_x, header_line_y, page_width - self.margin_x, header_line_y)

        # Footer rule
        footer_line_y = 16 * mm
        canv.setStrokeColor(border)
        canv.setLineWidth(0.75)
        canv.line(self.margin_x, footer_line_y, page_width - self.margin_x, footer_line_y)

        footer_left_x = self.margin_x
        if self.logo_in_footer:
            f_h = 5.5 * mm
            f_w = f_h * (img_w / img_h)
            canv.drawImage(
                logo_reader,
                footer_left_x,
                9.2 * mm,
                width=f_w,
                height=f_h,
                mask="auto",
                preserveAspectRatio=True,
            )
            footer_left_x += f_w + 4 * mm

        canv.setFont(self.branding.pdf_font_regular, 8)
        canv.setFillColor(muted)
        canv.drawString(footer_left_x, 10.5 * mm, f"{self.footer_note}  |  {date.today().isoformat()}")

        canv.restoreState()

    def create_doc(self, output_path: str | Path) -> SimpleDocTemplate:
        """Instantiate a configured SimpleDocTemplate writing to output_path."""
        target = Path(output_path)
        target.parent.mkdir(parents=True, exist_ok=True)
        return SimpleDocTemplate(
            str(target),
            pagesize=self.pagesize,
            leftMargin=self.margin_x,
            rightMargin=self.margin_x,
            topMargin=self.top_margin,
            bottomMargin=self.bottom_margin,
            title=self.title,
            author=self.author,
        )

    def build(self, output_path: str | Path, story: list[Flowable]) -> Path:
        """Render the Platypus flowable story into a branded PDF file."""
        target = Path(output_path)
        doc = self.create_doc(target)
        doc.build(
            story,
            onFirstPage=self._draw_chrome,
            onLaterPages=self._draw_chrome,
            canvasmaker=_NumberedCanvas,
        )
        return target

    def add_title_banner(
        self,
        story: list[Flowable],
        title: str | None = None,
        subtitle: str | None = None,
        metadata: Sequence[tuple[str, str]] | None = None,
    ) -> None:
        """Append a styled title block with an orange accent bar and optional metadata."""
        resolved_title = title or self.title
        resolved_subtitle = subtitle if subtitle is not None else self.subtitle

        story.append(Paragraph(escape(resolved_title), self.styles["ArcadisTitle"]))
        if resolved_subtitle:
            story.append(Paragraph(escape(resolved_subtitle), self.styles["ArcadisSubtitle"]))
        if metadata:
            meta_text = "   |   ".join(f"<b>{escape(k)}:</b> {escape(v)}" for k, v in metadata)
            story.append(Paragraph(meta_text, self.styles["ArcadisMeta"]))

        # Thin brand accent bar beneath title block
        usable_w = self.pagesize[0] - (2 * self.margin_x)
        accent_bar = Table([[""]], colWidths=[usable_w], rowHeights=[2.2])
        accent_bar.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor(self.branding.primary_orange_hex)),
                    ("TOPPADDING", (0, 0), (-1, -1), 0),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
                ]
            )
        )
        story.append(accent_bar)
        story.append(Spacer(1, 10))

    def add_heading(self, story: list[Flowable], text: str, level: int = 1) -> None:
        """Append a branded section heading (level 1 or 2)."""
        style_name = "ArcadisHeading1" if level == 1 else "ArcadisHeading2"
        story.append(Paragraph(escape(text), self.styles[style_name]))

    def add_paragraph(self, story: list[Flowable], text: str) -> None:
        """Append a standard body paragraph."""
        story.append(Paragraph(_format_reportlab_rich_text(text), self.styles["ArcadisBody"]))

    def add_bullets(self, story: list[Flowable], items: Iterable[str]) -> None:
        """Append bulleted list items with Arcadis orange bullet markers."""
        orange_hex = self.branding.primary_orange_hex
        for item in items:
            story.append(
                Paragraph(
                    f'<font color="{orange_hex}">&#9632;</font>  {_format_reportlab_rich_text(item)}',
                    self.styles["ArcadisBullet"],
                )
            )
        story.append(Spacer(1, 4))

    def add_callout(self, story: list[Flowable], title: str, body: str) -> None:
        """Append a highlighted callout box with an Arcadis orange left border."""
        usable_w = self.pagesize[0] - (2 * self.margin_x)
        content = [
            Paragraph(escape(title), self.styles["ArcadisCalloutTitle"]),
            Paragraph(escape(body), self.styles["ArcadisBody"]),
        ]
        box = Table([[content]], colWidths=[usable_w])
        box.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor(self.branding.accent_tint_hex)),
                    ("LINEBEFORE", (0, 0), (0, -1), 3.5, colors.HexColor(self.branding.primary_orange_hex)),
                    ("LEFTPADDING", (0, 0), (-1, -1), 10),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 10),
                    ("TOPPADDING", (0, 0), (-1, -1), 8),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
                ]
            )
        )
        story.append(Spacer(1, 4))
        story.append(box)
        story.append(Spacer(1, 8))

    def add_styled_table(
        self,
        story: list[Flowable],
        headers: Sequence[str],
        rows: Sequence[Sequence[str]],
        col_widths: Sequence[float] | None = None,
    ) -> None:
        """Append a wrapped, striped, branded data table that repeats headers across page breaks."""
        usable_w = self.pagesize[0] - (2 * self.margin_x)
        if col_widths is None:
            col_widths = [usable_w / max(len(headers), 1)] * len(headers)

        table_data: list[list[Paragraph]] = [
            [Paragraph(escape(str(h)), self.styles["ArcadisTableHeader"]) for h in headers]
        ]
        for row in rows:
            table_data.append(
                [Paragraph(escape(str(cell)), self.styles["ArcadisTableCell"]) for cell in row]
            )

        table = Table(table_data, colWidths=list(col_widths), repeatRows=1)
        table.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor(self.branding.charcoal_hex)),
                    ("LINEBELOW", (0, 0), (-1, 0), 2, colors.HexColor(self.branding.primary_orange_hex)),
                    ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor(self.branding.light_surface_hex)]),
                    ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor(self.branding.border_gray_hex)),
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    ("LEFTPADDING", (0, 0), (-1, -1), 7),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 7),
                    ("TOPPADDING", (0, 0), (-1, -1), 6),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
                ]
            )
        )
        story.append(Spacer(1, 4))
        story.append(table)
        story.append(Spacer(1, 10))
