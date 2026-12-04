"""Tests for Main Orchestrator -> Read Skill -> Prepare Instructions -> Call Code Agent -> Generate File."""

from __future__ import annotations

import textwrap
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pytest
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_core.tools import BaseTool
from langgraph.checkpoint.memory import MemorySaver
from pydantic import PrivateAttr

from document_agent.config import create_persistent_checkpointer, create_workspace_backend
from document_agent.validators import validate_document
from document_agent.workflow import (
    _detect_implicit_document_request,
    create_code_agent,
    create_langgraph_orchestrator,
    detect_document_request,
    export_conversation_document,
)


def _content_to_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = [
            block.get("text", "") if isinstance(block, dict) else str(block)
            for block in content
        ]
        return "\n".join(p for p in parts if p)
    return str(content or "")


class _ScriptedToolChatModel(BaseChatModel):
    """Deterministic chat model returning scripted AIMessages across turns."""

    responses: list[AIMessage]
    _idx: int = PrivateAttr(default=0)
    _seen_system_prompts: list[str] = PrivateAttr(default_factory=list)
    _seen_messages: list[list[BaseMessage]] = PrivateAttr(default_factory=list)

    @property
    def _llm_type(self) -> str:
        return "scripted-test-model"

    def bind_tools(
        self,
        tools: Sequence[dict[str, Any] | type | Any | BaseTool],
        *,
        tool_choice: str | None = None,
        **kwargs: Any,
    ) -> _ScriptedToolChatModel:
        return self

    def _generate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: Any = None,
        **kwargs: Any,
    ) -> ChatResult:
        self._seen_messages.append(list(messages))
        for msg in messages:
            if msg.type == "system":
                text = _content_to_text(msg.content)
                if text:
                    self._seen_system_prompts.append(text)
        reply = self.responses[min(self._idx, len(self.responses) - 1)]
        self._idx += 1
        return ChatResult(generations=[ChatGeneration(message=reply)])


def test_workspace_backend_ignores_venv_during_glob_and_ls() -> None:
    backend = create_workspace_backend()
    glob_res = backend.glob("**/*.py")
    assert glob_res.error is None
    assert not glob_res.truncated
    paths = [m["path"] for m in (glob_res.matches or [])]
    assert any("workflow.py" in p for p in paths)
    assert not any(".venv" in p for p in paths)

    ls_res = backend.ls("/")
    names = [Path(e["path"]).name for e in (ls_res.entries or [])]
    assert ".venv" not in names


def test_detect_document_request_extracts_canonical_formats() -> None:
    assert detect_document_request("Export as a PDF.") == "pdf"
    assert (
        detect_document_request(
            'from previous result of top 20 heavy traffic in bengaluru "compress it to 3 pages, keep it concise and generate a pdf'
        )
        == "pdf"
    )
    assert detect_document_request("genearte a pdf") == "pdf"
    assert detect_document_request("exprot as docx") == "docx"
    assert detect_document_request("give me a ppt") == "pptx"
    assert detect_document_request("need this in excel") == "xlsx"
    assert detect_document_request("Save as DOCX") == "docx"
    assert detect_document_request("Create a PowerPoint presentation") == "pptx"
    assert detect_document_request("Export as an Excel spreadsheet") == "xlsx"
    assert detect_document_request("What is a PDF?") is None
    assert detect_document_request("Why do people export to Excel?") is None
    combined = (
        "Previous conversation context:\nI asked about pdf earlier.\n\n"
        "User follow-up request:\nExport as a DOCX"
    )
    assert detect_document_request(combined) == "docx"


def test_orchestrator_and_code_agent_compile_without_intermediate_deep_agent() -> None:
    dummy_model = _ScriptedToolChatModel(responses=[AIMessage(content="ok")])
    code_agent = create_code_agent(model=dummy_model)
    orchestrator = create_langgraph_orchestrator(model=dummy_model, code_agent_model=dummy_model)
    assert code_agent is not None
    assert orchestrator is not None
    node_names = set(orchestrator.get_graph().nodes)
    assert {"orchestrator", "qa", "read_skill", "prepare_instructions", "code_agent"}.issubset(node_names)


def test_langgraph_orchestrator_routes_normal_qa_without_calling_code_agent() -> None:
    orchestrator_model = _ScriptedToolChatModel(
        responses=[AIMessage(content="1. Silk Board\n2. KR Puram\n3. Marathahalli\n4. Hebbal\n5. Whitefield")]
    )
    code_agent_model = _ScriptedToolChatModel(responses=[AIMessage(content="should not run")])

    orchestrator = create_langgraph_orchestrator(
        model=orchestrator_model,
        code_agent_model=code_agent_model,
        checkpointer=MemorySaver(),
    )
    result = orchestrator.invoke(
        {"messages": [HumanMessage(content="What are the top 5 congested areas in Bengaluru?")]},
        config={"configurable": {"thread_id": "qa-only"}},
    )

    assert result["route"] == "qa"
    assert result["document_status"] == "completed_qa"
    assert result["output_file"] is None
    assert result["file_uri"] is None
    assert "Silk Board" in result["messages"][-1].content
    assert code_agent_model._idx == 0


def test_multi_turn_orchestrator_reads_skill_prepares_instructions_and_calls_code_agent() -> None:
    """Verify: Turn 1 (Q&A) -> Turn 2 (PDF) -> read_skill -> prepare_instructions -> code_agent -> cleanup."""
    output_filename = "output/test_bengaluru_congestion.pdf"
    script_vpath = "/output/_test_build_pdf.py"
    stray_txt_vpath = "/output/_stray_notes.txt"
    project_root = Path(__file__).resolve().parent.parent
    target_pdf = project_root / output_filename
    target_script = project_root / "output" / "_test_build_pdf.py"
    stray_txt = project_root / "output" / "_stray_notes.txt"
    for p in (target_pdf, target_script, stray_txt):
        if p.exists():
            p.unlink()

    script = textwrap.dedent(
        f"""
        from templates.pdf_template import ArcadisPdfTemplate
        t = ArcadisPdfTemplate(
            title="Top 5 Congested Areas in Bengaluru",
            subtitle="Exported from conversation context",
            document_type="Traffic Analysis",
        )
        story = []
        t.add_title_banner(story, metadata=[("City", "Bengaluru"), ("Source", "Conversation")])
        t.add_heading(story, "Top 5 Congested Areas", level=1)
        t.add_styled_table(
            story,
            headers=["Rank", "Area", "Key Driver"],
            rows=[
                ["1", "Central Silk Board", "ORR & Hosur Road convergence"],
                ["2", "KR Puram", "Tin Factory bottleneck"],
                ["3", "Marathahalli", "IT corridor traffic"],
                ["4", "Hebbal", "Airport highway merge"],
                ["5", "Whitefield", "Tech campus peak volume"],
            ],
            col_widths=[45, 165, 280],
        )
        t.build({output_filename!r}, story)
        """
    ).strip()

    orchestrator_model = _ScriptedToolChatModel(
        responses=[
            AIMessage(content="Top 5 congested areas in Bengaluru: Silk Board, KR Puram, Marathahalli, Hebbal, Whitefield."),
        ]
    )
    code_agent_model = _ScriptedToolChatModel(
        responses=[
            AIMessage(
                content="",
                tool_calls=[
                    {
                        "id": "call_write_script",
                        "name": "write_file",
                        "args": {"file_path": script_vpath, "content": script},
                    },
                    {
                        "id": "call_write_stray",
                        "name": "write_file",
                        "args": {"file_path": stray_txt_vpath, "content": "stray content"},
                    },
                ],
            ),
            AIMessage(
                content="",
                tool_calls=[
                    {
                        "id": "call_exec_build",
                        "name": "execute",
                        "args": {"command": "python output/_test_build_pdf.py"},
                    }
                ],
            ),
            AIMessage(
                content="",
                tool_calls=[
                    {
                        "id": "call_exec_validate",
                        "name": "execute",
                        "args": {"command": f"python -m document_agent.validators {output_filename} pdf"},
                    }
                ],
            ),
            AIMessage(content="Done."),
        ]
    )

    try:
        orchestrator = create_langgraph_orchestrator(
            model=orchestrator_model,
            code_agent_model=code_agent_model,
            project_root=project_root,
            checkpointer=MemorySaver(),
        )
        cfg = {"configurable": {"thread_id": "multi-turn-1"}}

        # Turn 1: Normal Q&A
        qa_state = orchestrator.invoke(
            {"messages": [HumanMessage(content="Find the top 5 congested areas in Bengaluru.")]},
            config=cfg,
        )
        assert qa_state["route"] == "qa"
        assert "Silk Board" in qa_state["messages"][-1].content

        # Turn 2: Document request -> read_skill -> prepare_instructions -> code_agent
        doc_state = orchestrator.invoke(
            {"messages": [HumanMessage(content="Export as a PDF.")]},
            config=cfg,
        )
        assert doc_state["route"] == "document_generation"
        assert doc_state["requested_format"] == "pdf"
        assert doc_state["skill_path"] == "/skills/pdf-generation/SKILL.md"
        assert "ReportLab" in (doc_state["skill_content"] or "")
        assert doc_state["document_status"] == "success"
        assert Path(doc_state["output_file"]) == target_pdf.resolve()
        assert doc_state["file_uri"] == target_pdf.resolve().as_uri()
        assert doc_state["document_result"]["relative_path"] == output_filename
        assert doc_state["document_result"]["file_uri"] == target_pdf.resolve().as_uri()
        assert doc_state["validation"]["valid"] is True
        assert doc_state["validation"]["details"]["image_count"] >= 1

        # Verify stray .py and .txt files inside output/ were cleaned up automatically
        assert not target_script.exists()
        assert not stray_txt.exists()

        # Verify Turn 1 conversation history & skill instructions reached Code Agent directly
        code_agent_prompt = _content_to_text(code_agent_model._seen_messages[0][-1].content)
        assert "Silk Board" in code_agent_prompt
        assert "/skills/pdf-generation/SKILL.md" in code_agent_prompt
        assert "ArcadisPdfTemplate" in code_agent_prompt
    finally:
        for p in (target_pdf, target_script, stray_txt):
            if p.exists():
                p.unlink()


@pytest.mark.parametrize(
    ("fmt", "request_text", "skill_path", "script_body"),
    [
        (
            "docx",
            "Export as a DOCX.",
            "/skills/docx-generation/SKILL.md",
            textwrap.dedent(
                """
                from templates.docx_template import ArcadisDocxTemplate
                t = ArcadisDocxTemplate(title="Branded DOCX Test", subtitle="Arcadis Brief")
                t.add_title_block(metadata=[("Format", "DOCX")])
                t.add_heading("Findings", level=1)
                t.add_paragraph("Preserved context insight for DOCX.")
                t.save("output/test_fmt_docx.docx")
                """
            ).strip(),
        ),
        (
            "pptx",
            "Export as a PPTX.",
            "/skills/pptx-generation/SKILL.md",
            textwrap.dedent(
                """
                from pptx import Presentation
                from pptx.util import Inches, Pt
                from pptx.dml.color import RGBColor
                from templates.branding import ARCADIS_BRANDING, get_logo_path
                prs = Presentation()
                prs.slide_width = Inches(13.333)
                prs.slide_height = Inches(7.5)
                slide = prs.slides.add_slide(prs.slide_layouts[6])
                slide.shapes.add_picture(str(get_logo_path()), Inches(0.6), Inches(0.4), height=Inches(0.45))
                box = slide.shapes.add_textbox(Inches(0.6), Inches(1.4), Inches(11.5), Inches(1.2))
                p = box.text_frame.paragraphs[0]
                run = p.add_run()
                run.text = "Arcadis Branded PPTX Test"
                run.font.size = Pt(28)
                run.font.color.rgb = RGBColor(*ARCADIS_BRANDING.charcoal_rgb)
                slide2 = prs.slides.add_slide(prs.slide_layouts[6])
                box2 = slide2.shapes.add_textbox(Inches(0.6), Inches(1.0), Inches(11.5), Inches(1.2))
                box2.text_frame.text = "Slide 2 content preserved."
                prs.save("output/test_fmt_pptx.pptx")
                """
            ).strip(),
        ),
        (
            "xlsx",
            "Export as an XLSX.",
            "/skills/xlsx-generation/SKILL.md",
            textwrap.dedent(
                """
                from openpyxl import Workbook
                from openpyxl.drawing.image import Image as XLImage
                from openpyxl.styles import Font, PatternFill
                from templates.branding import ARCADIS_BRANDING, get_logo_path
                wb = Workbook()
                ws = wb.active
                ws.title = "Summary"
                img = XLImage(str(get_logo_path()))
                img.height = 36
                img.width = 207
                ws.add_image(img, "A1")
                ws["A4"] = "Metric"
                ws["B4"] = "Value"
                for cell in (ws["A4"], ws["B4"]):
                    cell.font = Font(bold=True, color="FFFFFF")
                    cell.fill = PatternFill("solid", fgColor=ARCADIS_BRANDING.charcoal_hex.lstrip("#"))
                ws["A5"] = "Congested Corridors"
                ws["B5"] = 5
                ws["A6"] = "Total"
                ws["B6"] = "=SUM(B5:B5)"
                ws.oddFooter.left.text = ARCADIS_BRANDING.default_footer_note
                wb.save("output/test_fmt_xlsx.xlsx")
                """
            ).strip(),
        ),
    ],
)
def test_export_conversation_document_supports_docx_pptx_xlsx(
    fmt: str,
    request_text: str,
    skill_path: str,
    script_body: str,
) -> None:
    output_filename = f"output/test_fmt_{fmt}.{fmt}"
    script_vpath = f"/output/_test_build_{fmt}.py"
    project_root = Path(__file__).resolve().parent.parent
    target_file = project_root / output_filename
    target_script = project_root / "output" / f"_test_build_{fmt}.py"
    for p in (target_file, target_script):
        if p.exists():
            p.unlink()

    orchestrator_model = _ScriptedToolChatModel(
        responses=[
            AIMessage(content=f"Generate {output_filename} following {skill_path} and validate it.")
        ]
    )
    code_agent_model = _ScriptedToolChatModel(
        responses=[
            AIMessage(
                content="",
                tool_calls=[
                    {
                        "id": "call_write",
                        "name": "write_file",
                        "args": {"file_path": script_vpath, "content": script_body},
                    }
                ],
            ),
            AIMessage(
                content="",
                tool_calls=[
                    {
                        "id": "call_run",
                        "name": "execute",
                        "args": {"command": f"python output/_test_build_{fmt}.py"},
                    }
                ],
            ),
            AIMessage(
                content="",
                tool_calls=[
                    {
                        "id": "call_validate",
                        "name": "execute",
                        "args": {"command": f"python -m document_agent.validators {output_filename} {fmt}"},
                    }
                ],
            ),
            AIMessage(content=f"Validated {output_filename}."),
        ]
    )

    try:
        result = export_conversation_document(
            previous_conversation="Summarize project metrics and Arcadis branding.",
            follow_up_request=request_text,
            model=orchestrator_model,
            code_agent_model=code_agent_model,
            project_root=project_root,
        )
        assert result.document_status == "success"
        assert result.output_file == target_file.resolve()
        assert result.file_uri == target_file.resolve().as_uri()
        assert result.validation is not None and result.validation.valid
        assert not target_script.exists()

        # Verify Orchestrator read the right skill before calling Code Agent
        code_prompt = _content_to_text(code_agent_model._seen_messages[0][-1].content)
        assert skill_path in code_prompt

        validation = validate_document(target_file, expected_format=fmt)
        assert validation.valid, validation.errors
        if fmt == "docx":
            assert validation.details["header_footer_image_count"] >= 1
    finally:
        for p in (target_file, target_script):
            if p.exists():
                p.unlink()


def test_single_step_run_document_script_tool_generates_and_validates() -> None:
    """Verify Code Agent completes in a single run_document_script call + final reply."""
    output_filename = "output/test_fast_single_step.pdf"
    project_root = Path(__file__).resolve().parent.parent
    target_pdf = project_root / output_filename
    if target_pdf.exists():
        target_pdf.unlink()

    script = textwrap.dedent(
        f"""
        from templates.pdf_template import ArcadisPdfTemplate
        t = ArcadisPdfTemplate(title="Fast Single Step PDF")
        story = []
        t.add_title_banner(story)
        t.add_paragraph(story, "Generated and validated via run_document_script.")
        t.build({output_filename!r}, story)
        """
    ).strip()

    orchestrator_model = _ScriptedToolChatModel(responses=[AIMessage(content="unused")])
    code_agent_model = _ScriptedToolChatModel(
        responses=[
            AIMessage(
                content="",
                tool_calls=[
                    {
                        "id": "call_fast_1",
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
        result = export_conversation_document(
            previous_conversation="Summarize fast single-step document generation.",
            follow_up_request="Export as a PDF.",
            model=orchestrator_model,
            code_agent_model=code_agent_model,
            project_root=project_root,
        )
        assert orchestrator_model._idx == 0
        assert code_agent_model._idx == 2
        assert result.document_status == "success"
        assert result.output_file == target_pdf.resolve()
        assert result.validation is not None and result.validation.valid
    finally:
        if target_pdf.exists():
            target_pdf.unlink()


def _seed_minimal_skills(project_root: Path) -> None:
    for fmt in ("pdf", "docx", "pptx", "xlsx"):
        skill_dir = project_root / "skills" / f"{fmt}-generation"
        skill_dir.mkdir(parents=True, exist_ok=True)
        (skill_dir / "SKILL.md").write_text(
            f"---\nname: {fmt}-generation\ndescription: {fmt}\n---\n# {fmt.upper()} Skill",
            encoding="utf-8",
        )


def test_persistent_checkpointer_preserves_and_retrieves_separate_sessions(tmp_path: Path) -> None:
    """Verify separate sessions persist across restarts and are retrieved dynamically."""
    _seed_minimal_skills(tmp_path)
    (tmp_path / "output").mkdir(parents=True, exist_ok=True)
    assert _detect_implicit_document_request("Compress the previous report to 3 pages.") == "pdf"

    # Session 1: user asks normal Q&A on thread-1 and exits
    saver1 = create_persistent_checkpointer(tmp_path)
    try:
        orch1 = create_langgraph_orchestrator(
            model=_ScriptedToolChatModel(
                responses=[
                    AIMessage(
                        content="Top 20 roads include Outer Ring Road, Hosur Road, Ballari Road, Silk Board, Hebbal."
                    )
                ]
            ),
            code_agent_model=_ScriptedToolChatModel(responses=[AIMessage(content="unused")]),
            project_root=tmp_path,
            checkpointer=saver1,
        )
        s1 = orch1.invoke(
            {"messages": [HumanMessage(content="What are the top 20 heavy traffic areas in Bengaluru?")]},
            config={"configurable": {"thread_id": "session-1"}},
        )
        assert s1["route"] == "qa"
    finally:
        saver1.conn.close()

    # Session 2: brand new SQLite checkpointer & brand new thread-2 references Session 1 dynamically
    compressed_pdf = tmp_path / "output" / "bengaluru_traffic_3pages.pdf"
    script = textwrap.dedent(
        f"""
        from templates.pdf_template import ArcadisPdfTemplate
        t = ArcadisPdfTemplate(title="Top 20 Heavy Traffic Areas in Bengaluru (Concise)")
        story = []
        t.add_title_banner(story)
        t.add_paragraph(story, "Concise 3-page summary of Outer Ring Road, Hosur Road, Ballari Road.")
        t.build({str(compressed_pdf)!r}, story)
        """
    ).strip()

    code_model_2 = _ScriptedToolChatModel(
        responses=[
            AIMessage(
                content="",
                tool_calls=[
                    {
                        "id": "call_run_1",
                        "name": "run_document_script",
                        "args": {
                            "script_code": script,
                            "output_filename": "output/bengaluru_traffic_3pages.pdf",
                            "expected_format": "pdf",
                        },
                    }
                ],
            ),
            AIMessage(content='{"file_path": "output/bengaluru_traffic_3pages.pdf", "file_type": "pdf", "valid": true}'),
        ]
    )
    saver2 = create_persistent_checkpointer(tmp_path)
    try:
        orch2 = create_langgraph_orchestrator(
            model=_ScriptedToolChatModel(responses=[AIMessage(content="unused")]),
            code_agent_model=code_model_2,
            project_root=tmp_path,
            checkpointer=saver2,
        )
        s2 = orch2.invoke(
            {
                "messages": [
                    HumanMessage(
                        content="From the previous Bengaluru traffic results, make it concise, compress it to 3 pages, and generate a PDF."
                    )
                ]
            },
            config={"configurable": {"thread_id": "session-2"}},
        )
        assert s2["route"] == "document_generation"
        assert s2["requested_format"] == "pdf"
        assert s2["retrieved_thread_id"] == "session-1"
        assert s2["document_status"] == "success"
        assert Path(s2["output_file"]) == compressed_pdf.resolve()

        code_prompt = _content_to_text(code_model_2._seen_messages[0][-1].content)
        assert "What are the top 20 heavy traffic areas in Bengaluru?" in code_prompt
        assert "Outer Ring Road, Hosur Road, Ballari Road" in code_prompt
        assert "compress it to 3 pages" in code_prompt
    finally:
        saver2.conn.close()


@pytest.mark.parametrize(
    ("request_text", "expected_fmt", "filename", "script_template"),
    [
        (
            "Generate a PDF from my previous result.",
            "pdf",
            "output/prev_result.pdf",
            """
            from templates.pdf_template import ArcadisPdfTemplate
            t = ArcadisPdfTemplate(title="Previous Result PDF")
            story = []
            t.add_title_banner(story)
            t.add_paragraph(story, "Summary derived from previous conversation.")
            t.build({path!r}, story)
            """,
        ),
        (
            "Compress the previous report to 3 pages.",
            "pdf",
            "output/compressed_report.pdf",
            """
            from templates.pdf_template import ArcadisPdfTemplate
            t = ArcadisPdfTemplate(title="Compressed Report")
            story = []
            t.add_title_banner(story)
            t.add_paragraph(story, "Compressed 3-page report content.")
            t.build({path!r}, story)
            """,
        ),
        (
            "Convert the previous answer into DOCX.",
            "docx",
            "output/prev_answer.docx",
            """
            from templates.docx_template import ArcadisDocxTemplate
            t = ArcadisDocxTemplate(title="Previous Answer DOCX")
            t.add_title_block()
            t.add_paragraph("Converted previous answer into DOCX.")
            t.save({path!r})
            """,
        ),
        (
            "Export the content we discussed earlier as PPTX.",
            "pptx",
            "output/earlier_content.pptx",
            """
            from pptx import Presentation
            from pptx.util import Inches
            from templates.branding import get_logo_path
            prs = Presentation()
            slide = prs.slides.add_slide(prs.slide_layouts[6])
            slide.shapes.add_picture(str(get_logo_path()), Inches(0.5), Inches(0.4), height=Inches(0.4))
            tb = slide.shapes.add_textbox(Inches(0.5), Inches(1.2), Inches(11.0), Inches(1.0))
            tb.text_frame.text = "Content Discussed Earlier"
            prs.save({path!r})
            """,
        ),
        (
            "Export my previous result into an XLSX spreadsheet.",
            "xlsx",
            "output/prev_result.xlsx",
            """
            from openpyxl import Workbook
            from openpyxl.drawing.image import Image as XLImage
            from templates.branding import ARCADIS_BRANDING, get_logo_path
            wb = Workbook()
            ws = wb.active
            ws.title = "Previous"
            img = XLImage(str(get_logo_path()))
            img.height = 36
            img.width = 207
            ws.add_image(img, "A1")
            ws["A4"] = "Item"
            ws["B4"] = "Count"
            ws["A5"] = "Transit Hubs"
            ws["B5"] = 10
            ws["A6"] = "Total"
            ws["B6"] = "=SUM(B5:B5)"
            ws.oddFooter.left.text = ARCADIS_BRANDING.default_footer_note
            wb.save({path!r})
            """,
        ),
    ],
)
def test_cross_session_supports_generic_followups_and_all_formats(
    tmp_path: Path,
    request_text: str,
    expected_fmt: str,
    filename: str,
    script_template: str,
) -> None:
    """Verify generic previous-conversation follow-ups work across restarts for PDF, DOCX, PPTX, XLSX."""
    _seed_minimal_skills(tmp_path)
    (tmp_path / "output").mkdir(parents=True, exist_ok=True)
    target_path = tmp_path / filename

    saver1 = create_persistent_checkpointer(tmp_path)
    try:
        orch1 = create_langgraph_orchestrator(
            model=_ScriptedToolChatModel(
                responses=[AIMessage(content="Prior detailed findings covering transit corridors and demand metrics.")]
            ),
            code_agent_model=_ScriptedToolChatModel(responses=[AIMessage(content="unused")]),
            project_root=tmp_path,
            checkpointer=saver1,
        )
        orch1.invoke(
            {"messages": [HumanMessage(content="Analyze major urban transit demand patterns.")]},
            config={"configurable": {"thread_id": "seed-thread"}},
        )
    finally:
        saver1.conn.close()

    script_code = textwrap.dedent(script_template).strip().format(path=str(target_path))
    code_model = _ScriptedToolChatModel(
        responses=[
            AIMessage(
                content="",
                tool_calls=[
                    {
                        "id": "call_script",
                        "name": "run_document_script",
                        "args": {
                            "script_code": script_code,
                            "output_filename": filename,
                            "expected_format": expected_fmt,
                        },
                    }
                ],
            ),
            AIMessage(
                content=f'{{"file_path": "{filename}", "file_type": "{expected_fmt}", "valid": true}}'
            ),
        ]
    )

    saver2 = create_persistent_checkpointer(tmp_path)
    try:
        orch2 = create_langgraph_orchestrator(
            model=_ScriptedToolChatModel(responses=[AIMessage(content="unused")]),
            code_agent_model=code_model,
            project_root=tmp_path,
            checkpointer=saver2,
        )
        result = orch2.invoke(
            {"messages": [HumanMessage(content=request_text)]},
            config={"configurable": {"thread_id": "followup-thread"}},
        )
        assert result["route"] == "document_generation"
        assert result["requested_format"] == expected_fmt
        assert result["retrieved_thread_id"] == "seed-thread"
        assert result["document_status"] == "success"
        assert Path(result["output_file"]) == target_path.resolve()
        prompt_sent = _content_to_text(code_model._seen_messages[0][-1].content)
        assert "Prior detailed findings covering transit corridors" in prompt_sent
    finally:
        saver2.conn.close()


def test_cross_session_asks_clarification_on_ambiguity_and_refuses_to_invent_missing(tmp_path: Path) -> None:
    """Verify multiple matching threads trigger clarification and missing topics do not hallucinate."""
    _seed_minimal_skills(tmp_path)
    (tmp_path / "output").mkdir(parents=True, exist_ok=True)
    saver = create_persistent_checkpointer(tmp_path)
    code_model = _ScriptedToolChatModel(responses=[AIMessage(content="should not run until disambiguated")])
    try:
        orch = create_langgraph_orchestrator(
            model=_ScriptedToolChatModel(
                responses=[
                    AIMessage(content="Bengaluru heavy traffic junctions: Silk Board and Outer Ring Road."),
                    AIMessage(content="Bengaluru public parks: Cubbon Park and Lalbagh Botanical Garden."),
                ]
            ),
            code_agent_model=code_model,
            project_root=tmp_path,
            checkpointer=saver,
        )
        orch.invoke(
            {"messages": [HumanMessage(content="List heavy traffic spots in Bengaluru")]},
            config={"configurable": {"thread_id": "bengaluru-traffic"}},
        )
        orch.invoke(
            {"messages": [HumanMessage(content="List famous parks in Bengaluru")]},
            config={"configurable": {"thread_id": "bengaluru-parks"}},
        )

        # 1. Missing topic -> refuse cleanly without calling Code Agent or pulling unrelated Bengaluru history
        missing_state = orch.invoke(
            {"messages": [HumanMessage(content="From the previous quantum computing results, generate a PDF.")]},
            config={"configurable": {"thread_id": "missing-session"}},
        )
        assert missing_state["route"] == "clarify"
        assert missing_state["document_status"] == "no_context"
        assert "No matching previous conversation" in missing_state["messages"][-1].content
        assert code_model._idx == 0

        # 2. Ambiguous Bengaluru request -> ask user which one they mean without generating unrelated output
        ambig_state = orch.invoke(
            {"messages": [HumanMessage(content="From the previous Bengaluru results, export as DOCX.")]},
            config={"configurable": {"thread_id": "ambig-session"}},
        )
        assert ambig_state["route"] == "clarify"
        assert ambig_state["document_status"] == "needs_clarification"
        assert len(ambig_state["candidate_thread_ids"]) == 2
        clarify_text = ambig_state["messages"][-1].content
        assert "Which one would you like to use?" in clarify_text
        assert "heavy traffic spots" in clarify_text
        assert "famous parks" in clarify_text
        assert code_model._idx == 0

        # 3. User clarifies with keywords ("traffic") -> routes straight to code_agent with only traffic context
        docx_path = tmp_path / "output" / "chosen_traffic.docx"
        docx_script = textwrap.dedent(
            f"""
            from templates.docx_template import ArcadisDocxTemplate
            t = ArcadisDocxTemplate(title="Selected Bengaluru Traffic")
            t.add_title_block()
            t.add_paragraph("Silk Board and Outer Ring Road.")
            t.save({str(docx_path)!r})
            """
        ).strip()
        code_model_resolved = _ScriptedToolChatModel(
            responses=[
                AIMessage(
                    content="",
                    tool_calls=[
                        {
                            "id": "call_docx",
                            "name": "run_document_script",
                            "args": {
                                "script_code": docx_script,
                                "output_filename": "output/chosen_traffic.docx",
                                "expected_format": "docx",
                            },
                        }
                    ],
                ),
                AIMessage(content='{"file_path": "output/chosen_traffic.docx", "file_type": "docx", "valid": true}'),
            ]
        )
        orch_resolved = create_langgraph_orchestrator(
            model=_ScriptedToolChatModel(responses=[AIMessage(content="unused")]),
            code_agent_model=code_model_resolved,
            project_root=tmp_path,
            checkpointer=saver,
        )
        resolved_state = orch_resolved.invoke(
            {"messages": [HumanMessage(content="traffic")]},
            config={"configurable": {"thread_id": "ambig-session"}},
        )
        assert resolved_state["route"] == "document_generation"
        assert resolved_state["requested_format"] == "docx"
        assert resolved_state["retrieved_thread_id"] == "bengaluru-traffic"
        assert resolved_state["document_status"] == "success"
        prompt_sent = _content_to_text(code_model_resolved._seen_messages[0][-1].content)
        assert "Silk Board" in prompt_sent
        assert "Cubbon Park" not in prompt_sent
    finally:
        saver.conn.close()
