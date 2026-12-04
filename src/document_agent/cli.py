"""Command-line entry point for the Document Generation Agent System."""

from __future__ import annotations

import argparse
import sys
import uuid
from pathlib import Path
from typing import Any

from langchain_core.messages import HumanMessage

from document_agent.config import create_persistent_checkpointer, load_settings
from document_agent.validators import ValidationResult
from document_agent.workflow import (
    DocumentExportResult,
    create_langgraph_orchestrator,
    detect_document_request,
    export_conversation_document,
)


def build_parser() -> argparse.ArgumentParser:
    """Create the CLI argument parser with no hardcoded topic or format defaults."""
    parser = argparse.ArgumentParser(
        prog="doc-agent",
        description=(
            "Interactive chat and document generation CLI (PDF, DOCX, PPTX, XLSX) "
            "controlled by the LangGraph orchestrator -> Read Skill -> Prepare Instructions -> Code Agent."
        ),
    )
    parser.add_argument(
        "--context",
        default=None,
        help="Optional previous conversation text or topic context. If omitted, starts interactive chat.",
    )
    parser.add_argument(
        "--request",
        default=None,
        help="Optional follow-up export instruction (e.g. 'Export as a PDF.', 'Export as a DOCX.').",
    )
    parser.add_argument(
        "--thread-id",
        default=None,
        help="Optional conversation thread ID. Omit to start a separate session (saved to history on exit).",
    )
    parser.add_argument(
        "--new-chat",
        action="store_true",
        help="Clear previous history on the selected thread ID before starting.",
    )
    parser.add_argument(
        "--model",
        default=None,
        help="Optional LangChain model identifier (e.g., google_genai:gemini-3.5-flash-lite, openai:gpt-4.1).",
    )
    parser.add_argument(
        "--code-agent-model",
        default=None,
        help="Optional model override for the code-agent subagent.",
    )
    parser.add_argument(
        "--debug",
        action="store_true",
        help="Enable LangGraph debug output.",
    )
    return parser


def is_export_request(text: str) -> bool:
    """Return True when the user message asks to export/create a PDF, DOCX, PPTX, or XLSX."""
    return detect_document_request(text) is not None


def _extract_chat_text(content: Any) -> str:
    if isinstance(content, str):
        return content.strip()
    if isinstance(content, list):
        parts = [
            block.get("text", "")
            for block in content
            if isinstance(block, dict) and block.get("type") == "text"
        ]
        return "\n".join(p for p in parts if p).strip()
    return str(content or "").strip()


def _format_display_path(output_file: Path, output_dir: Path) -> str:
    """Format generated file path concisely (e.g. `output/project_report.pdf`)."""
    project_root = output_dir.resolve().parent
    try:
        return output_file.resolve().relative_to(project_root).as_posix()
    except ValueError:
        return str(output_file)


def _handle_generated_result(result: DocumentExportResult) -> int:
    """Display only concise document generation status, file path, access link, and validation outcome."""
    is_valid = (
        result.document_status == "success"
        and result.output_file is not None
        and result.output_file.is_file()
        and result.validation is not None
        and result.validation.valid
    )
    if is_valid and result.output_file is not None:
        display_path = _format_display_path(result.output_file, result.output_dir)
        file_uri = result.file_uri or result.output_file.resolve().as_uri()
        print(
            "\nDocument generated successfully.\n\n"
            f"File: {display_path}\n"
            f"Link: {file_uri}\n\n"
            "Validation: Passed"
        )
        return 0

    if result.output_file is None or not result.output_file.is_file():
        print(
            "\nDocument generation failed: output file could not be created.",
            file=sys.stderr,
        )
        return 1

    reason = (
        "; ".join(result.validation.errors)
        if result.validation is not None and result.validation.errors
        else "unknown validation error"
    )
    print(
        f"\nDocument validation failed: {reason}",
        file=sys.stderr,
    )
    return 1


def _state_to_export_result(state: dict[str, Any], output_dir: Path) -> DocumentExportResult:
    """Construct a structured `DocumentExportResult` from LangGraph orchestrator state."""
    messages = list(state.get("messages", []))
    response_text = _extract_chat_text(messages[-1].content) if messages else ""
    document_result = state.get("document_result")

    raw_path = (
        document_result.get("output_file") if isinstance(document_result, dict) else None
    ) or state.get("output_file")
    output_file = Path(raw_path) if raw_path else None

    raw_validation = (
        document_result.get("validation") if isinstance(document_result, dict) else None
    ) or state.get("validation")
    validation = ValidationResult(**raw_validation) if isinstance(raw_validation, dict) else None

    document_status = (
        document_result.get("status") if isinstance(document_result, dict) else None
    ) or state.get("document_status")

    file_uri = (
        (document_result.get("file_uri") if isinstance(document_result, dict) else None)
        or state.get("file_uri")
        or (output_file.resolve().as_uri() if output_file is not None and output_file.is_file() else None)
    )

    return DocumentExportResult(
        response_text=response_text,
        messages=messages,
        output_dir=output_dir,
        output_file=output_file,
        file_uri=file_uri,
        validation=validation,
        document_status=document_status,
        document_result=document_result if isinstance(document_result, dict) else None,
    )


def _run_interactive_session(args: argparse.Namespace) -> int:
    settings = load_settings(
        orchestrator_model=args.model,
        code_agent_model=args.code_agent_model,
    )
    checkpointer = create_persistent_checkpointer(settings.project_root)
    thread_id = args.thread_id or f"cli-{uuid.uuid4().hex[:8]}"
    try:
        if args.new_chat and args.thread_id:
            checkpointer.delete_thread(thread_id)

        orchestrator = create_langgraph_orchestrator(
            model=args.model,
            code_agent_model=args.code_agent_model,
            project_root=settings.project_root,
            checkpointer=checkpointer,
            debug=args.debug,
        )
        config: dict[str, Any] = {"configurable": {"thread_id": thread_id}}

        if args.context:
            orchestrator.update_state(config, {"messages": [HumanMessage(content=args.context.strip())]})
            print("Loaded provided context. Enter your request, or type 'exit'.")
        else:
            existing_state = orchestrator.get_state(config)
            existing_msgs = existing_state.values.get("messages", []) if existing_state and existing_state.values else []
            print("Document Generation Agent (LangGraph Orchestrator Interactive Mode)")
            if existing_msgs:
                print(
                    f"Resumed conversation ({len(existing_msgs)} saved messages, thread={thread_id}). "
                    "Ask a follow-up, request PDF/DOCX/PPTX/XLSX, type 'new' to reset, or 'exit'.\n"
                )
            else:
                print(
                    "Ask any question, request a document from previous conversations, or ask to export as PDF, DOCX, PPTX, or XLSX. "
                    "Type 'new' to start a separate conversation or 'exit' to quit.\n"
                )

        while True:
            try:
                user_text = input("You: ").strip()
            except EOFError:
                break

            if not user_text:
                continue
            if user_text.lower() in {"exit", "quit", "q"}:
                break
            if user_text.lower() in {"new", "clear", "reset"}:
                thread_id = f"cli-{uuid.uuid4().hex[:8]}"
                config = {"configurable": {"thread_id": thread_id}}
                print("Started a fresh conversation.\n")
                continue

            state = orchestrator.invoke({"messages": [HumanMessage(content=user_text)]}, config=config)

            if state.get("route") == "document_generation":
                export_result = _state_to_export_result(state, settings.output_dir)
                _handle_generated_result(export_result)
                print()
            else:
                messages = state.get("messages", [])
                reply_text = _extract_chat_text(messages[-1].content) if messages else ""
                print(f"\nAssistant:\n{reply_text}\n")

        return 0
    finally:
        checkpointer.conn.close()


def main(argv: list[str] | None = None) -> int:
    """Run the main LangGraph orchestrator in one-shot or interactive mode."""
    args = build_parser().parse_args(argv)
    try:
        if args.context is not None and args.request is not None:
            result = export_conversation_document(
                previous_conversation=args.context,
                follow_up_request=args.request,
                model=args.model,
                code_agent_model=args.code_agent_model,
                debug=args.debug,
            )
            return _handle_generated_result(result)

        if args.request is not None:
            settings = load_settings(
                orchestrator_model=args.model,
                code_agent_model=args.code_agent_model,
            )
            checkpointer = create_persistent_checkpointer(settings.project_root)
            thread_id = args.thread_id or f"cli-{uuid.uuid4().hex[:8]}"
            try:
                if args.new_chat and args.thread_id:
                    checkpointer.delete_thread(thread_id)
                orchestrator = create_langgraph_orchestrator(
                    model=args.model,
                    code_agent_model=args.code_agent_model,
                    project_root=settings.project_root,
                    checkpointer=checkpointer,
                    debug=args.debug,
                )
                state = orchestrator.invoke(
                    {"messages": [HumanMessage(content=args.request.strip())]},
                    config={"configurable": {"thread_id": thread_id}},
                )
            finally:
                checkpointer.conn.close()
            if state.get("route") == "document_generation":
                return _handle_generated_result(_state_to_export_result(state, settings.output_dir))
            messages = state.get("messages", [])
            print(_extract_chat_text(messages[-1].content) if messages else "")
            return 1 if state.get("route") == "clarify" else 0

        return _run_interactive_session(args)
    except Exception as exc:
        print(f"Error running document generation agent: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
