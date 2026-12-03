"""Main LangGraph Orchestrator -> Read Skill -> Prepare Instructions -> Call Code Agent workflow."""

from __future__ import annotations

import difflib
import json
import re
import tempfile
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Annotated, Any, Literal, Sequence, TypedDict

from deepagents.middleware.filesystem import FilesystemMiddleware
from deepagents.middleware.skills import _list_skills
from langchain.agents import create_agent
from langchain.chat_models import init_chat_model
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, AnyMessage, BaseMessage, SystemMessage
from langchain_core.tools import BaseTool, tool
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages
from langgraph.graph.state import CompiledStateGraph

from document_agent.config import (
    AgentSettings,
    WorkspaceLocalShellBackend,
    create_workspace_backend,
    load_settings,
)
from document_agent.prompts import (
    CODE_AGENT_SYSTEM_PROMPT,
    MAIN_ORCHESTRATOR_QA_SYSTEM_PROMPT,
)
from document_agent.validators import ValidationResult, validate_document

SUPPORTED_FORMATS = ("pdf", "docx", "pptx", "xlsx")

_FORMAT_ALIASES: dict[str, str] = {
    "pdf": "pdf",
    "pdfs": "pdf",
    "docx": "docx",
    "word": "docx",
    "pptx": "pptx",
    "ppt": "pptx",
    "ppts": "pptx",
    "powerpoint": "pptx",
    "xlsx": "xlsx",
    "xls": "xlsx",
    "excel": "xlsx",
    "spreadsheet": "xlsx",
}

_FORMAT_TOKEN_RE = re.compile(
    r"\b(pdfs?|docx|word|pptx|ppts?|powerpoint|xlsx|xls|excel|spreadsheet)\b",
    re.IGNORECASE,
)

_ACTION_VERBS = (
    "export",
    "save",
    "generate",
    "create",
    "download",
    "convert",
    "make",
    "output",
    "prepare",
    "build",
    "write",
    "give",
    "need",
    "want",
    "send",
    "get",
    "turn",
    "produce",
    "format",
)

_INFO_QUESTION_RE = re.compile(
    r"^\s*(?:what\s+(?:is|are)|how\s+(?:do|does|did|can|to\s+open)|why\s+(?:is|are|do|does)|explain|define|compare|difference\s+between)\b",
    re.IGNORECASE,
)

_EXPORT_PHRASE_RE = re.compile(
    r"^(pdf|docx|pptx|ppt|xlsx)$"
    r"|\b(?:as|to|in|into)\s+(?:a\s+|an\s+|the\s+)?(pdfs?|docx|word|pptx|ppts?|powerpoint|xlsx|xls|excel|spreadsheet)\b"
    r"|\b(pdfs?|docx|word|pptx|ppts?|powerpoint|xlsx|xls|excel|spreadsheet)\s+(?:file|doc|document|report|deck|slides|presentation|sheet|spreadsheet|workbook|format|please)\b",
    re.IGNORECASE,
)

_OUTPUT_PATH_RE = re.compile(r"output[/\\]([A-Za-z0-9_.\-]+\.(?:pdf|docx|pptx|xlsx))", re.IGNORECASE)


class OrchestratorState(TypedDict, total=False):
    """State managed by the main LangGraph orchestrator."""

    messages: Annotated[list[AnyMessage], add_messages]
    route: Literal["qa", "document_generation"]
    requested_format: str | None
    skill_path: str | None
    skill_content: str | None
    code_agent_instructions: str | None
    output_file: str | None
    file_uri: str | None
    validation: dict[str, Any] | None
    document_status: str | None
    document_result: dict[str, Any] | None


@dataclass(frozen=True, slots=True)
class DocumentExportResult:
    """Result returned by `export_conversation_document`."""

    response_text: str
    messages: list[Any]
    output_dir: Path
    output_file: Path | None = None
    file_uri: str | None = None
    validation: ValidationResult | None = None
    document_status: str | None = None
    document_result: dict[str, Any] | None = None


def _has_action_verb_or_typo(text: str) -> bool:
    """Return True if text contains a document-generation verb (including minor typos like 'genearte')."""
    words = re.findall(r"[a-z]+", text.lower())
    for word in words:
        if word in _ACTION_VERBS:
            return True
        if len(word) >= 4 and difflib.get_close_matches(word, _ACTION_VERBS, n=1, cutoff=0.75):
            return True
    return False


def detect_document_request(text: str) -> str | None:
    """Return canonical document format ('pdf'|'docx'|'pptx'|'xlsx') if text asks to generate a document."""
    marker = "User follow-up request:"
    target_text = (text.rsplit(marker, maxsplit=1)[-1] if marker in text else text).strip()
    if not target_text:
        return None

    format_matches = list(_FORMAT_TOKEN_RE.finditer(target_text))
    if not format_matches:
        return None

    resolved_format = _FORMAT_ALIASES.get(format_matches[-1].group(1).lower())
    if resolved_format is None:
        return None

    if _INFO_QUESTION_RE.search(target_text):
        return None

    if _EXPORT_PHRASE_RE.search(target_text) or _has_action_verb_or_typo(target_text):
        return resolved_format

    word_count = len(re.findall(r"[a-z0-9]+", target_text.lower()))
    if word_count <= 6:
        return resolved_format

    return None


def _build_run_document_script_tool(
    backend: WorkspaceLocalShellBackend,
    project_root: Path,
) -> BaseTool:
    """Create a fast single-step script execution + document validation tool for `code-agent`."""

    @tool
    def run_document_script(
        script_code: str,
        output_filename: str,
        expected_format: str,
    ) -> str:
        """Execute a Python document-generation script and validate the resulting file in one step.

        Args:
            script_code: Complete Python source code that builds and saves the document under `output/`.
            output_filename: Relative path inside the workspace (e.g. `output/report.pdf`).
            expected_format: One of `pdf`, `docx`, `pptx`, or `xlsx`.
        """
        fmt = expected_format.lower().lstrip(".")
        if fmt not in SUPPORTED_FORMATS:
            return json.dumps({"valid": False, "errors": [f"Unsupported format: {expected_format!r}"]})

        with tempfile.NamedTemporaryFile(
            mode="w",
            suffix=".py",
            encoding="utf-8",
            delete=False,
        ) as tmp:
            tmp.write(script_code)
            tmp_path = Path(tmp.name)

        try:
            exec_res = backend.execute(f'python "{tmp_path}"')
        finally:
            tmp_path.unlink(missing_ok=True)

        if exec_res.exit_code != 0:
            return json.dumps(
                {
                    "valid": False,
                    "file_path": output_filename,
                    "file_type": fmt,
                    "errors": [f"Script execution failed (exit {exec_res.exit_code}): {exec_res.output}"],
                }
            )

        target_path = Path(output_filename)
        if not target_path.is_absolute():
            target_path = (project_root / target_path).resolve()
        validation = validate_document(target_path, expected_format=fmt)
        return validation.to_json()

    return run_document_script


def create_code_agent(
    *,
    model: str | BaseChatModel | None = None,
    backend: WorkspaceLocalShellBackend | None = None,
    project_root: Path | None = None,
    debug: bool = False,
) -> CompiledStateGraph:
    """Create the Code Agent directly with LangChain `create_agent` and `FilesystemMiddleware`."""
    settings: AgentSettings = load_settings(project_root=project_root)
    resolved_model: str | BaseChatModel = model or settings.code_agent_model or settings.orchestrator_model
    resolved_backend = backend or create_workspace_backend(
        project_root=settings.project_root,
        timeout=settings.shell_timeout,
    )
    settings.output_dir.mkdir(parents=True, exist_ok=True)
    run_doc_tool = _build_run_document_script_tool(resolved_backend, settings.project_root)

    return create_agent(
        model=resolved_model,
        tools=[run_doc_tool],
        system_prompt=CODE_AGENT_SYSTEM_PROMPT,
        middleware=[
            FilesystemMiddleware(
                backend=resolved_backend,
                tools=["read_file", "write_file", "execute"],
            )
        ],
        debug=debug,
        name="code-agent",
    )


def _message_role_and_text(msg: Any) -> tuple[str, str]:
    """Normalize a LangChain BaseMessage or role/content dict into `(role, text)`."""
    if isinstance(msg, dict):
        role = str(msg.get("role", "user"))
        content = msg.get("content", "")
    else:
        msg_type = getattr(msg, "type", "human")
        role = {"human": "user", "ai": "assistant", "system": "system"}.get(msg_type, str(msg_type))
        content = getattr(msg, "content", "")

    if isinstance(content, str):
        return role, content.strip()
    if isinstance(content, list):
        parts = [
            part.get("text", "")
            for part in content
            if isinstance(part, dict) and part.get("type") == "text"
        ]
        return role, "\n".join(p for p in parts if p).strip()
    return role, str(content or "").strip()


def _extract_final_text(messages: Sequence[Any]) -> str:
    """Extract the final assistant text message from a LangGraph state result."""
    for msg in reversed(messages):
        role, text = _message_role_and_text(msg)
        if role == "assistant" and text:
            return text
    return ""


def _snapshot_output_files(output_dir: Path) -> dict[Path, int]:
    """Return `{resolved_path: mtime_ns}` for files currently inside `output_dir`."""
    if not output_dir.exists():
        return {}
    return {
        p.resolve(): p.stat().st_mtime_ns
        for p in output_dir.iterdir()
        if p.is_file() and p.name != ".gitkeep"
    }


def _cleanup_intermediate_output_files(
    before_snapshot: dict[Path, int],
    output_dir: Path,
) -> list[Path]:
    """Remove newly created non-deliverable files (e.g. `.py`, `.txt`) and return new deliverables."""
    allowed_suffixes = {f".{fmt}" for fmt in SUPPORTED_FORMATS}
    after_snapshot = _snapshot_output_files(output_dir)
    deliverables: list[Path] = []
    for path, mtime_ns in after_snapshot.items():
        if before_snapshot.get(path) == mtime_ns:
            continue
        if path.suffix.lower() in allowed_suffixes:
            deliverables.append(path)
        else:
            path.unlink(missing_ok=True)
    deliverables.sort(key=lambda p: after_snapshot.get(p, 0), reverse=True)
    return deliverables


def _extract_json_objects(text: str) -> list[dict[str, Any]]:
    """Extract JSON dict objects embedded in tool outputs or agent messages."""
    decoder = json.JSONDecoder()
    found: list[dict[str, Any]] = []
    idx = 0
    while idx < len(text):
        brace_pos = text.find("{", idx)
        if brace_pos == -1:
            break
        try:
            obj, end = decoder.raw_decode(text, brace_pos)
            if isinstance(obj, dict):
                found.append(obj)
            idx = end
        except json.JSONDecodeError:
            idx = brace_pos + 1
    return found


def _coerce_output_candidate(raw_path: str, project_root: Path) -> Path | None:
    """Resolve a candidate path and ensure it resides inside `project_root/output`."""
    output_root = (project_root / "output").resolve()
    raw = Path(raw_path)
    candidate = raw.resolve() if raw.is_absolute() else (project_root / raw).resolve()
    try:
        candidate.relative_to(output_root)
    except ValueError:
        return None
    return candidate if candidate.is_file() else None


def _resolve_output_file(
    response_text: str,
    messages: Sequence[Any],
    project_root: Path,
    *,
    expected_format: str | None = None,
    changed_deliverables: Sequence[Path] = (),
) -> Path | None:
    """Resolve the generated document Path from structured JSON, filesystem diff, or fallback regex."""
    texts = [response_text]
    for msg in reversed(messages):
        _, text = _message_role_and_text(msg)
        if text:
            texts.append(text)

    # 1. Structured JSON payloads (e.g. validator JSON from ToolMessage or Code Agent output)
    for text in texts:
        for payload in reversed(_extract_json_objects(text)):
            raw_path = payload.get("file_path") or payload.get("output_file")
            if not isinstance(raw_path, str):
                continue
            candidate = _coerce_output_candidate(raw_path, project_root)
            if candidate is None:
                continue
            if expected_format and candidate.suffix.lower() != f".{expected_format.lower()}":
                continue
            return candidate

    # 2. Deterministic filesystem diff inside output/
    if changed_deliverables:
        if expected_format:
            for candidate in changed_deliverables:
                if candidate.suffix.lower() == f".{expected_format.lower()}" and candidate.is_file():
                    return candidate
        for candidate in changed_deliverables:
            if candidate.is_file():
                return candidate

    # 3. Fallback regex match on natural-language text
    for text in texts:
        match = _OUTPUT_PATH_RE.search(text)
        if match:
            candidate = _coerce_output_candidate(f"output/{match.group(1)}", project_root)
            if candidate is not None:
                if expected_format and candidate.suffix.lower() != f".{expected_format.lower()}":
                    continue
                return candidate
    return None


def _latest_user_text(messages: Sequence[AnyMessage]) -> str:
    for msg in reversed(messages):
        role, text = _message_role_and_text(msg)
        if role == "user":
            return text
    return ""


def _build_conversation_transcript(messages: Sequence[AnyMessage]) -> str:
    """Serialize user/assistant conversation history into readable context for instruction preparation."""
    lines: list[str] = []
    for msg in messages:
        role, text = _message_role_and_text(msg)
        if role in ("user", "assistant") and text:
            label = "User" if role == "user" else "Assistant"
            lines.append(f"{label}: {text}")
    return "\n\n".join(lines)


def _read_format_skill(
    backend: WorkspaceLocalShellBackend,
    skills_source: str,
    fmt: str,
) -> tuple[str, str]:
    """Locate and read the `SKILL.md` file matching `fmt` (`pdf`|`docx`|`pptx`|`xlsx`)."""
    target_skill_name = f"{fmt.lower()}-generation"
    discovered = _list_skills(backend, skills_source)
    skill_path = next(
        (item["path"] for item in discovered if item.get("name") == target_skill_name),
        f"{skills_source.rstrip('/')}/{target_skill_name}/SKILL.md",
    )
    read_res = backend.read(skill_path, limit=1000)
    if read_res.error or not read_res.file_data:
        raise FileNotFoundError(
            f"Could not read skill {target_skill_name!r} at {skill_path}: {read_res.error or 'empty file'}"
        )
    return skill_path, read_res.file_data["content"]


def create_langgraph_orchestrator(
    *,
    model: str | BaseChatModel | None = None,
    code_agent_model: str | BaseChatModel | None = None,
    project_root: Path | None = None,
    checkpointer: Any = None,
    debug: bool = False,
) -> CompiledStateGraph:
    """Create the Main LangGraph Orchestrator:
    `START -> orchestrator -> [qa | read_skill -> prepare_instructions -> code_agent] -> END`

    There is no intermediate Deep Agent: the main LangGraph orchestrator reads the matching
    skill directly, prepares instructions from conversation history + skill rules, and
    directly invokes `code-agent`.
    """
    settings: AgentSettings = load_settings(project_root=project_root)
    orchestrator_model_spec: str | BaseChatModel = model or settings.orchestrator_model
    backend = create_workspace_backend(
        project_root=settings.project_root,
        timeout=settings.shell_timeout,
    )
    settings.output_dir.mkdir(parents=True, exist_ok=True)

    resolved_code_model: str | BaseChatModel = (
        code_agent_model or settings.code_agent_model or orchestrator_model_spec
    )
    code_agent = create_code_agent(
        model=resolved_code_model,
        backend=backend,
        project_root=settings.project_root,
        debug=debug,
    )

    cached_orchestrator_llm: list[BaseChatModel] = []

    def _get_orchestrator_llm() -> BaseChatModel:
        if isinstance(orchestrator_model_spec, BaseChatModel):
            return orchestrator_model_spec
        if not cached_orchestrator_llm:
            cached_orchestrator_llm.append(init_chat_model(orchestrator_model_spec))
        return cached_orchestrator_llm[0]

    def orchestrator_node(state: OrchestratorState) -> dict[str, Any]:
        """Inspect the latest user message and route to Q&A or document generation."""
        user_text = _latest_user_text(state.get("messages", []))
        requested_format = detect_document_request(user_text)
        route: Literal["qa", "document_generation"] = (
            "document_generation" if requested_format is not None else "qa"
        )
        return {
            "route": route,
            "requested_format": requested_format,
            "skill_path": None,
            "skill_content": None,
            "code_agent_instructions": None,
            "output_file": None,
            "file_uri": None,
            "validation": None,
            "document_status": "pending" if route == "document_generation" else "not_requested",
            "document_result": None,
        }

    def route_request(state: OrchestratorState) -> Literal["qa", "read_skill"]:
        return "read_skill" if state.get("route") == "document_generation" else "qa"

    def qa_node(state: OrchestratorState) -> dict[str, Any]:
        """Handle normal conversational questions directly within the main LangGraph orchestrator."""
        llm = _get_orchestrator_llm()
        prompt_messages: list[BaseMessage] = [
            SystemMessage(content=MAIN_ORCHESTRATOR_QA_SYSTEM_PROMPT),
            *state.get("messages", []),
        ]
        reply = llm.invoke(prompt_messages)
        _, reply_text = _message_role_and_text(reply)
        return {
            "messages": [AIMessage(content=reply_text)],
            "document_status": "completed_qa",
        }

    def read_skill_node(state: OrchestratorState) -> dict[str, Any]:
        """Read the matching SKILL.md directly for the requested document format."""
        fmt = state.get("requested_format")
        if not fmt or fmt not in SUPPORTED_FORMATS:
            raise ValueError(f"Unsupported or missing requested format: {fmt!r}")
        skill_path, skill_content = _read_format_skill(backend, settings.skills_source, fmt)
        return {
            "skill_path": skill_path,
            "skill_content": skill_content,
        }

    def prepare_instructions_node(state: OrchestratorState) -> dict[str, Any]:
        """Combine conversation history and loaded skill rules into structured Code Agent instructions."""
        fmt = state.get("requested_format") or "pdf"
        skill_path = state.get("skill_path") or f"/skills/{fmt}-generation/SKILL.md"
        skill_content = state.get("skill_content") or ""
        transcript = _build_conversation_transcript(state.get("messages", []))

        full_instructions = (
            f"Target Format: {fmt.upper()}\n"
            f"Source Skill: {skill_path}\n\n"
            "=== WHAT TO CREATE ===\n"
            "- Convert the conversation context below into a well-structured, comprehensive "
            f"{fmt.upper()} document.\n"
            "- Preserve all facts, rankings, figures, and recommendations from the conversation accurately. "
            "If the conversation only names a topic without prior assistant details, supply clear, accurate, "
            "structured content covering that topic.\n"
            "- Save ONLY the final file inside `output/<descriptive_name>.{ext}` (do not create `.txt` or `.md` files).\n\n".replace(
                "{ext}", fmt
            )
            + "=== HOW TO CREATE IT (ARCADIS BRANDING, TEMPLATES & EXECUTION) ===\n"
            + f"{skill_content}\n\n"
            + "=== CONVERSATION CONTEXT ===\n"
            + f"{transcript}\n\n"
            + "=== EXECUTION REMINDER ===\n"
            + "Call `run_document_script(script_code=..., output_filename='output/<descriptive_name>."
            + fmt
            + "', expected_format='"
            + fmt
            + "')` to generate and validate the document in one step, then reply with the validator JSON."
        )
        return {"code_agent_instructions": full_instructions}

    def code_agent_node(state: OrchestratorState) -> dict[str, Any]:
        """Directly invoke the Code Agent with prepared instructions, then validate & return file link."""
        before_snapshot = _snapshot_output_files(settings.output_dir)
        instructions = state.get("code_agent_instructions") or ""
        agent_result = code_agent.invoke({"messages": [{"role": "user", "content": instructions}]})
        agent_messages = list(agent_result.get("messages", []))
        response_text = _extract_final_text(agent_messages)

        changed_deliverables = _cleanup_intermediate_output_files(before_snapshot, settings.output_dir)
        expected_fmt = state.get("requested_format")
        output_path = _resolve_output_file(
            response_text,
            agent_messages,
            settings.project_root,
            expected_format=expected_fmt,
            changed_deliverables=changed_deliverables,
        )
        validation = (
            validate_document(output_path, expected_format=expected_fmt)
            if output_path is not None and output_path.is_file()
            else None
        )
        is_valid = bool(
            output_path is not None
            and output_path.is_file()
            and validation is not None
            and validation.valid
        )
        status = "success" if is_valid else "failed"

        relative_path: str | None = None
        file_uri: str | None = None
        if output_path is not None and output_path.is_file():
            resolved_path = output_path.resolve()
            file_uri = resolved_path.as_uri()
            try:
                relative_path = resolved_path.relative_to(settings.project_root.resolve()).as_posix()
            except ValueError:
                relative_path = str(resolved_path)

        validation_dict = asdict(validation) if validation is not None else None
        document_result = {
            "status": status,
            "format": expected_fmt,
            "output_file": str(output_path) if output_path is not None else None,
            "relative_path": relative_path,
            "file_uri": file_uri,
            "validation": validation_dict,
        }

        if is_valid and relative_path and file_uri:
            summary_msg = (
                "Document generated successfully.\n"
                f"File: {relative_path}\n"
                f"Link: {file_uri}\n"
                "Validation: Passed"
            )
        elif validation is not None and validation.errors:
            summary_msg = f"Document validation failed: {'; '.join(validation.errors)}"
        else:
            summary_msg = "Document generation failed: no valid output file was produced."

        return {
            "messages": [AIMessage(content=summary_msg)],
            "output_file": str(output_path) if output_path is not None else None,
            "file_uri": file_uri,
            "validation": validation_dict,
            "document_status": status,
            "document_result": document_result,
        }

    graph = StateGraph(OrchestratorState)
    graph.add_node("orchestrator", orchestrator_node)
    graph.add_node("qa", qa_node)
    graph.add_node("read_skill", read_skill_node)
    graph.add_node("prepare_instructions", prepare_instructions_node)
    graph.add_node("code_agent", code_agent_node)

    graph.add_edge(START, "orchestrator")
    graph.add_conditional_edges(
        "orchestrator",
        route_request,
        {"qa": "qa", "read_skill": "read_skill"},
    )
    graph.add_edge("qa", END)
    graph.add_edge("read_skill", "prepare_instructions")
    graph.add_edge("prepare_instructions", "code_agent")
    graph.add_edge("code_agent", END)

    return graph.compile(checkpointer=checkpointer, debug=debug, name="main-langgraph-orchestrator")


# Backwards-compatible alias
create_document_orchestrator = create_langgraph_orchestrator


def format_orchestrator_messages(
    previous_conversation: str | Sequence[dict[str, str] | BaseMessage],
    follow_up_request: str,
) -> list[dict[str, str] | BaseMessage]:
    """Build the message list passed into the orchestrator graph."""
    if isinstance(previous_conversation, str):
        context_block = (
            "Previous conversation context:\n"
            f"{previous_conversation.strip()}\n\n"
            "User follow-up request:\n"
            f"{follow_up_request.strip()}"
        )
        return [{"role": "user", "content": context_block}]

    messages: list[dict[str, str] | BaseMessage] = list(previous_conversation)
    messages.append({"role": "user", "content": follow_up_request.strip()})
    return messages


def export_conversation_document(
    previous_conversation: str | Sequence[dict[str, str] | BaseMessage],
    follow_up_request: str,
    *,
    model: str | BaseChatModel | None = None,
    code_agent_model: str | BaseChatModel | None = None,
    project_root: Path | None = None,
    thread_id: str | None = None,
    debug: bool = False,
) -> DocumentExportResult:
    """Run Main Orchestrator -> Read Skill -> Prepare Instructions -> Call Code Agent -> Generate File."""
    settings = load_settings(project_root=project_root)
    orchestrator = create_langgraph_orchestrator(
        model=model,
        code_agent_model=code_agent_model,
        project_root=settings.project_root,
        debug=debug,
    )
    messages = format_orchestrator_messages(previous_conversation, follow_up_request)
    config: dict[str, Any] = {}
    if thread_id:
        config["configurable"] = {"thread_id": thread_id}

    result = orchestrator.invoke({"messages": messages}, config=config or None)
    result_messages = list(result.get("messages", []))
    response_text = _extract_final_text(result_messages)

    document_result = result.get("document_result")
    raw_output_file = (
        document_result.get("output_file") if isinstance(document_result, dict) else None
    ) or result.get("output_file")
    output_file = Path(raw_output_file) if raw_output_file else None
    file_uri = (
        (document_result.get("file_uri") if isinstance(document_result, dict) else None)
        or result.get("file_uri")
        or (output_file.resolve().as_uri() if output_file is not None and output_file.is_file() else None)
    )
    raw_validation = (
        document_result.get("validation") if isinstance(document_result, dict) else None
    ) or result.get("validation")
    validation = ValidationResult(**raw_validation) if isinstance(raw_validation, dict) else None

    return DocumentExportResult(
        response_text=response_text,
        messages=result_messages,
        output_dir=settings.output_dir,
        output_file=output_file,
        file_uri=file_uri,
        validation=validation,
        document_status=result.get("document_status"),
        document_result=document_result if isinstance(document_result, dict) else None,
    )
