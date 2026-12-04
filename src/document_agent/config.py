"""Configuration, path resolution, and backend helpers for the Document Generation Agent."""

from __future__ import annotations

import os
import sqlite3
import sys
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from deepagents.backends import LocalShellBackend
from deepagents.backends.protocol import FileInfo, GlobResult, GrepResult, LsResult
from deepagents.backends.utils import compile_grep_include_glob
from dotenv import load_dotenv
from langgraph.checkpoint.sqlite import SqliteSaver

IGNORED_WORKSPACE_DIRS = frozenset(
    {".venv", "venv", ".git", "__pycache__", ".pytest_cache", "node_modules", ".agent_history"}
)

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))
SKILLS_DIR = PROJECT_ROOT / "skills"
TEMPLATES_DIR = PROJECT_ROOT / "templates"
ASSETS_DIR = PROJECT_ROOT / "assets"
OUTPUT_DIR = PROJECT_ROOT / "output"


@dataclass(frozen=True, slots=True)
class AgentSettings:
    """Resolved runtime configuration for the orchestrator and code-agent."""

    project_root: Path = PROJECT_ROOT
    skills_source: str = "/skills/"
    output_dir: Path = OUTPUT_DIR
    orchestrator_model: str = "openai:gpt-4.1"
    code_agent_model: str | None = None
    shell_timeout: int = 120


def resolve_default_model() -> str:
    """Resolve the default chat model string from environment variables."""
    load_dotenv(PROJECT_ROOT / ".env", override=False)
    explicit = os.getenv("DOCUMENT_AGENT_MODEL")
    if explicit:
        return explicit
    if os.getenv("GOOGLE_API_KEY"):
        gemini_model = os.getenv("GEMINI_MODEL") or "gemini-3.5-flash-lite"
        return gemini_model if ":" in gemini_model else f"google_genai:{gemini_model}"
    if os.getenv("OPENAI_API_KEY"):
        return "openai:gpt-4.1"
    if os.getenv("ANTHROPIC_API_KEY"):
        return "anthropic:claude-sonnet-4-6"
    return "google_genai:gemini-3.5-flash-lite"


def load_settings(
    *,
    project_root: Path | None = None,
    orchestrator_model: str | None = None,
    code_agent_model: str | None = None,
    shell_timeout: int = 120,
) -> AgentSettings:
    """Load settings from `.env` and explicit overrides."""
    root = (project_root or PROJECT_ROOT).resolve()
    load_dotenv(root / ".env", override=False)
    model = orchestrator_model or resolve_default_model()
    sub_model = code_agent_model or os.getenv("CODE_AGENT_MODEL") or None
    return AgentSettings(
        project_root=root,
        skills_source="/skills/",
        output_dir=root / "output",
        orchestrator_model=model,
        code_agent_model=sub_model,
        shell_timeout=shell_timeout,
    )


def _is_ignored_part(part: str) -> bool:
    return part in IGNORED_WORKSPACE_DIRS or part.endswith(".egg-info")


class WorkspaceLocalShellBackend(LocalShellBackend):
    """LocalShellBackend that skips virtual environments and cache directories during listing/search."""

    def ls(self, path: str) -> LsResult:
        result = super().ls(path)
        if result.entries is None:
            return result
        filtered = [
            entry
            for entry in result.entries
            if not _is_ignored_part(Path(entry["path"]).name)
        ]
        return LsResult(entries=filtered, error=result.error)

    def glob(self, pattern: str, path: str | None = None) -> GlobResult:
        try:
            matches_pattern = compile_grep_include_glob(pattern)
        except Exception as exc:
            return GlobResult(error=str(exc), matches=None)

        try:
            search_path = self.cwd if path is None or path == "/" else self._resolve_path(path)
            if not search_path.exists() or not search_path.is_dir():
                return GlobResult(matches=[])
        except (OSError, RuntimeError) as exc:
            display_path = path if path is not None else "<default>"
            return GlobResult(error=f"Error globbing path '{display_path}': {exc}", matches=[])

        results: list[FileInfo] = []
        for root, dirnames, filenames in os.walk(search_path):
            dirnames[:] = [d for d in dirnames if not _is_ignored_part(d)]
            root_path = Path(root)
            for filename in filenames:
                file_path = root_path / filename
                rel_path = file_path.relative_to(search_path).as_posix()
                if not matches_pattern(rel_path):
                    continue
                display = self._to_virtual_path(file_path) if self.virtual_mode else str(file_path)
                try:
                    st = file_path.stat()
                    results.append(
                        {
                            "path": display,
                            "is_dir": False,
                            "size": int(st.st_size),
                            "modified_at": datetime.fromtimestamp(st.st_mtime).isoformat(),
                        }
                    )
                except OSError:
                    results.append({"path": display, "is_dir": False})

        results.sort(key=lambda item: item.get("path", ""))
        return GlobResult(matches=results, truncated=False, truncation_reason=None)

    def grep(
        self,
        pattern: str,
        path: str | None = None,
        glob: str | None = None,
    ) -> GrepResult:
        result = super().grep(pattern, path=path, glob=glob)
        if not result.matches:
            return result
        filtered = [
            match
            for match in result.matches
            if not any(_is_ignored_part(part) for part in Path(match["path"]).parts)
        ]
        return GrepResult(matches=filtered, error=result.error)


def create_workspace_backend(project_root: Path | None = None, *, timeout: int = 120) -> WorkspaceLocalShellBackend:
    """Create a Deep Agents WorkspaceLocalShellBackend anchored to the workspace root.

    Configures PATH and PYTHONPATH so the code-agent executes with the active
    virtual environment Python and can import `templates` and `document_agent`,
    while skipping `.venv` and cache folders during filesystem search.
    """
    root = (project_root or PROJECT_ROOT).resolve()
    python_dir = str(Path(sys.executable).resolve().parent)
    existing_path = os.environ.get("PATH", "")
    merged_path = f"{python_dir}{os.pathsep}{existing_path}" if existing_path else python_dir

    src_dir = str(root / "src")
    root_str = str(root)
    existing_pythonpath = os.environ.get("PYTHONPATH", "")
    py_parts = [src_dir, root_str]
    for fallback in (str(PROJECT_ROOT / "src"), str(PROJECT_ROOT)):
        if fallback not in py_parts:
            py_parts.append(fallback)
    if existing_pythonpath:
        py_parts.append(existing_pythonpath)

    return WorkspaceLocalShellBackend(
        root_dir=root,
        virtual_mode=True,
        timeout=timeout,
        inherit_env=True,
        env={
            "PATH": merged_path,
            "PYTHONPATH": os.pathsep.join(py_parts),
        },
    )


def create_persistent_checkpointer(project_root: Path | None = None) -> SqliteSaver:
    """Create a thread-safe SQLite-backed LangGraph checkpointer for conversation persistence."""
    root = (project_root or PROJECT_ROOT).resolve()
    history_dir = root / ".agent_history"
    history_dir.mkdir(parents=True, exist_ok=True)
    db_path = history_dir / "checkpoints.sqlite"
    conn = sqlite3.connect(str(db_path), check_same_thread=False)
    saver = SqliteSaver(conn)
    saver.setup()
    return saver
