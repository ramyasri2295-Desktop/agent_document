"""File validation utilities for generated PDF, DOCX, PPTX, and XLSX documents."""

from __future__ import annotations

import json
import sys
import zipfile
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Callable


@dataclass(slots=True)
class ValidationResult:
    """Structured result returned by document validators."""

    valid: bool
    file_path: str
    file_type: str
    size_bytes: int = 0
    details: dict[str, Any] = field(default_factory=dict)
    errors: list[str] = field(default_factory=list)

    def to_json(self) -> str:
        """Serialize the validation result to formatted JSON."""
        return json.dumps(asdict(self), indent=2)


def _check_base_file(path: Path, expected_ext: str) -> tuple[bool, int, list[str]]:
    """Verify file existence, extension, and non-zero byte size."""
    errors: list[str] = []
    if not path.exists():
        return False, 0, [f"File does not exist: {path}"]
    if not path.is_file():
        return False, 0, [f"Path is not a file: {path}"]
    if path.suffix.lower() != expected_ext:
        errors.append(f"Expected extension {expected_ext}, got {path.suffix.lower() or '<none>'}")
    size_bytes = path.stat().st_size
    if size_bytes <= 0:
        errors.append("File is empty (0 bytes)")
    return len(errors) == 0, size_bytes, errors


def validate_pdf(file_path: str | Path) -> ValidationResult:
    """Validate a PDF file using magic-byte verification and pypdf parsing."""
    from pypdf import PdfReader

    path = Path(file_path)
    ok, size_bytes, errors = _check_base_file(path, ".pdf")
    if not ok:
        return ValidationResult(valid=False, file_path=str(path), file_type="pdf", size_bytes=size_bytes, errors=errors)

    with path.open("rb") as fh:
        header = fh.read(5)
    if header != b"%PDF-":
        errors.append(f"Invalid PDF header signature: {header!r}")
        return ValidationResult(valid=False, file_path=str(path), file_type="pdf", size_bytes=size_bytes, errors=errors)

    try:
        reader = PdfReader(str(path))
        page_count = len(reader.pages)
        if page_count == 0:
            errors.append("PDF contains 0 pages")

        extracted_chunks: list[str] = []
        image_count = 0
        for page in reader.pages:
            extracted_chunks.append((page.extract_text() or "").strip())
            try:
                image_count += len(page.images)
            except Exception:
                pass

        full_text = "\n".join(chunk for chunk in extracted_chunks if chunk)
        if not full_text:
            errors.append("PDF contains no extractable text")

        details = {
            "page_count": page_count,
            "character_count": len(full_text),
            "image_count": image_count,
        }
    except Exception as exc:
        return ValidationResult(
            valid=False,
            file_path=str(path),
            file_type="pdf",
            size_bytes=size_bytes,
            errors=[f"Failed to parse PDF: {exc}"],
        )

    return ValidationResult(
        valid=len(errors) == 0,
        file_path=str(path),
        file_type="pdf",
        size_bytes=size_bytes,
        details=details,
        errors=errors,
    )


def _count_docx_images(doc: Any) -> tuple[int, int]:
    """Count embedded image relationships in the document body and headers/footers."""
    body_images = sum(
        1 for rel in doc.part.rels.values() if "image" in rel.reltype
    )
    hf_images = 0
    for section in doc.sections:
        for hf in (section.header, section.footer, section.first_page_header, section.first_page_footer):
            if hf is not None:
                hf_images += sum(1 for rel in hf.part.rels.values() if "image" in rel.reltype)
    return body_images, hf_images


def validate_docx(file_path: str | Path) -> ValidationResult:
    """Validate a DOCX file using ZIP verification and python-docx parsing."""
    from docx import Document

    path = Path(file_path)
    ok, size_bytes, errors = _check_base_file(path, ".docx")
    if not ok:
        return ValidationResult(valid=False, file_path=str(path), file_type="docx", size_bytes=size_bytes, errors=errors)

    if not zipfile.is_zipfile(path):
        return ValidationResult(
            valid=False,
            file_path=str(path),
            file_type="docx",
            size_bytes=size_bytes,
            errors=["File is not a valid OOXML ZIP container"],
        )

    try:
        doc = Document(str(path))
        paragraph_texts = [p.text.strip() for p in doc.paragraphs if p.text.strip()]
        table_texts = [
            cell.text.strip()
            for table in doc.tables
            for row in table.rows
            for cell in row.cells
            if cell.text.strip()
        ]
        if not paragraph_texts and not table_texts:
            errors.append("DOCX document contains no body text or table content")

        body_images, hf_images = _count_docx_images(doc)
        details = {
            "section_count": len(doc.sections),
            "paragraph_count": len(doc.paragraphs),
            "non_empty_paragraphs": len(paragraph_texts),
            "table_count": len(doc.tables),
            "body_image_count": body_images,
            "header_footer_image_count": hf_images,
        }
    except Exception as exc:
        return ValidationResult(
            valid=False,
            file_path=str(path),
            file_type="docx",
            size_bytes=size_bytes,
            errors=[f"Failed to parse DOCX: {exc}"],
        )

    return ValidationResult(
        valid=len(errors) == 0,
        file_path=str(path),
        file_type="docx",
        size_bytes=size_bytes,
        details=details,
        errors=errors,
    )


def validate_pptx(file_path: str | Path) -> ValidationResult:
    """Validate a PPTX file using ZIP verification and python-pptx parsing."""
    from pptx import Presentation

    path = Path(file_path)
    ok, size_bytes, errors = _check_base_file(path, ".pptx")
    if not ok:
        return ValidationResult(valid=False, file_path=str(path), file_type="pptx", size_bytes=size_bytes, errors=errors)

    if not zipfile.is_zipfile(path):
        return ValidationResult(
            valid=False,
            file_path=str(path),
            file_type="pptx",
            size_bytes=size_bytes,
            errors=["File is not a valid OOXML ZIP container"],
        )

    try:
        prs = Presentation(str(path))
        slide_count = len(prs.slides)
        if slide_count == 0:
            errors.append("PPTX presentation contains 0 slides")

        text_items: list[str] = []
        shape_count = 0
        for slide in prs.slides:
            for shape in slide.shapes:
                shape_count += 1
                if shape.has_text_frame and shape.text_frame.text.strip():
                    text_items.append(shape.text_frame.text.strip())
                if shape.has_table:
                    for row in shape.table.rows:
                        for cell in row.cells:
                            if cell.text.strip():
                                text_items.append(cell.text.strip())

        if not text_items:
            errors.append("PPTX presentation contains no text content")

        details = {
            "slide_count": slide_count,
            "shape_count": shape_count,
            "text_block_count": len(text_items),
        }
    except Exception as exc:
        return ValidationResult(
            valid=False,
            file_path=str(path),
            file_type="pptx",
            size_bytes=size_bytes,
            errors=[f"Failed to parse PPTX: {exc}"],
        )

    return ValidationResult(
        valid=len(errors) == 0,
        file_path=str(path),
        file_type="pptx",
        size_bytes=size_bytes,
        details=details,
        errors=errors,
    )


def validate_xlsx(file_path: str | Path) -> ValidationResult:
    """Validate an XLSX workbook using ZIP verification and openpyxl parsing."""
    from openpyxl import load_workbook

    path = Path(file_path)
    ok, size_bytes, errors = _check_base_file(path, ".xlsx")
    if not ok:
        return ValidationResult(valid=False, file_path=str(path), file_type="xlsx", size_bytes=size_bytes, errors=errors)

    if not zipfile.is_zipfile(path):
        return ValidationResult(
            valid=False,
            file_path=str(path),
            file_type="xlsx",
            size_bytes=size_bytes,
            errors=["File is not a valid OOXML ZIP container"],
        )

    try:
        wb = load_workbook(str(path), data_only=False)
        sheet_names = list(wb.sheetnames)
        if not sheet_names:
            errors.append("XLSX workbook contains 0 sheets")

        non_empty_cells = 0
        sheet_stats: dict[str, dict[str, int]] = {}
        for name in sheet_names:
            ws = wb[name]
            sheet_non_empty = sum(
                1
                for row in ws.iter_rows(values_only=True)
                for value in row
                if value is not None and str(value).strip() != ""
            )
            non_empty_cells += sheet_non_empty
            sheet_stats[name] = {
                "max_row": ws.max_row or 0,
                "max_column": ws.max_column or 0,
                "non_empty_cells": sheet_non_empty,
            }

        if non_empty_cells == 0:
            errors.append("XLSX workbook contains no populated cells")

        details = {
            "sheet_count": len(sheet_names),
            "sheet_names": sheet_names,
            "non_empty_cells": non_empty_cells,
            "sheets": sheet_stats,
        }
    except Exception as exc:
        return ValidationResult(
            valid=False,
            file_path=str(path),
            file_type="xlsx",
            size_bytes=size_bytes,
            errors=[f"Failed to parse XLSX: {exc}"],
        )

    return ValidationResult(
        valid=len(errors) == 0,
        file_path=str(path),
        file_type="xlsx",
        size_bytes=size_bytes,
        details=details,
        errors=errors,
    )


_VALIDATORS: dict[str, Callable[[str | Path], ValidationResult]] = {
    "pdf": validate_pdf,
    "docx": validate_docx,
    "pptx": validate_pptx,
    "xlsx": validate_xlsx,
}


def validate_document(file_path: str | Path, expected_format: str | None = None) -> ValidationResult:
    """Validate a generated document by inferring or matching its format."""
    path = Path(file_path)
    fmt = (expected_format or path.suffix.lstrip(".")).lower()
    validator = _VALIDATORS.get(fmt)
    if validator is None:
        supported = ", ".join(sorted(_VALIDATORS))
        return ValidationResult(
            valid=False,
            file_path=str(path),
            file_type=fmt or "unknown",
            errors=[f"Unsupported document format {fmt!r}. Supported formats: {supported}"],
        )
    return validator(path)


def main(argv: list[str] | None = None) -> int:
    """CLI entry point for validating a document from the command line."""
    args = argv if argv is not None else sys.argv[1:]
    if not args:
        print("Usage: python -m document_agent.validators <file_path> [format]", file=sys.stderr)
        return 2
    file_path = args[0]
    expected_format = args[1] if len(args) > 1 else None
    result = validate_document(file_path, expected_format=expected_format)
    print(result.to_json())
    return 0 if result.valid else 1


if __name__ == "__main__":
    raise SystemExit(main())
