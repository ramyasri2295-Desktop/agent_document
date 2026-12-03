"""Tests for FastAPI Web UI, visual viewers (PDF, DOCX, PPTX, XLSX), and inline/download serving."""

from __future__ import annotations

import textwrap
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_core.tools import BaseTool
from openpyxl import Workbook
from openpyxl.drawing.image import Image as XLImage
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.util import Inches, Pt
from pydantic import PrivateAttr

from document_agent.web import create_web_app
from templates.branding import ARCADIS_BRANDING, get_logo_path
from templates.docx_template import ArcadisDocxTemplate
from templates.pdf_template import ArcadisPdfTemplate


class _ScriptedWebModel(BaseChatModel):
    responses: list[AIMessage]
    _idx: int = PrivateAttr(default=0)

    @property
    def _llm_type(self) -> str:
        return "scripted-web-model"

    def bind_tools(
        self,
        tools: Sequence[dict[str, Any] | type | Any | BaseTool],
        *,
        tool_choice: str | None = None,
        **kwargs: Any,
    ) -> _ScriptedWebModel:
        return self

    def _generate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: Any = None,
        **kwargs: Any,
    ) -> ChatResult:
        reply = self.responses[min(self._idx, len(self.responses) - 1)]
        self._idx += 1
        return ChatResult(generations=[ChatGeneration(message=reply)])


def test_web_ui_serves_visual_viewers_for_all_formats_without_modifying_files(tmp_path: Path) -> None:
    output_dir = tmp_path / "output"
    output_dir.mkdir(parents=True)
    (tmp_path / "skills").mkdir()
    (tmp_path / "skills" / "pdf-generation").mkdir()
    (tmp_path / "skills" / "pdf-generation" / "SKILL.md").write_text(
        "---\nname: pdf-generation\ndescription: pdf\n---\n# PDF",
        encoding="utf-8",
    )

    logo_path = str(get_logo_path())

    # PDF
    pdf_path = output_dir / "sample.pdf"
    pdf_t = ArcadisPdfTemplate(title="Web UI PDF")
    story = []
    pdf_t.add_title_banner(story)
    pdf_t.add_paragraph(story, "PDF preview content.")
    pdf_t.build(pdf_path, story)

    # DOCX
    docx_path = output_dir / "sample.docx"
    docx_t = ArcadisDocxTemplate(title="Web UI DOCX")
    docx_t.add_heading("Section One", level=1)
    docx_t.add_paragraph("DOCX preview paragraph.")
    docx_t.save(docx_path)

    # PPTX with Arcadis logo, background shape, styled text, and 2 slides
    pptx_path = output_dir / "sample.pptx"
    prs = Presentation()
    prs.slide_width = Inches(13.333)
    prs.slide_height = Inches(7.5)
    slide1 = prs.slides.add_slide(prs.slide_layouts[6])
    bg = slide1.shapes.add_shape(1, Inches(0), Inches(0), Inches(13.333), Inches(7.5))
    bg.fill.solid()
    bg.fill.fore_color.rgb = RGBColor(*ARCADIS_BRANDING.charcoal_rgb)
    slide1.shapes.add_picture(logo_path, Inches(0.8), Inches(0.5), height=Inches(0.45))
    box1 = slide1.shapes.add_textbox(Inches(0.8), Inches(1.5), Inches(10), Inches(1.5))
    p = box1.text_frame.paragraphs[0]
    run = p.add_run()
    run.text = "PPTX Slide Title"
    run.font.size = Pt(28)
    run.font.color.rgb = RGBColor(255, 255, 255)
    slide2 = prs.slides.add_slide(prs.slide_layouts[6])
    slide2.shapes.add_textbox(Inches(0.8), Inches(1.0), Inches(10), Inches(1.0)).text_frame.text = "Second Slide"
    prs.save(str(pptx_path))

    # XLSX with Arcadis logo, formula, and multiple sheets
    xlsx_path = output_dir / "sample.xlsx"
    wb = Workbook()
    ws = wb.active
    ws.title = "Metrics"
    img = XLImage(logo_path)
    img.height = 36
    img.width = 200
    ws.add_image(img, "A1")
    ws["A4"] = "Corridor"
    ws["B4"] = "Delay"
    ws["A5"] = "Silk Board"
    ws["B5"] = 48
    ws["A6"] = "Total"
    ws["B6"] = "=SUM(B5:B5)"
    ws["A7"] = "Merged Banner"
    ws.merge_cells("A7:B7")
    ws2 = wb.create_sheet("Notes")
    ws2["A1"] = "Methodology"
    wb.save(str(xlsx_path))

    before_bytes = {p.name: p.read_bytes() for p in (pdf_path, docx_path, pptx_path, xlsx_path)}

    dummy = _ScriptedWebModel(responses=[AIMessage(content="ok")])
    app = create_web_app(model=dummy, code_agent_model=dummy, project_root=tmp_path)
    client = TestClient(app)

    ui_html = client.get("/").text
    assert "Document Generation Agent" in ui_html
    assert "Open in New Tab" in ui_html
    assert "Download" in ui_html
    assert client.get("/assets/arcadis_logo.png").status_code == 200
    assert client.get("/static/vendor/jszip.min.js").status_code == 200
    assert client.get("/static/vendor/docx-preview.min.js").status_code == 200

    files_res = client.get("/api/files")
    assert files_res.status_code == 200
    files_by_name = {f["filename"]: f for f in files_res.json()["files"]}
    assert set(files_by_name) == {"sample.pdf", "sample.docx", "sample.pptx", "sample.xlsx"}
    assert files_by_name["sample.pdf"]["download_url"] == "/api/files/sample.pdf?download=1"

    # Inline PDF + Download attachment mode
    pdf_inline = client.get("/api/files/sample.pdf")
    assert pdf_inline.status_code == 200
    assert pdf_inline.headers["content-disposition"].startswith("inline;")
    assert pdf_inline.content.startswith(b"%PDF-")

    pdf_download = client.get("/api/files/sample.pdf?download=1")
    assert pdf_download.status_code == 200
    assert pdf_download.headers["content-disposition"].startswith("attachment;")

    # DOCX uses docx-preview client-side renderer over the original binary
    docx_html = client.get("/api/preview/sample.docx").text
    assert "/static/vendor/docx-preview.min.js" in docx_html
    assert "docx.renderAsync" in docx_html
    assert "/api/files/sample.docx" in docx_html

    # PPTX renders positioned slides, embedded logo image, and slide navigation controls
    pptx_html = client.get("/api/preview/sample.pptx").text
    assert "PPTX Slide Title" in pptx_html
    assert "Slide 1 of 2" in pptx_html
    assert "thumb-btn" in pptx_html
    assert "data:image/png;base64," in pptx_html

    # XLSX renders spreadsheet grid, formula bar, evaluated formula result, logo image, and sheet tabs
    xlsx_html = client.get("/api/preview/sample.xlsx").text
    assert "formula-bar" in xlsx_html
    assert "Silk Board" in xlsx_html
    assert "data-raw='=SUM(B5:B5)'" in xlsx_html
    assert ">48<" in xlsx_html
    assert "sheet-tab" in xlsx_html
    assert "Notes" in xlsx_html
    assert "data:image/png;base64," in xlsx_html

    # Reject path traversal
    assert client.get("/api/files/..%2Fpyproject.toml").status_code in (400, 404)

    # Confirm original files were never modified
    for name, orig in before_bytes.items():
        assert (output_dir / name).read_bytes() == orig


def test_web_chat_handles_qa_and_document_generation() -> None:
    project_root = Path(__file__).resolve().parent.parent
    output_filename = "output/test_web_generated.pdf"
    target_pdf = project_root / output_filename
    if target_pdf.exists():
        target_pdf.unlink()

    script = textwrap.dedent(
        f"""
        from templates.pdf_template import ArcadisPdfTemplate
        t = ArcadisPdfTemplate(title="Web Chat PDF")
        story = []
        t.add_title_banner(story)
        t.add_paragraph(story, "Generated via Web UI.")
        t.build({output_filename!r}, story)
        """
    ).strip()

    orchestrator_model = _ScriptedWebModel(
        responses=[
            AIMessage(content="Electric buses reduce tailpipe emissions and operating costs."),
        ]
    )
    code_agent_model = _ScriptedWebModel(
        responses=[
            AIMessage(
                content="",
                tool_calls=[
                    {
                        "id": "c1",
                        "name": "run_document_script",
                        "args": {
                            "script_code": script,
                            "output_filename": output_filename,
                            "expected_format": "pdf",
                        },
                    }
                ],
            ),
            AIMessage(content=f'{{"file_path": "{output_filename}", "file_type": "pdf", "valid": true}}'),
        ]
    )

    try:
        app = create_web_app(
            model=orchestrator_model,
            code_agent_model=code_agent_model,
            project_root=project_root,
        )
        client = TestClient(app)

        qa_res = client.post("/api/chat", json={"message": "List benefits of electric buses.", "thread_id": "t1"})
        assert qa_res.status_code == 200
        assert qa_res.json()["route"] == "qa"
        assert "Electric buses" in qa_res.json()["reply"]

        doc_res = client.post("/api/chat", json={"message": "Export as a PDF.", "thread_id": "t1"})
        assert doc_res.status_code == 200
        payload = doc_res.json()
        assert payload["route"] == "document_generation"
        assert payload["document"]["status"] == "success"
        assert payload["document"]["filename"] == "test_web_generated.pdf"
        assert payload["document"]["preview_url"] == "/api/files/test_web_generated.pdf"
        assert payload["document"]["download_url"] == "/api/files/test_web_generated.pdf?download=1"
        assert client.get(payload["document"]["preview_url"]).status_code == 200
    finally:
        if target_pdf.exists():
            target_pdf.unlink()
