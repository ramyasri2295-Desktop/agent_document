---
name: pptx-generation
description: Generate structured, executive PowerPoint (.pptx) presentations using python-pptx with Arcadis branding, clean slide hierarchy, data tables, and visual accents.
---

# PPTX Generation Skill (python-pptx)

## Purpose
Generate clean, widescreen (16:9) PowerPoint (`.pptx`) slide decks from conversation context using **python-pptx** (`pptx`) and Arcadis branding tokens (`templates/branding.py`, `assets/arcadis_logo.png`).

## Required Library & Assets
- **Library**: `python-pptx` (`Presentation`, `Inches`, `Pt`, `RGBColor`, `MSO_SHAPE`, `PP_ALIGN`)
- **Brand Tokens & Logo**: `templates/branding.py` (`ARCADIS_BRANDING`, `get_logo_path`)

## Slide Design & Formatting Requirements
1. **Slide Dimensions**:
   - Use 16:9 widescreen dimensions: `prs.slide_width = Inches(13.333)`, `prs.slide_height = Inches(7.5)`.
   - Use blank layout (`prs.slide_layouts[6]`) for full programmatic control over positioning without overlapping placeholder boxes.
2. **Arcadis Visual Consistency**:
   - Primary Orange: `#E76A25` (`RGBColor(231, 106, 37)`)
   - Charcoal: `#1F242B` (`RGBColor(31, 36, 43)`)
   - Muted Slate: `#5A6577` (`RGBColor(90, 101, 119)`)
   - Light Surface: `#F7F8FA` (`RGBColor(247, 248, 250)`)
   - Include `assets/arcadis_logo.png` (via `get_logo_path()`) in the slide header/title area and a consistent Arcadis footer bar (`ARCADIS_BRANDING.default_footer_note`) with slide numbers (`Slide N`) on content slides.
   - Do not write any `.txt` content files or leave temporary `.py` scripts inside `output/`.
3. **Deck Structure**:
   - **Slide 1 (Title Slide)**: Dark charcoal or crisp white hero layout with orange accent bar, Arcadis logo, presentation title, subtitle, and date/metadata.
   - **Slide 2 (Executive Summary / Overview)**: 3–5 concise takeaway bullets or KPI cards summarizing the conversation findings.
   - **Content / Comparison Slides**: Dedicated table slide (styled header row in charcoal/orange, alternating row fills) and/or structured detail cards (2–3 items per slide max to avoid text overflow).
   - **Final Slide (Recommendations / Next Steps)**: Actionable takeaways preserved from context.
4. **Anti-Overlap & Readability Rules**:
   - Enable `text_frame.word_wrap = True` on every text box and table cell.
   - Keep bullet text concise (12–16pt body, 22–28pt slide titles, max ~6 bullets per slide).
   - Never let shapes exceed `slide_width` (`13.333"`) or `slide_height` (`7.5"`).

## Generation Steps (for Code Agent)
1. Save output files under `output/` with a descriptive `.pptx` filename (e.g., `output/topic_presentation.pptx`).
2. Write and run a Python script via `execute` using `python-pptx` and `ARCADIS_BRANDING` / `get_logo_path()`.
3. Validate the generated `.pptx` file immediately.

## Validation Rules (Mandatory)
Before returning the file path to the orchestrator, the Code Agent MUST run:
```bash
python -m document_agent.validators output/<filename>.pptx pptx
```
Verify:
- Exit code is `0` and JSON output has `"valid": true`.
- `size_bytes > 0`, `details.slide_count >= 2`, and `details.text_block_count > 0`.
