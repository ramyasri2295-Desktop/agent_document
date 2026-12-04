"""Tests for dynamic CLI behavior, concise status output, and format detection."""

from __future__ import annotations

from pathlib import Path

from document_agent.cli import (
    _handle_generated_result,
    _state_to_export_result,
    build_parser,
    is_export_request,
)
from document_agent.validators import ValidationResult
from document_agent.workflow import DocumentExportResult


def test_cli_has_no_hardcoded_topic_or_format_defaults() -> None:
    args = build_parser().parse_args([])
    assert args.context is None
    assert args.request is None
    assert args.thread_id is None
    assert args.new_chat is False


def test_is_export_request_detects_all_supported_formats() -> None:
    assert is_export_request("Export as a PDF.")
    assert is_export_request(
        'from previous result of top 20 heavy traffic in bengaluru "compress it to 3 pages, keep it concise and generate a pdf'
    )
    assert is_export_request("pdf")
    assert is_export_request("Export as a DOCX")
    assert is_export_request("Create a PPTX presentation")
    assert is_export_request("Save this as a PPT")
    assert is_export_request("Generate an XLSX spreadsheet")
    assert is_export_request("Download this report as a Word document")
    assert not is_export_request("What are the top 5 renewable energy sources?")
    assert not is_export_request("What is a PDF?")


def test_cli_handle_generated_result_displays_only_status_and_path(capsys, tmp_path: Path) -> None:
    output_dir = tmp_path / "output"
    output_dir.mkdir()
    pdf_file = output_dir / "project_report.pdf"
    pdf_file.write_bytes(b"%PDF-1.4\n%ok\n")

    validation = ValidationResult(
        valid=True,
        file_path=str(pdf_file),
        file_type="pdf",
        size_bytes=len(pdf_file.read_bytes()),
    )
    result = DocumentExportResult(
        response_text="VERY LONG SECRET DOCUMENT CONTENT SUMMARY THAT MUST NOT PRINT",
        messages=[],
        output_dir=output_dir,
        output_file=pdf_file,
        validation=validation,
        document_status="success",
    )

    exit_code = _handle_generated_result(result)
    captured = capsys.readouterr()

    assert exit_code == 0
    assert "Document generated successfully." in captured.out
    assert "File: output/project_report.pdf" in captured.out
    assert f"Link: {pdf_file.resolve().as_uri()}" in captured.out
    assert "Validation: Passed" in captured.out
    assert "VERY LONG SECRET" not in captured.out
    assert "Downloads" not in captured.out


def test_cli_handle_generated_result_displays_concise_failure(capsys, tmp_path: Path) -> None:
    output_dir = tmp_path / "output"
    output_dir.mkdir()
    result = DocumentExportResult(
        response_text="Long agent traceback or prose",
        messages=[],
        output_dir=output_dir,
        output_file=None,
        validation=None,
        document_status="failed",
    )

    exit_code = _handle_generated_result(result)
    captured = capsys.readouterr()

    assert exit_code == 1
    assert captured.out == ""
    assert "Document generation failed" in captured.err


def test_state_to_export_result_reads_structured_document_result(tmp_path: Path) -> None:
    output_dir = tmp_path / "output"
    output_dir.mkdir()
    pdf_file = output_dir / "report.pdf"
    pdf_file.write_bytes(b"%PDF-1.4\n")

    state = {
        "messages": [],
        "document_status": "success",
        "output_file": str(pdf_file),
        "validation": {"valid": True, "file_path": str(pdf_file), "file_type": "pdf", "size_bytes": 9, "details": {}, "errors": []},
        "document_result": {
            "status": "success",
            "format": "pdf",
            "output_file": str(pdf_file),
            "relative_path": "output/report.pdf",
            "validation": {"valid": True, "file_path": str(pdf_file), "file_type": "pdf", "size_bytes": 9, "details": {}, "errors": []},
        },
    }
    res = _state_to_export_result(state, output_dir)
    assert res.output_file == pdf_file
    assert res.file_uri == pdf_file.resolve().as_uri()
    assert res.validation is not None and res.validation.valid
    assert res.document_status == "success"
