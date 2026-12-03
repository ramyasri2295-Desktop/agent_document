"""Visual browser document viewers for PDF, DOCX, PPTX, and XLSX files."""

from __future__ import annotations

import base64
import html
import json
import math
import re
from pathlib import Path
from typing import Any
from urllib.parse import quote

from openpyxl import load_workbook
from openpyxl.utils import column_index_from_string, get_column_letter
from pptx import Presentation
from pptx.enum.dml import MSO_FILL, MSO_THEME_COLOR
from pptx.enum.shapes import MSO_SHAPE, MSO_SHAPE_TYPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN

from document_agent import config as _config  # noqa: F401  # Ensures PROJECT_ROOT is on sys.path for templates
from templates.branding import ARCADIS_BRANDING

_EMU_PER_INCH = 914400.0
_PX_PER_INCH = 96.0
_PT_TO_PX = 96.0 / 72.0

_PPTX_THEME_FALLBACKS: dict[int, str] = {
    int(MSO_THEME_COLOR.DARK_1): "#1F242B",
    int(MSO_THEME_COLOR.TEXT_1): "#1F242B",
    int(MSO_THEME_COLOR.LIGHT_1): "#FFFFFF",
    int(MSO_THEME_COLOR.BACKGROUND_1): "#FFFFFF",
    int(MSO_THEME_COLOR.DARK_2): "#334155",
    int(MSO_THEME_COLOR.TEXT_2): "#5A6577",
    int(MSO_THEME_COLOR.LIGHT_2): "#F7F8FA",
    int(MSO_THEME_COLOR.BACKGROUND_2): "#F7F8FA",
    int(MSO_THEME_COLOR.ACCENT_1): ARCADIS_BRANDING.primary_orange_hex,
    int(MSO_THEME_COLOR.ACCENT_2): "#1F242B",
    int(MSO_THEME_COLOR.ACCENT_3): "#5A6577",
}

_XLSX_THEME_FALLBACKS: dict[int, str] = {
    0: "#FFFFFF",
    1: "#1F242B",
    2: "#F7F8FA",
    3: "#1F242B",
    4: ARCADIS_BRANDING.primary_orange_hex,
    5: "#2B6CB0",
}


def _emu_to_px(emu: int | float | None) -> float:
    if emu is None:
        return 0.0
    return (float(emu) / _EMU_PER_INCH) * _PX_PER_INCH


def _pptx_color_hex(color_format: Any) -> str | None:
    if color_format is None:
        return None
    try:
        if color_format.rgb is not None:
            return f"#{color_format.rgb}"
    except Exception:
        pass
    try:
        if color_format.theme_color is not None:
            return _PPTX_THEME_FALLBACKS.get(int(color_format.theme_color))
    except Exception:
        pass
    return None


def _pptx_fill_css(fill_format: Any) -> str | None:
    if fill_format is None:
        return None
    try:
        if fill_format.type == MSO_FILL.SOLID:
            return _pptx_color_hex(fill_format.fore_color)
    except Exception:
        pass
    return None


def _pptx_align_css(align: Any) -> str:
    if align == PP_ALIGN.CENTER:
        return "center"
    if align == PP_ALIGN.RIGHT:
        return "right"
    if align == PP_ALIGN.JUSTIFY:
        return "justify"
    return "left"


def _is_dark_hex(hex_color: str | None) -> bool:
    if not hex_color or not hex_color.startswith("#") or len(hex_color) != 7:
        return False
    r, g, b = int(hex_color[1:3], 16), int(hex_color[3:5], 16), int(hex_color[5:7], 16)
    luminance = (0.299 * r + 0.587 * g + 0.114 * b) / 255.0
    return luminance < 0.52


def _pptx_valign_css(anchor: Any) -> str:
    if anchor == MSO_ANCHOR.MIDDLE:
        return "center"
    if anchor == MSO_ANCHOR.BOTTOM:
        return "flex-end"
    return "flex-start"


def _pptx_text_frame_html(text_frame: Any, default_color: str = "#1F242B") -> str:
    parts: list[str] = []
    for para in text_frame.paragraphs:
        align = _pptx_align_css(para.alignment)
        runs_html: list[str] = []
        p_font_size = None
        try:
            if para.font.size is not None:
                p_font_size = para.font.size.pt * _PT_TO_PX
        except Exception:
            pass

        for run in para.runs:
            text = run.text
            if not text:
                continue
            styles: list[str] = []
            try:
                size_px = run.font.size.pt * _PT_TO_PX if run.font.size else p_font_size
                if size_px:
                    styles.append(f"font-size:{size_px:.1f}px")
                if run.font.bold or para.font.bold:
                    styles.append("font-weight:700")
                if run.font.italic or para.font.italic:
                    styles.append("font-style:italic")
                if run.font.underline:
                    styles.append("text-decoration:underline")
                if run.font.name:
                    styles.append(f"font-family:{html.escape(run.font.name)},Segoe UI,sans-serif")
                color = _pptx_color_hex(run.font.color) or _pptx_color_hex(para.font.color) or default_color
                styles.append(f"color:{color}")
            except Exception:
                styles.append(f"color:{default_color}")

            escaped = html.escape(text).replace("\n", "<br>")
            runs_html.append(f"<span style='{';'.join(styles)}'>{escaped}</span>")

        if not runs_html and para.text:
            color = _pptx_color_hex(para.font.color) or default_color
            size_css = f"font-size:{p_font_size:.1f}px;" if p_font_size else ""
            runs_html.append(f"<span style='{size_css}color:{color}'>{html.escape(para.text)}</span>")

        margin_left = (para.level or 0) * 18
        p_style = f"margin:0 0 4px {margin_left}px;text-align:{align};line-height:1.25;"
        parts.append(f"<div style='{p_style}'>{''.join(runs_html) or '&nbsp;'}</div>")
    return "".join(parts)


def _pptx_table_html(shape: Any, left: float, top: float, width: float, height: float) -> str:
    table = shape.table
    total_col_w = sum(col.width for col in table.columns) or 1
    col_pcts = [(col.width / total_col_w) * 100.0 for col in table.columns]
    rows_html: list[str] = [
        f"<div style='position:absolute;left:{left:.1f}px;top:{top:.1f}px;width:{width:.1f}px;height:{height:.1f}px;overflow:hidden;'>"
        "<table style='width:100%;height:100%;border-collapse:collapse;table-layout:fixed;background:#ffffff;'>"
    ]
    rows_html.append("<colgroup>" + "".join(f"<col style='width:{pct:.2f}%'>" for pct in col_pcts) + "</colgroup>")
    for r_idx, row in enumerate(table.rows):
        rows_html.append("<tr>")
        for cell in row.cells:
            bg = _pptx_fill_css(cell.fill) or ("#1F242B" if r_idx == 0 else ("#F7F8FA" if r_idx % 2 == 0 else "#FFFFFF"))
            default_fg = "#FFFFFF" if r_idx == 0 else "#1F242B"
            cell_content = _pptx_text_frame_html(cell.text_frame, default_color=default_fg)
            rows_html.append(
                f"<td style='background:{bg};border:1px solid #D9E0E8;padding:6px 8px;vertical-align:middle;overflow:hidden;'>"
                f"{cell_content}</td>"
            )
        rows_html.append("</tr>")
    rows_html.append("</table></div>")
    return "".join(rows_html)


def _render_pptx_slide_inner(slide: Any, slide_w_px: float, slide_h_px: float) -> str:
    bg_color = _pptx_fill_css(slide.background.fill) or "#FFFFFF"
    elements: list[str] = []

    for shape in slide.shapes:
        left = _emu_to_px(shape.left)
        top = _emu_to_px(shape.top)
        width = max(_emu_to_px(shape.width), 1.0)
        height = max(_emu_to_px(shape.height), 1.0)

        # Picture shape (embedded PNG/JPG such as Arcadis logo or chart)
        if shape.shape_type == MSO_SHAPE_TYPE.PICTURE or hasattr(shape, "image"):
            try:
                blob = shape.image.blob
                ctype = shape.image.content_type or "image/png"
                b64 = base64.b64encode(blob).decode("ascii")
                elements.append(
                    f"<img src='data:{ctype};base64,{b64}' alt='Slide visual' "
                    f"style='position:absolute;left:{left:.1f}px;top:{top:.1f}px;"
                    f"width:{width:.1f}px;height:{height:.1f}px;object-fit:contain;'>"
                )
                continue
            except Exception:
                pass

        if shape.has_table:
            elements.append(_pptx_table_html(shape, left, top, width, height))
            continue

        fill_css = _pptx_fill_css(getattr(shape, "fill", None))
        border_css = ""
        try:
            line = shape.line
            if line is not None and line.fill is not None and line.fill.type == MSO_FILL.SOLID:
                line_color = _pptx_color_hex(line.color) or "#D9E0E8"
                line_px = max((line.width or 12700) / 12700.0, 1.0)
                border_css = f"border:{line_px:.1f}px solid {line_color};"
        except Exception:
            pass

        radius_css = ""
        try:
            if shape.shape_type == MSO_SHAPE_TYPE.AUTO_SHAPE:
                if shape.auto_shape_type == MSO_SHAPE.ROUNDED_RECTANGLE:
                    radius_css = "border-radius:10px;"
                elif shape.auto_shape_type == MSO_SHAPE.OVAL:
                    radius_css = "border-radius:50%;"
        except Exception:
            pass

        bg_css = f"background:{fill_css};" if fill_css else ""
        inner_html = ""
        pad_css = ""
        align_items_css = "flex-start"
        if shape.has_text_frame:
            tf = shape.text_frame
            ml = _emu_to_px(getattr(tf, "margin_left", None) or 91440)
            mr = _emu_to_px(getattr(tf, "margin_right", None) or 91440)
            mt = _emu_to_px(getattr(tf, "margin_top", None) or 45720)
            mb = _emu_to_px(getattr(tf, "margin_bottom", None) or 45720)
            pad_css = f"padding:{mt:.0f}px {mr:.0f}px {mb:.0f}px {ml:.0f}px;"
            align_items_css = _pptx_valign_css(getattr(tf, "vertical_anchor", None))
            default_fg = "#FFFFFF" if _is_dark_hex(fill_css) else "#1F242B"
            inner_html = _pptx_text_frame_html(tf, default_color=default_fg)

        elements.append(
            f"<div style='position:absolute;left:{left:.1f}px;top:{top:.1f}px;"
            f"width:{width:.1f}px;height:{height:.1f}px;{bg_css}{border_css}{radius_css}{pad_css}"
            f"display:flex;flex-direction:column;justify-content:{align_items_css};"
            f"box-sizing:border-box;overflow:hidden;'>{inner_html}</div>"
        )

    return (
        f"<div class='slide-stage' style='width:{slide_w_px:.1f}px;height:{slide_h_px:.1f}px;"
        f"background:{bg_color};position:relative;overflow:hidden;'>"
        f"{''.join(elements)}</div>"
    )


def render_docx_preview_html(file_path: Path) -> str:
    """Render the actual `.docx` binary in-browser with pages, headers, footers, images, and tables via docx-preview."""
    encoded_name = quote(file_path.name)
    safe_name = html.escape(file_path.name)
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <title>{safe_name}</title>
  <style>
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0;
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
      background: #d8dee6;
      color: {ARCADIS_BRANDING.charcoal_hex};
      display: flex;
      flex-direction: column;
      height: 100vh;
    }}
    .toolbar {{
      background: #ffffff;
      border-bottom: 2px solid {ARCADIS_BRANDING.primary_orange_hex};
      padding: 8px 16px;
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 12px;
      font-size: 13px;
      position: sticky;
      top: 0;
      z-index: 10;
    }}
    .controls {{ display: flex; align-items: center; gap: 6px; }}
    .btn {{
      border: 1px solid {ARCADIS_BRANDING.border_gray_hex};
      background: #ffffff;
      color: {ARCADIS_BRANDING.charcoal_hex};
      border-radius: 6px;
      padding: 4px 10px;
      font-size: 12.5px;
      font-weight: 600;
      cursor: pointer;
    }}
    .btn:hover {{ border-color: {ARCADIS_BRANDING.primary_orange_hex}; color: {ARCADIS_BRANDING.primary_orange_hex}; }}
    .scroll-area {{
      flex: 1;
      overflow: auto;
      padding: 20px;
      display: flex;
      justify-content: center;
      align-items: flex-start;
    }}
    #docx-zoom-wrap {{ transform-origin: top center; transition: transform 0.12s ease; }}
    .docx-wrapper {{ background: transparent !important; padding: 0 !important; }}
    .docx-wrapper > section.docx {{
      box-shadow: 0 4px 18px rgba(0, 0, 0, 0.16) !important;
      margin-bottom: 20px !important;
      background: #ffffff !important;
    }}
    .loading {{ padding: 40px; font-size: 14px; color: {ARCADIS_BRANDING.muted_gray_hex}; }}
  </style>
  <script src="/static/vendor/jszip.min.js"></script>
  <script src="/static/vendor/docx-preview.min.js"></script>
</head>
<body>
  <div class="toolbar">
    <div><strong>{safe_name}</strong> &middot; Word Document Viewer</div>
    <div class="controls">
      <button class="btn" type="button" onclick="setZoom(zoom - 0.1)">-</button>
      <span id="zoom-label" style="min-width:46px;text-align:center;font-weight:600;">100%</span>
      <button class="btn" type="button" onclick="setZoom(zoom + 0.1)">+</button>
      <button class="btn" type="button" onclick="setZoom(1.0)">Reset</button>
    </div>
  </div>
  <div class="scroll-area">
    <div id="docx-zoom-wrap">
      <div id="docx-container"><div class="loading">Rendering Word document...</div></div>
    </div>
  </div>
  <script>
    let zoom = 1.0;
    const wrapEl = document.getElementById("docx-zoom-wrap");
    const zoomLabel = document.getElementById("zoom-label");
    function setZoom(next) {{
      zoom = Math.max(0.5, Math.min(2.0, Math.round(next * 100) / 100));
      wrapEl.style.transform = "scale(" + zoom + ")";
      zoomLabel.textContent = Math.round(zoom * 100) + "%";
    }}
    async function loadDocx() {{
      const container = document.getElementById("docx-container");
      try {{
        const res = await fetch("/api/files/{encoded_name}");
        if (!res.ok) throw new Error("HTTP " + res.status);
        const buf = await res.arrayBuffer();
        container.innerHTML = "";
        await window.docx.renderAsync(buf, container, null, {{
          className: "docx",
          inWrapper: true,
          ignoreWidth: false,
          ignoreHeight: false,
          ignoreFonts: false,
          breakPages: true,
          renderHeaders: true,
          renderFooters: true,
          renderFootnotes: true,
          renderEndnotes: true
        }});
      }} catch (err) {{
        container.innerHTML = "<div class='loading'>Failed to render DOCX: " + err.message + "</div>";
      }}
    }}
    loadDocx();
  </script>
</body>
</html>"""


def render_pptx_preview_html(file_path: Path) -> str:
    """Render an actual `.pptx` presentation with positioned slides, graphics, and slide navigation."""
    prs = Presentation(str(file_path))
    slide_w_px = _emu_to_px(prs.slide_width) or 1280.0
    slide_h_px = _emu_to_px(prs.slide_height) or 720.0
    slides = list(prs.slides)
    total = len(slides)
    safe_name = html.escape(file_path.name)

    main_slides_html: list[str] = []
    thumb_items_html: list[str] = []
    for idx, slide in enumerate(slides):
        inner = _render_pptx_slide_inner(slide, slide_w_px, slide_h_px)
        active = " active" if idx == 0 else ""
        main_slides_html.append(
            f"<div class='slide-slot{active}' data-slide='{idx}'>{inner}</div>"
        )
        thumb_items_html.append(
            f"<button type='button' class='thumb-btn{active}' data-slide='{idx}' onclick='goToSlide({idx})'>"
            f"<div class='thumb-frame'><div class='thumb-scale'>{inner}</div></div>"
            f"<div class='thumb-label'>Slide {idx + 1}</div></button>"
        )

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <title>{safe_name}</title>
  <style>
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0;
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
      background: #23272e;
      color: #f8fafc;
      height: 100vh;
      display: flex;
      flex-direction: column;
    }}
    .toolbar {{
      background: #171a1f;
      border-bottom: 2px solid {ARCADIS_BRANDING.primary_orange_hex};
      padding: 8px 16px;
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 12px;
      font-size: 13px;
    }}
    .controls {{ display: flex; align-items: center; gap: 8px; }}
    .btn {{
      border: 1px solid #3f4754;
      background: #2b313a;
      color: #ffffff;
      border-radius: 6px;
      padding: 4px 11px;
      font-size: 12.5px;
      font-weight: 600;
      cursor: pointer;
    }}
    .btn:hover {{ border-color: {ARCADIS_BRANDING.primary_orange_hex}; color: {ARCADIS_BRANDING.primary_orange_hex}; }}
    .deck-shell {{
      flex: 1;
      display: grid;
      grid-template-columns: 184px 1fr;
      min-height: 0;
    }}
    .thumbs {{
      background: #1a1e24;
      border-right: 1px solid #333a45;
      overflow-y: auto;
      padding: 12px 10px;
      display: flex;
      flex-direction: column;
      gap: 10px;
    }}
    .thumb-btn {{
      background: transparent;
      border: 2px solid transparent;
      border-radius: 6px;
      padding: 4px;
      cursor: pointer;
      text-align: left;
      color: #cbd5e1;
    }}
    .thumb-btn.active {{ border-color: {ARCADIS_BRANDING.primary_orange_hex}; background: rgba(231,106,37,0.12); }}
    .thumb-frame {{
      width: 152px;
      height: {152.0 * (slide_h_px / slide_w_px):.1f}px;
      overflow: hidden;
      border-radius: 3px;
      background: #ffffff;
      position: relative;
    }}
    .thumb-scale {{
      transform: scale({152.0 / slide_w_px:.5f});
      transform-origin: top left;
      pointer-events: none;
    }}
    .thumb-label {{ font-size: 11px; margin-top: 4px; text-align: center; font-weight: 600; }}
    .stage-wrap {{
      overflow: auto;
      display: flex;
      align-items: center;
      justify-content: center;
      padding: 20px;
      min-width: 0;
      min-height: 0;
    }}
    .slide-slot {{ display: none; box-shadow: 0 12px 32px rgba(0,0,0,0.45); }}
    .slide-slot.active {{ display: block; }}
    @media (max-width: 720px) {{
      .deck-shell {{ grid-template-columns: 1fr; }}
      .thumbs {{ display: none; }}
    }}
  </style>
</head>
<body>
  <div class="toolbar">
    <div><strong>{safe_name}</strong> &middot; Presentation Viewer</div>
    <div class="controls">
      <button class="btn" type="button" onclick="goToSlide(current - 1)">&larr; Prev</button>
      <span id="slide-counter" style="min-width:86px;text-align:center;font-weight:600;">Slide 1 of {total}</span>
      <button class="btn" type="button" onclick="goToSlide(current + 1)">Next &rarr;</button>
      <button class="btn" type="button" onclick="adjustZoom(-0.1)">-</button>
      <button class="btn" type="button" onclick="resetZoom()">Fit</button>
      <button class="btn" type="button" onclick="adjustZoom(0.1)">+</button>
    </div>
  </div>
  <div class="deck-shell">
    <aside class="thumbs">{''.join(thumb_items_html)}</aside>
    <main class="stage-wrap" id="stage-wrap">{''.join(main_slides_html)}</main>
  </div>
  <script>
    const totalSlides = {total};
    const slideW = {slide_w_px:.2f};
    const slideH = {slide_h_px:.2f};
    let current = 0;
    let manualScale = null;
    const stageWrap = document.getElementById("stage-wrap");
    const counter = document.getElementById("slide-counter");

    function computeFitScale() {{
      const availW = Math.max(stageWrap.clientWidth - 44, 320);
      const availH = Math.max(stageWrap.clientHeight - 44, 200);
      return Math.min(availW / slideW, availH / slideH);
    }}
    function applyScale() {{
      const scale = manualScale !== null ? manualScale : computeFitScale();
      const activeSlot = document.querySelector(".slide-slot.active");
      if (!activeSlot) return;
      const stage = activeSlot.firstElementChild;
      activeSlot.style.width = (slideW * scale) + "px";
      activeSlot.style.height = (slideH * scale) + "px";
      stage.style.transform = "scale(" + scale + ")";
      stage.style.transformOrigin = "top left";
    }}
    function goToSlide(idx) {{
      if (totalSlides === 0) return;
      current = Math.max(0, Math.min(totalSlides - 1, idx));
      document.querySelectorAll(".slide-slot").forEach((el, i) => el.classList.toggle("active", i === current));
      document.querySelectorAll(".thumb-btn").forEach((el, i) => el.classList.toggle("active", i === current));
      counter.textContent = "Slide " + (current + 1) + " of " + totalSlides;
      applyScale();
    }}
    function adjustZoom(delta) {{
      const base = manualScale !== null ? manualScale : computeFitScale();
      manualScale = Math.max(0.25, Math.min(2.0, base + delta));
      applyScale();
    }}
    function resetZoom() {{
      manualScale = null;
      applyScale();
    }}
    window.addEventListener("resize", applyScale);
    document.addEventListener("keydown", (e) => {{
      if (e.key === "ArrowRight" || e.key === "PageDown") goToSlide(current + 1);
      if (e.key === "ArrowLeft" || e.key === "PageUp") goToSlide(current - 1);
    }});
    applyScale();
  </script>
</body>
</html>"""


def _xlsx_color_hex(color_obj: Any) -> str | None:
    if color_obj is None:
        return None
    try:
        if color_obj.type == "rgb" and color_obj.rgb:
            rgb = str(color_obj.rgb)
            if len(rgb) == 8:
                if rgb.startswith("00"):
                    return None
                return f"#{rgb[2:]}"
            if len(rgb) == 6:
                return f"#{rgb}"
        if color_obj.type == "theme" and color_obj.theme is not None:
            return _XLSX_THEME_FALLBACKS.get(int(color_obj.theme))
    except Exception:
        pass
    return None


def _xlsx_border_side(side: Any) -> str | None:
    if side is None or not side.style:
        return None
    width = {"thin": "1px", "hair": "1px", "medium": "2px", "thick": "3px", "double": "3px"}.get(
        side.style, "1px"
    )
    style = "double" if side.style == "double" else ("dashed" if "dash" in side.style else "solid")
    color = _xlsx_color_hex(side.color) or "#94A3B8"
    return f"{width} {style} {color}"


def _format_excel_number(val: Any, num_fmt: str | None) -> str:
    if val is None:
        return ""
    if isinstance(val, bool):
        return "TRUE" if val else "FALSE"
    if not isinstance(val, (int, float)):
        return str(val)
    fmt = (num_fmt or "").strip()
    if "%" in fmt:
        decimals = fmt.split(".")[1].count("0") if "." in fmt else 0
        return f"{val * 100:.{decimals}f}%"
    if "." in fmt:
        dec_part = fmt.split(".")[1]
        decimals = sum(1 for ch in dec_part if ch in ("0", "#"))
        if "," in fmt:
            return f"{val:,.{decimals}f}"
        return f"{val:.{decimals}f}"
    if "," in fmt:
        return f"{int(round(val)):,}" if float(val).is_integer() else f"{val:,.2f}"
    if float(val).is_integer():
        return str(int(val))
    return f"{val:.2f}"


def _eval_excel_cell(
    wb: Any,
    wb_val: Any,
    sheet_name: str,
    row: int,
    col: int,
    cache: dict[tuple[str, int, int], Any],
    visiting: set[tuple[str, int, int]],
) -> Any:
    key = (sheet_name, row, col)
    if key in cache:
        return cache[key]
    if key in visiting:
        return None
    visiting.add(key)

    ws = wb[sheet_name]
    raw = ws.cell(row=row, column=col).value
    if not isinstance(raw, str) or not raw.startswith("="):
        cache[key] = raw
        visiting.discard(key)
        return raw

    if wb_val is not None and sheet_name in wb_val.sheetnames:
        cached = wb_val[sheet_name].cell(row=row, column=col).value
        if cached is not None:
            cache[key] = cached
            visiting.discard(key)
            return cached

    result = _evaluate_formula_expr(raw[1:].strip(), wb, wb_val, sheet_name, cache, visiting)
    cache[key] = result
    visiting.discard(key)
    return result


def _collect_range_values(
    ref: str,
    wb: Any,
    wb_val: Any,
    default_sheet: str,
    cache: dict[tuple[str, int, int], Any],
    visiting: set[tuple[str, int, int]],
) -> list[Any]:
    ref_clean = ref.strip()
    target_sheet = default_sheet
    if "!" in ref_clean:
        sheet_part, ref_clean = ref_clean.split("!", 1)
        target_sheet = sheet_part.strip().strip("'")
    if target_sheet not in wb.sheetnames:
        return []

    coord_clean = ref_clean.replace("$", "")
    if ":" in coord_clean:
        start_str, end_str = coord_clean.split(":", 1)
        m1 = re.match(r"^([A-Za-z]+)(\d+)$", start_str)
        m2 = re.match(r"^([A-Za-z]+)(\d+)$", end_str)
        if not m1 or not m2:
            return []
        c1, r1 = column_index_from_string(m1.group(1)), int(m1.group(2))
        c2, r2 = column_index_from_string(m2.group(1)), int(m2.group(2))
        vals: list[Any] = []
        for rr in range(min(r1, r2), max(r1, r2) + 1):
            for cc in range(min(c1, c2), max(c1, c2) + 1):
                vals.append(_eval_excel_cell(wb, wb_val, target_sheet, rr, cc, cache, visiting))
        return vals

    m = re.match(r"^([A-Za-z]+)(\d+)$", coord_clean)
    if not m:
        return []
    c, r = column_index_from_string(m.group(1)), int(m.group(2))
    return [_eval_excel_cell(wb, wb_val, target_sheet, r, c, cache, visiting)]


def _evaluate_formula_expr(
    expr: str,
    wb: Any,
    wb_val: Any,
    current_sheet: str,
    cache: dict[tuple[str, int, int], Any],
    visiting: set[tuple[str, int, int]],
) -> Any:
    m_fn = re.match(r"^([A-Z]+)\((.*)\)$", expr.strip(), re.IGNORECASE)
    if m_fn:
        fn = m_fn.group(1).upper()
        args = [a.strip() for a in m_fn.group(2).split(",") if a.strip()]
        if fn in ("SUM", "AVERAGE", "AVG", "MIN", "MAX", "COUNT", "COUNTA"):
            values: list[Any] = []
            for arg in args:
                values.extend(_collect_range_values(arg, wb, wb_val, current_sheet, cache, visiting))
            nums = [float(v) for v in values if isinstance(v, (int, float)) and not isinstance(v, bool)]
            if fn == "SUM":
                return sum(nums)
            if fn in ("AVERAGE", "AVG"):
                return (sum(nums) / len(nums)) if nums else 0
            if fn == "MIN":
                return min(nums) if nums else 0
            if fn == "MAX":
                return max(nums) if nums else 0
            if fn == "COUNT":
                return len(nums)
            if fn == "COUNTA":
                return sum(1 for v in values if v is not None and str(v).strip() != "")
        if fn == "RANK" and len(args) >= 2:
            val_list = _collect_range_values(args[0], wb, wb_val, current_sheet, cache, visiting)
            ref_list = _collect_range_values(args[1], wb, wb_val, current_sheet, cache, visiting)
            target_val = val_list[0] if val_list else None
            order = int(float(args[2])) if len(args) >= 3 else 0
            nums = [float(v) for v in ref_list if isinstance(v, (int, float)) and not isinstance(v, bool)]
            if isinstance(target_val, (int, float)) and nums:
                sorted_nums = sorted(nums, reverse=(order == 0))
                return sorted_nums.index(float(target_val)) + 1

    # Simple arithmetic expression referencing cells (e.g., B5*C5 or B5/C5)
    def _replace_cell(match: re.Match[str]) -> str:
        token = match.group(0)
        vals = _collect_range_values(token, wb, wb_val, current_sheet, cache, visiting)
        val = vals[0] if vals else 0
        if isinstance(val, (int, float)) and not isinstance(val, bool):
            return str(val)
        return "0"

    safe_expr = re.sub(
        r"(?:'[^']+'!|[A-Za-z0-9_]+!)?\$?[A-Za-z]{1,3}\$?\d+",
        _replace_cell,
        expr,
    )
    if re.fullmatch(r"[\d\s+\-*/().]+", safe_expr):
        try:
            val = eval(safe_expr, {"__builtins__": {}}, {})  # noqa: S307
            if isinstance(val, (int, float)) and not math.isnan(val) and not math.isinf(val):
                return val
        except Exception:
            pass
    return f"={expr}"


def render_xlsx_preview_html(file_path: Path) -> str:
    """Render an actual `.xlsx` workbook with Excel grid, styles, merged cells, images, formula bar, and sheet tabs."""
    wb = load_workbook(str(file_path), data_only=False)
    try:
        wb_val = load_workbook(str(file_path), data_only=True)
    except Exception:
        wb_val = None

    eval_cache: dict[tuple[str, int, int], Any] = {}
    visiting: set[tuple[str, int, int]] = set()
    safe_name = html.escape(file_path.name)

    sheet_tabs: list[str] = []
    sheet_panels: list[str] = []

    for s_idx, name in enumerate(wb.sheetnames):
        ws = wb[name]
        active = " active" if s_idx == 0 else ""
        sheet_tabs.append(
            f"<button type='button' class='sheet-tab{active}' onclick='selectSheet({s_idx})'>{html.escape(name)}</button>"
        )

        # Build merged cell lookup
        merge_spans: dict[tuple[int, int], tuple[int, int]] = {}
        hidden_cells: set[tuple[int, int]] = set()
        for rng in ws.merged_cells.ranges:
            merge_spans[(rng.min_row, rng.min_col)] = (
                rng.max_row - rng.min_row + 1,
                rng.max_col - rng.min_col + 1,
            )
            for rr in range(rng.min_row, rng.max_row + 1):
                for cc in range(rng.min_col, rng.max_col + 1):
                    if (rr, cc) != (rng.min_row, rng.min_col):
                        hidden_cells.add((rr, cc))

        max_row = max(ws.max_row or 1, 1)
        max_col = max(ws.max_column or 1, 1)

        # Compute column widths and row heights in px
        col_widths_px: list[int] = []
        for c in range(1, max_col + 1):
            col_letter = get_column_letter(c)
            dim = ws.column_dimensions.get(col_letter)
            w = dim.width if (dim and dim.width) else 13.0
            col_widths_px.append(max(32, min(int(w * 7.5 + 14), 460)))

        row_heights_px: list[int] = []
        for r in range(1, max_row + 1):
            dim = ws.row_dimensions.get(r)
            h = dim.height if (dim and dim.height) else 18.0
            row_heights_px.append(max(22, int(h * _PT_TO_PX + 4)))

        # Position embedded worksheet images (e.g. Arcadis logo)
        images_html: list[str] = []
        for img in getattr(ws, "_images", []):
            try:
                anchor = img.anchor
                anc_from = getattr(anchor, "_from", None)
                anc_col = (anc_from.col + 1) if anc_from is not None else 1
                anc_row = (anc_from.row + 1) if anc_from is not None else 1
                left_px = 46 + sum(col_widths_px[: max(0, anc_col - 1)])
                top_px = 26 + sum(row_heights_px[: max(0, anc_row - 1)])
                raw_bytes = img._data()
                b64 = base64.b64encode(raw_bytes).decode("ascii")
                iw = int(getattr(img, "width", 180) or 180)
                ih = int(getattr(img, "height", 36) or 36)
                images_html.append(
                    f"<img src='data:image/png;base64,{b64}' alt='Worksheet asset' "
                    f"style='position:absolute;left:{left_px}px;top:{top_px}px;"
                    f"width:{iw}px;height:{ih}px;object-fit:contain;pointer-events:none;z-index:3;'>"
                )
            except Exception:
                pass

        # Build spreadsheet grid
        colgroup = "<col style='width:46px'>" + "".join(
            f"<col style='width:{w}px'>" for w in col_widths_px
        )
        header_cells = "<th class='corner-th'></th>" + "".join(
            f"<th class='col-th'>{get_column_letter(c)}</th>" for c in range(1, max_col + 1)
        )

        body_rows: list[str] = []
        for r in range(1, max_row + 1):
            rh = row_heights_px[r - 1]
            tds: list[str] = [f"<th class='row-th' style='height:{rh}px'>{r}</th>"]
            for c in range(1, max_col + 1):
                if (r, c) in hidden_cells:
                    continue
                cell = ws.cell(row=r, column=c)
                raw_val = cell.value
                eval_val = _eval_excel_cell(wb, wb_val, name, r, c, eval_cache, visiting)
                display_val = _format_excel_number(eval_val, cell.number_format)

                styles: list[str] = [f"height:{rh}px"]
                try:
                    if cell.fill and cell.fill.fill_type == "solid":
                        bg = _xlsx_color_hex(cell.fill.fgColor)
                        if bg:
                            styles.append(f"background:{bg}")
                except Exception:
                    pass

                try:
                    font = cell.font
                    if font:
                        if font.name:
                            styles.append(f"font-family:{html.escape(font.name)},Calibri,sans-serif")
                        if font.size:
                            styles.append(f"font-size:{font.size * _PT_TO_PX:.1f}px")
                        if font.bold:
                            styles.append("font-weight:700")
                        if font.italic:
                            styles.append("font-style:italic")
                        fg = _xlsx_color_hex(font.color)
                        if fg:
                            styles.append(f"color:{fg}")
                except Exception:
                    pass

                try:
                    al = cell.alignment
                    if al:
                        if al.horizontal in ("left", "center", "right"):
                            styles.append(f"text-align:{al.horizontal}")
                        elif isinstance(eval_val, (int, float)):
                            styles.append("text-align:right")
                        if al.vertical in ("top", "center", "bottom"):
                            vmap = {"top": "top", "center": "middle", "bottom": "bottom"}
                            styles.append(f"vertical-align:{vmap[al.vertical]}")
                        if al.wrap_text:
                            styles.append("white-space:normal;word-break:break-word")
                        else:
                            styles.append("white-space:nowrap")
                    elif isinstance(eval_val, (int, float)):
                        styles.append("text-align:right")
                except Exception:
                    pass

                try:
                    bdr = cell.border
                    if bdr:
                        for side_name in ("top", "bottom", "left", "right"):
                            css_b = _xlsx_border_side(getattr(bdr, side_name, None))
                            if css_b:
                                styles.append(f"border-{side_name}:{css_b}")
                except Exception:
                    pass

                rowspan, colspan = merge_spans.get((r, c), (1, 1))
                span_attrs = ""
                if rowspan > 1:
                    span_attrs += f" rowspan='{rowspan}'"
                if colspan > 1:
                    span_attrs += f" colspan='{colspan}'"

                coord = f"{get_column_letter(c)}{r}"
                formula_attr = html.escape(str(raw_val) if raw_val is not None else "")
                tds.append(
                    f"<td{span_attrs} data-coord='{coord}' data-raw='{formula_attr}' "
                    f"onclick='selectCell(this)' style='{';'.join(styles)}'>"
                    f"{html.escape(display_val)}</td>"
                )
            body_rows.append(f"<tr>{''.join(tds)}</tr>")

        sheet_panels.append(
            f"<div class='sheet-panel{active}' id='sheet-{s_idx}'>"
            f"<div class='sheet-canvas' style='position:relative;display:inline-block;'>"
            f"{''.join(images_html)}"
            f"<table class='excel-grid'><colgroup>{colgroup}</colgroup>"
            f"<thead><tr>{header_cells}</tr></thead>"
            f"<tbody>{''.join(body_rows)}</tbody></table></div></div>"
        )

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <title>{safe_name}</title>
  <style>
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0;
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Calibri, sans-serif;
      background: #f1f5f9;
      color: {ARCADIS_BRANDING.charcoal_hex};
      height: 100vh;
      display: flex;
      flex-direction: column;
    }}
    .toolbar {{
      background: #ffffff;
      border-bottom: 2px solid {ARCADIS_BRANDING.primary_orange_hex};
      padding: 7px 14px;
      display: flex;
      align-items: center;
      justify-content: space-between;
      font-size: 13px;
    }}
    .formula-bar {{
      background: #ffffff;
      border-bottom: 1px solid {ARCADIS_BRANDING.border_gray_hex};
      padding: 5px 12px;
      display: flex;
      align-items: center;
      gap: 8px;
      font-size: 12.5px;
    }}
    .name-box {{
      min-width: 58px;
      text-align: center;
      font-weight: 700;
      padding: 3px 8px;
      border: 1px solid {ARCADIS_BRANDING.border_gray_hex};
      border-radius: 4px;
      background: #f8fafc;
    }}
    .fx-label {{ font-style: italic; font-weight: 700; color: {ARCADIS_BRANDING.muted_gray_hex}; }}
    .fx-value {{
      flex: 1;
      padding: 3px 8px;
      border: 1px solid {ARCADIS_BRANDING.border_gray_hex};
      border-radius: 4px;
      background: #ffffff;
      font-family: Consolas, monospace;
      font-size: 12px;
      white-space: nowrap;
      overflow: hidden;
      text-overflow: ellipsis;
    }}
    .sheet-viewport {{
      flex: 1;
      overflow: auto;
      background: #ffffff;
      position: relative;
    }}
    .sheet-panel {{ display: none; }}
    .sheet-panel.active {{ display: block; }}
    table.excel-grid {{
      border-collapse: collapse;
      table-layout: fixed;
      background: #ffffff;
      font-size: 12.5px;
    }}
    .corner-th, .col-th, .row-th {{
      background: #f1f5f9;
      color: #475569;
      font-weight: 600;
      font-size: 11.5px;
      border: 1px solid #cbd5e1;
      text-align: center;
      user-select: none;
    }}
    .col-th {{ height: 26px; position: sticky; top: 0; z-index: 4; }}
    .row-th {{ position: sticky; left: 0; z-index: 4; }}
    .corner-th {{ height: 26px; position: sticky; top: 0; left: 0; z-index: 5; }}
    table.excel-grid td {{
      border: 1px solid #e2e8f0;
      padding: 3px 6px;
      cursor: cell;
      vertical-align: middle;
    }}
    table.excel-grid td.selected {{
      outline: 2px solid {ARCADIS_BRANDING.primary_orange_hex};
      outline-offset: -2px;
    }}
    .tabs-bar {{
      background: #f8fafc;
      border-top: 1px solid {ARCADIS_BRANDING.border_gray_hex};
      padding: 6px 12px;
      display: flex;
      gap: 6px;
      overflow-x: auto;
    }}
    .sheet-tab {{
      border: 1px solid {ARCADIS_BRANDING.border_gray_hex};
      background: #ffffff;
      color: {ARCADIS_BRANDING.charcoal_hex};
      border-radius: 5px;
      padding: 5px 14px;
      font-size: 12.5px;
      font-weight: 600;
      cursor: pointer;
    }}
    .sheet-tab.active {{
      background: {ARCADIS_BRANDING.primary_orange_hex};
      color: #ffffff;
      border-color: {ARCADIS_BRANDING.primary_orange_hex};
    }}
  </style>
</head>
<body>
  <div class="toolbar">
    <div><strong>{safe_name}</strong> &middot; Spreadsheet Viewer</div>
    <div style="color:{ARCADIS_BRANDING.muted_gray_hex};font-size:12px;">Click any cell to inspect values or formulas</div>
  </div>
  <div class="formula-bar">
    <span class="name-box" id="name-box">A1</span>
    <span class="fx-label">fx</span>
    <span class="fx-value" id="fx-value"></span>
  </div>
  <div class="sheet-viewport">{''.join(sheet_panels)}</div>
  <div class="tabs-bar">{''.join(sheet_tabs)}</div>
  <script>
    function selectSheet(idx) {{
      document.querySelectorAll('.sheet-tab').forEach((b, i) => b.classList.toggle('active', i === idx));
      document.querySelectorAll('.sheet-panel').forEach((p, i) => p.classList.toggle('active', i === idx));
    }}
    function selectCell(td) {{
      document.querySelectorAll('td.selected').forEach(el => el.classList.remove('selected'));
      td.classList.add('selected');
      document.getElementById('name-box').textContent = td.getAttribute('data-coord') || 'A1';
      document.getElementById('fx-value').textContent = td.getAttribute('data-raw') || '';
    }}
  </script>
</body>
</html>"""


def render_document_preview_html(file_path: Path) -> str:
    """Dispatch visual browser viewer rendering by file suffix."""
    ext = file_path.suffix.lower()
    if ext == ".pdf":
        safe_name = html.escape(file_path.name)
        encoded = quote(file_path.name)
        return (
            "<!DOCTYPE html><html lang='en'><head><meta charset='utf-8'>"
            f"<title>{safe_name}</title></head>"
            "<body style='margin:0;height:100vh;overflow:hidden;'>"
            f"<iframe src='/api/files/{encoded}' style='width:100%;height:100%;border:0;'></iframe>"
            "</body></html>"
        )
    if ext == ".docx":
        return render_docx_preview_html(file_path)
    if ext == ".pptx":
        return render_pptx_preview_html(file_path)
    if ext == ".xlsx":
        return render_xlsx_preview_html(file_path)
    raise ValueError(f"Unsupported preview format: {ext!r}")
