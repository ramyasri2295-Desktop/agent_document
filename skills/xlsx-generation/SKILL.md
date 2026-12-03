---
name: xlsx-generation
description: Generate well-structured, styled Excel (.xlsx) workbooks using openpyxl with formatted headers, auto-adjusted column widths, freeze panes, and summary formulas.
---

# XLSX Generation Skill (openpyxl)

## Purpose
Generate structured, analysis-ready Microsoft Excel (`.xlsx`) workbooks from conversation context using **openpyxl** (`openpyxl`) and Arcadis branding colors (`templates/branding.py`).

## Required Library & Assets
- **Library**: `openpyxl` (`Workbook`, `Font`, `PatternFill`, `Alignment`, `Border`, `Side`, `get_column_letter`)
- **Brand Tokens & Logo**: `templates/branding.py` (`ARCADIS_BRANDING`, `get_logo_path`)

## Workbook Formatting Requirements
1. **Multi-Sheet Organization & Arcadis Branding**:
   - Use meaningful sheet names (e.g., `Summary`, `Detailed Data`, `Methodology` or domain-specific tabs <= 31 characters).
   - Place a clean title block at the top of each sheet (Title in bold 14pt charcoal `#1F242B`, subtitle/date in 10pt muted gray `#5A6577`, Arcadis orange `#E76A25` accent bottom border).
   - Embed the Arcadis logo (`openpyxl.drawing.image.Image(str(get_logo_path()))`) neatly in the header area of the `Summary` sheet (resized proportionally, e.g. `height = 36`, `width = 207`) and set print footer (`ws.oddFooter.left.text = ARCADIS_BRANDING.default_footer_note`, `ws.oddFooter.right.text = "Page &P of &N"`).
   - Do not write any `.txt` content files or leave temporary `.py` scripts inside `output/`.
2. **Table Styling**:
   - Table header row: bold white text on Charcoal (`#1F242B`) fill with bottom Arcadis Orange (`#E76A25`) medium border.
   - Data rows: alternating white and light surface (`#F7F8FA`) fill, thin `#D9E0E8` cell borders, `wrap_text=True`, vertical alignment `top` or `center`.
   - Enable `ws.freeze_panes` below the table header row and `ws.auto_filter.ref` across the data range when tabular records are present.
3. **Formulas, Number Formats & Column Widths**:
   - Store numeric values as actual numbers (`int`/`float`), not strings, and apply explicit `number_format` (e.g., `#,##0`, `0.0%`, `0.0`).
   - Use Excel formulas (`=SUM(...)`, `=AVERAGE(...)`, `=COUNT(...)`, `=COUNTA(...)`) for totals/summary metrics rather than hardcoded aggregates where applicable.
   - Auto-compute column widths from cell contents with sensible min/max bounds (e.g., `min_width=12`, `max_width=52`) and adjust row heights for wrapped multi-line text.
4. **Content Preservation**:
   - Preserve all facts, rankings, figures, and qualitative notes from the conversation context accurately.

## Generation Steps (for Code Agent)
1. Save output files under `output/` with a descriptive `.xlsx` filename (e.g., `output/topic_analysis.xlsx`).
2. Write and run a Python script via `execute` using `openpyxl`.
3. Validate the generated `.xlsx` file immediately.

## Validation Rules (Mandatory)
Before returning the file path to the orchestrator, the Code Agent MUST run:
```bash
python -m document_agent.validators output/<filename>.xlsx xlsx
```
Verify:
- Exit code is `0` and JSON output has `"valid": true`.
- `size_bytes > 0`, `details.sheet_count >= 1`, and `details.non_empty_cells > 0`.
