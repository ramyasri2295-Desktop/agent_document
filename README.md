# Document Generation Agent System

A modular document generation agent system built on **LangChain**, **LangGraph**, and **Deep Agents** skill/filesystem primitives.

```text
Main LangGraph Orchestrator (Q&A + Routing + Conversation Memory)
  ├─► qa node                   ──► Normal Q&A responses
  └─► read_skill                ──► Reads /skills/<format>-generation/SKILL.md
        └─► prepare_instructions ──► Combines history + skill rules into Code Agent instructions
              └─► code_agent    ──► Generates branded file in output/, validates, returns file & URI
```

Normal user questions are answered directly by the main LangGraph orchestrator (`qa` node). When the user requests a `PDF`, `DOCX`, `PPTX`, or `XLSX` document, the main LangGraph orchestrator reads the matching `SKILL.md`, prepares instructions explaining what to build and how to build it, and directly invokes the `code-agent` (no intermediate Deep Agent).

## Ecosystem Research & Reused Components

Instead of building custom skill loaders, filesystem wrappers, shell runners, or delegation routers from scratch, this project reuses official LangChain / LangGraph / Deep Agents primitives:

| Capability | Ecosystem Component | Role in This System |
| --- | --- | --- |
| **Skill creation & loading** | `deepagents.middleware.skills.SkillsMiddleware` (via `create_deep_agent(..., skills=["/skills/"])`) | Progressive disclosure of YAML-frontmattered `SKILL.md` files for PDF, DOCX, PPTX, and XLSX. |
| **Filesystem operations** | `deepagents.middleware.filesystem.FilesystemMiddleware` + `FilesystemBackend` | Virtual-root-anchored `ls`, `read_file`, `write_file`, `edit_file`, `glob`, `grep` over `/skills/`, `/templates/`, `/assets/`, and `/output/`. |
| **Code execution** | `deepagents.backends.LocalShellBackend` (`SandboxBackendProtocol`) | Provides the `execute` tool so `code-agent` can run Python generation scripts and `document_agent.validators` with the active `.venv`. |
| **Subagent delegation** | `deepagents.middleware.subagents.SubAgentMiddleware` + `SubAgent` | Isolates document coding and execution inside a dedicated `"code-agent"` subagent invoked via the `task` tool. |

*(Note: `langchain.agents.middleware` also exposes `ShellToolMiddleware` and `FilesystemFileSearchMiddleware` for standalone `create_agent` graphs; `deepagents` unifies all four capabilities natively on top of LangGraph `CompiledStateGraph`.)*

## Project Structure

```text
p:\agent_document\
├── assets\
│   └── arcadis_logo.png             # Branded Arcadis logo asset
├── templates\
│   ├── branding.py                  # Shared Arcadis colors, typography, and logo resolution
│   ├── pdf_template.py              # Reusable ReportLab ArcadisPdfTemplate (header/footer logo + Page X of Y)
│   ├── docx_template.py             # Reusable python-docx ArcadisDocxTemplate
│   └── arcadis_base.docx            # Pre-built reusable .docx base template with Arcadis header/footer
├── skills\
│   ├── pdf-generation\SKILL.md      # ReportLab + ArcadisPdfTemplate skill
│   ├── docx-generation\SKILL.md     # python-docx + ArcadisDocxTemplate skill
│   ├── pptx-generation\SKILL.md     # python-pptx skill
│   └── xlsx-generation\SKILL.md     # openpyxl skill
├── src\document_agent\
│   ├── config.py                    # Settings, model resolution, LocalShellBackend setup
│   ├── prompts.py                   # Orchestrator and code-agent prompts
│   ├── validators.py                # Validation checks for PDF, DOCX, PPTX, and XLSX
│   ├── workflow.py                  # create_document_orchestrator & export_conversation_document
│   └── cli.py                       # CLI entry point (`doc-agent`)
├── output\                          # Generated deliverables
└── tests\                           # Pytest suite covering assets, templates, skills, validators, and workflow
```

## Setup

1. Install dependencies (already installed in `.venv` if using the workspace environment):
   ```powershell
   uv venv .venv --python 3.13
   uv pip install --python .venv\Scripts\python.exe -e ".[dev]"
   ```
2. Configure `.env` (copy `.env.example` to `.env` and set your provider key, e.g., `OPENAI_API_KEY`, `GOOGLE_API_KEY`, or `ANTHROPIC_API_KEY`, and optionally `DOCUMENT_AGENT_MODEL=google_genai:gemini-3.5-flash-lite`).

## Usage

### Python API

```python
from document_agent import export_conversation_document

result = export_conversation_document(
    previous_conversation="Find the top 5 congested areas in Bengaluru.",
    follow_up_request="Export as a PDF.",
)
print(result.response_text)
```

### Web UI (Chat + Inline Document Viewer)

Launch the local Web UI to chat and view generated PDF, DOCX, PPTX, and XLSX documents directly in the browser:

```powershell
.venv\Scripts\doc-agent-web.exe
```

*(Opens `http://127.0.0.1:8000` automatically; pass `--no-browser` or `--port 8080` to customize.)*

### CLI

**Interactive mode** (ask any question/topic, then export to PDF, DOCX, PPTX, or XLSX into `output/`):

```powershell
.venv\Scripts\doc-agent.exe
```

**One-shot mode:**

```powershell
.venv\Scripts\python.exe -m document_agent.cli `
  --context "Your topic or previous conversation context" `
  --request "Export as a PDF."
```

## Validation & Tests

Run the test suite:

```powershell
.venv\Scripts\python.exe -m pytest
```

Validate any generated document directly:

```powershell
.venv\Scripts\python.exe -m document_agent.validators output/example.pdf pdf
```
