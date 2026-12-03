---
name: docx-generation
description: Generate formatted, Arcadis-branded Word (.docx) documents using python-docx and the reusable ArcadisDocxTemplate / arcadis_base.docx with logo header, footer, and Page X of Y numbering.
---

# DOCX Generation Skill (python-docx)

## Purpose
Generate editable, executive-ready Microsoft Word (`.docx`) documents from conversation context using **python-docx** (`docx`) and the reusable Arcadis DOCX template (`templates/docx_template.py` + `templates/arcadis_base.docx`).

## Required Library & Template Assets
- **Library**: `python-docx` (`Document`, `Inches`, `Pt`, `RGBColor`)
- **Reusable Template**: `templates/docx_template.py` (`ArcadisDocxTemplate`) and `templates/arcadis_base.docx`
- **Brand Tokens & Logo**: `templates/branding.py` (`ARCADIS_BRANDING`, `assets/arcadis_logo.png`)

## Document Formatting Requirements
1. **Arcadis Branding & Chrome**:
   - Instantiate `ArcadisDocxTemplate(title=..., subtitle=..., document_type=...)` which loads `templates/arcadis_base.docx` and configures the header (Arcadis logo `assets/arcadis_logo.png`, orange divider `#E76A25`, document type + title) and footer (confidentiality/date note + dynamic Word `PAGE` of `NUMPAGES` fields).
   - Standard A4 margins (`24mm` top, `20mm` bottom, `18mm` left/right).
2. **Typography & Layout**:
   - Start with `template.add_title_block(metadata=[...])` for the document banner and orange accent divider.
   - Structure sections cleanly with `template.add_heading(text, level=1)` and `level=2`.
   - Use `template.add_paragraph(text)` for prose, `template.add_bullets(items)` for bulleted lists, and `template.add_callout(title, body)` for highlighted takeaways.
3. **Tables**:
   - Use `template.add_styled_table(headers, rows, col_widths_inches=[...])` which applies charcoal header shading (`#1F242B`), orange bottom header border (`#E76A25`), alternating light surface rows (`#F7F8FA`), and repeating header rows (`w:tblHeader`).
   - Ensure column widths sum to ~`6.85` inches to fit cleanly within A4 margins.
4. **Content Preservation**:
   - Preserve every entity, metric, ranking, and explanation from the conversation context accurately.

## Generation Steps (for Code Agent)
1. Save output files under `output/` with a descriptive `.docx` filename (e.g., `output/topic_report.docx`).
2. Generate the document in Python via `execute`:
   ```python
   from pathlib import Path
   from templates.docx_template import ArcadisDocxTemplate

   template = ArcadisDocxTemplate(
       title="Document Title",
       subtitle="Concise subtitle",
       document_type="Analytical Report",
   )
   template.add_title_block(
       metadata=[("Prepared By", "Arcadis Document Agent"), ("Format", "DOCX")],
   )
   template.add_heading("1. Overview", level=1)
   template.add_paragraph("...")
   template.add_styled_table(
       headers=["Rank", "Area", "Summary"],
       rows=[["1", "...", "..."]],
       col_widths_inches=[0.7, 2.0, 4.15],
   )
   output_path = template.save(Path("output/report.docx"))
   ```
3. Validate the generated `.docx` file immediately.

## Validation Rules (Mandatory)
Before returning the file path to the orchestrator, the Code Agent MUST run:
```bash
python -m document_agent.validators output/<filename>.docx docx
```
Verify:
- Exit code is `0` and JSON output has `"valid": true`.
- `size_bytes > 0`, `details.section_count >= 1`, `details.header_footer_image_count >= 1` (confirming the Arcadis logo is embedded in the header/footer), and non-empty body paragraphs/tables.
