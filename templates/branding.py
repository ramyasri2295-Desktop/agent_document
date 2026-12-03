"""Shared Arcadis branding constants and asset resolution."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

_BOLD_SPAN_RE = re.compile(r"\*\*(.+?)\*\*")


def split_bold_spans(text: str) -> list[tuple[str, bool]]:
    """Split inline ``**bold**`` markdown spans into ``(segment, is_bold)`` pairs."""
    segments: list[tuple[str, bool]] = []
    pos = 0
    for match in _BOLD_SPAN_RE.finditer(text):
        if match.start() > pos:
            segments.append((text[pos : match.start()], False))
        segments.append((match.group(1), True))
        pos = match.end()
    if pos < len(text) or not segments:
        segments.append((text[pos:], False))
    return segments

PROJECT_ROOT = Path(__file__).resolve().parent.parent
ASSETS_DIR = PROJECT_ROOT / "assets"
TEMPLATES_DIR = PROJECT_ROOT / "templates"
DEFAULT_LOGO_PATH = ASSETS_DIR / "arcadis_logo.png"
DEFAULT_DOCX_BASE_PATH = TEMPLATES_DIR / "arcadis_base.docx"


@dataclass(frozen=True, slots=True)
class ArcadisBranding:
    """Visual identity tokens for Arcadis-branded documents."""

    organization: str = "ARCADIS"
    tagline: str = "Improving Quality of Life"
    primary_orange_hex: str = "#E76A25"
    primary_orange_rgb: tuple[int, int, int] = (231, 106, 37)
    charcoal_hex: str = "#1F242B"
    charcoal_rgb: tuple[int, int, int] = (31, 36, 43)
    muted_gray_hex: str = "#5A6577"
    muted_gray_rgb: tuple[int, int, int] = (90, 101, 119)
    light_surface_hex: str = "#F7F8FA"
    light_surface_rgb: tuple[int, int, int] = (247, 248, 250)
    accent_tint_hex: str = "#FDF3EC"
    accent_tint_rgb: tuple[int, int, int] = (253, 243, 236)
    border_gray_hex: str = "#D9E0E8"
    border_gray_rgb: tuple[int, int, int] = (217, 224, 232)
    font_family_sans: str = "Calibri"
    pdf_font_regular: str = "Helvetica"
    pdf_font_bold: str = "Helvetica-Bold"
    default_footer_note: str = "Confidential | Prepared with Arcadis Document Generation System"


ARCADIS_BRANDING = ArcadisBranding()


def get_logo_path(logo_path: str | Path | None = None) -> Path:
    """Resolve and validate the Arcadis logo asset path."""
    path = Path(logo_path) if logo_path is not None else DEFAULT_LOGO_PATH
    if not path.is_file():
        raise FileNotFoundError(f"Arcadis logo asset not found at: {path}")
    return path
