---
name: pdf-generation
description: Generate formatted, Arcadis-branded PDF documents using ReportLab and the reusable ArcadisPdfTemplate with logo header/footer and page numbering. Use whenever the user requests exporting or creating a PDF report or brief.
---

# PDF Generation Skill (ReportLab)

## Purpose
Generate polished, multi-page PDF documents from conversation context using **ReportLab** (`reportlab`) and the reusable Arcadis PDF template (`templates/pdf_template.py`).

## Required Library & Template Assets
- **Library**: `reportlab` (`SimpleDocTemplate`, `Paragraph`, `Spacer`, `Table`, `TableStyle`)
- **Reusable Template**: `templates/pdf_template.py` (`ArcadisPdfTemplate`)
- **Brand Tokens & Logo**: `templates/branding.py` (`ARCADIS_BRANDING`, `assets/arcadis_logo.png`)

## Document Formatting Requirements
1. **Arcadis Branding & Chrome**:
   - Use `ArcadisPdfTemplate` so every page automatically renders the Arcadis logo (`assets/arcadis_logo.png`) in the header (or footer if `logo_in_footer=True`), an Arcadis orange (`#E76A25`) header rule, footer attribution with date, and `Page X of Y` page numbers.
   - Maintain A4 page layout with standard margins (`18mm` horizontal, `28mm` top, `22mm` bottom).
2. **Typography & Hierarchy**:
   - Title banner via `template.add_title_banner(story, title=..., subtitle=..., metadata=[...])`.
   - Use `template.add_heading(story, text, level=1)` for major sections and `level=2` for subsections.
   - Use `template.add_paragraph(story, text)` for narrative prose and `template.add_bullets(story, items)` for concise key points.
   - Use `template.add_callout(story, title, body)` for executive takeaways or key findings.
3. **Tables & Overflow Prevention**:
   - Use `template.add_styled_table(story, headers, rows, col_widths=...)` so headers repeat across page breaks (`repeatRows=1`) and cell text wraps via `Paragraph`.
   - Escape any raw XML characters (`&`, `<`, `>`) — `ArcadisPdfTemplate` methods handle escaping automatically.
   - Never pass raw long strings directly into a `Table` without wrapping them in `Paragraph`.
4. **Content Preservation**:
   - Preserve all facts, rankings, numbers, and names from the conversation context accurately. Do not omit or fabricate data points.

## Generation Steps (for Code Agent)
1. Save output files under `output/` with a descriptive `.pdf` filename (e.g., `output/topic_brief.pdf`).
2. Write a clean Python script (e.g., in `output/_build_pdf.py` or executed via `python -c` / temporary script that you clean up or keep organized) using:
   ```python
   from pathlib import Path
   from templates.pdf_template import ArcadisPdfTemplate

   template = ArcadisPdfTemplate(
       title="Document Title",
       subtitle="Concise subtitle summarizing scope",
       document_type="Analytical Brief",
   )
   story = []
   template.add_title_banner(
       story,
       metadata=[("Prepared By", "Arcadis Document Agent"), ("Format", "PDF")],
   )
   template.add_heading(story, "1. Executive Summary", level=1)
   template.add_paragraph(story, "...")
   template.add_styled_table(story, headers=[...], rows=[...], col_widths=[...])
   output_path = template.build(Path("output/report.pdf"), story)
   ```
3. Run the script using the workspace Python interpreter via `execute`.
4. Validate the generated PDF immediately (see Validation Rules below).

## Validation Rules (Mandatory)
Before returning the file path to the orchestrator, the Code Agent MUST run:
```bash
python -m document_agent.validators output/<filename>.pdf pdf
```
Verify:
- Exit code is `0` and JSON output has `"valid": true`.
- `size_bytes > 0`, `details.page_count >= 1`, `details.character_count > 0`, and `details.image_count >= 1` (confirming the Arcadis logo rendered).
- Spot-check extracted text with `pypdf.PdfReader` if needed to confirm all conversation facts are present and uncorrupted.
