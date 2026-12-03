"""FastAPI Web UI for the Document Generation Agent System with visual viewing for PDF, DOCX, PPTX, and XLSX."""

from __future__ import annotations

import argparse
import threading
import uuid
import webbrowser
from pathlib import Path
from typing import Any
from urllib.parse import quote

import uvicorn
from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import HumanMessage
from langgraph.checkpoint.memory import MemorySaver
from pydantic import BaseModel

from document_agent.config import load_settings
from document_agent.preview import render_document_preview_html
from document_agent.workflow import SUPPORTED_FORMATS, create_langgraph_orchestrator
from templates.branding import ARCADIS_BRANDING, get_logo_path

_MIME_TYPES: dict[str, str] = {
    ".pdf": "application/pdf",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
}

_SUPPORTED_SUFFIXES = {f".{fmt}" for fmt in SUPPORTED_FORMATS}
_STATIC_DIR = Path(__file__).resolve().parent / "static"


class ChatRequest(BaseModel):
    """Payload submitted by the Web UI chat input."""

    message: str
    thread_id: str | None = None


def _resolve_output_file(output_dir: Path, filename: str) -> Path:
    """Resolve `filename` strictly inside `output_dir`, rejecting path traversal."""
    root = output_dir.resolve()
    candidate = (root / filename).resolve()
    try:
        candidate.relative_to(root)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Invalid filename") from exc
    if not candidate.is_file() or candidate.suffix.lower() not in _SUPPORTED_SUFFIXES:
        raise HTTPException(status_code=404, detail=f"Document not found: {filename}")
    return candidate


def _build_doc_payload(file_path: Path, *, status: str = "success", validation: dict[str, Any] | None = None) -> dict[str, Any]:
    fmt = file_path.suffix.lstrip(".").lower()
    encoded = quote(file_path.name)
    return {
        "status": status,
        "filename": file_path.name,
        "format": fmt,
        "size_bytes": file_path.stat().st_size,
        "file_url": f"/api/files/{encoded}",
        "download_url": f"/api/files/{encoded}?download=1",
        "preview_url": f"/api/files/{encoded}" if fmt == "pdf" else f"/api/preview/{encoded}",
        "validation": validation,
    }


def _list_output_documents(output_dir: Path) -> list[dict[str, Any]]:
    """Return generated documents inside `output_dir`, sorted newest-first."""
    if not output_dir.exists():
        return []
    files = [
        p
        for p in output_dir.iterdir()
        if p.is_file() and p.suffix.lower() in _SUPPORTED_SUFFIXES
    ]
    files.sort(key=lambda p: p.stat().st_mtime_ns, reverse=True)
    return [_build_doc_payload(p) for p in files]


def _build_ui_html() -> str:
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>Arcadis Document Generation Agent</title>
  <style>
    :root {{
      --orange: {ARCADIS_BRANDING.primary_orange_hex};
      --charcoal: {ARCADIS_BRANDING.charcoal_hex};
      --muted: {ARCADIS_BRANDING.muted_gray_hex};
      --surface: {ARCADIS_BRANDING.light_surface_hex};
      --border: {ARCADIS_BRANDING.border_gray_hex};
    }}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0;
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      color: var(--charcoal);
      background: #f2f4f7;
      height: 100vh;
      display: flex;
      flex-direction: column;
    }}
    header {{
      background: #ffffff;
      border-bottom: 3px solid var(--orange);
      padding: 10px 20px;
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 16px;
    }}
    .brand {{
      display: flex;
      align-items: center;
      gap: 14px;
    }}
    .brand img {{ height: 28px; width: auto; }}
    .brand-title {{ font-size: 16px; font-weight: 700; }}
    .brand-sub {{ font-size: 12px; color: var(--muted); }}
    .workspace {{
      flex: 1;
      display: grid;
      grid-template-columns: 420px 1fr;
      min-height: 0;
    }}
    .chat-pane {{
      background: #ffffff;
      border-right: 1px solid var(--border);
      display: flex;
      flex-direction: column;
      min-height: 0;
    }}
    .messages {{
      flex: 1;
      overflow-y: auto;
      padding: 16px;
      display: flex;
      flex-direction: column;
      gap: 12px;
    }}
    .msg {{
      padding: 10px 13px;
      border-radius: 10px;
      font-size: 13.5px;
      line-height: 1.48;
      white-space: pre-wrap;
      word-break: break-word;
      max-width: 94%;
    }}
    .msg.user {{
      align-self: flex-end;
      background: var(--charcoal);
      color: #ffffff;
    }}
    .msg.assistant {{
      align-self: flex-start;
      background: var(--surface);
      border: 1px solid var(--border);
    }}
    .msg.status {{
      align-self: flex-start;
      background: #fdf3ec;
      border: 1px solid #f4c6a8;
    }}
    .quick-exports {{
      padding: 8px 14px;
      border-top: 1px solid var(--border);
      display: flex;
      gap: 6px;
      flex-wrap: wrap;
      background: #fafbfc;
    }}
    .chip {{
      border: 1px solid var(--border);
      background: #ffffff;
      color: var(--charcoal);
      border-radius: 999px;
      padding: 4px 10px;
      font-size: 12px;
      font-weight: 600;
      cursor: pointer;
      text-decoration: none;
    }}
    .chip:hover {{ border-color: var(--orange); color: var(--orange); }}
    form.composer {{
      padding: 12px 14px;
      border-top: 1px solid var(--border);
      display: flex;
      gap: 8px;
      background: #ffffff;
    }}
    form.composer input {{
      flex: 1;
      padding: 10px 12px;
      border: 1px solid var(--border);
      border-radius: 8px;
      font-size: 14px;
      outline: none;
    }}
    form.composer input:focus {{ border-color: var(--orange); }}
    form.composer button {{
      background: var(--orange);
      color: #ffffff;
      border: none;
      border-radius: 8px;
      padding: 0 18px;
      font-weight: 600;
      font-size: 14px;
      cursor: pointer;
    }}
    form.composer button:disabled {{ opacity: 0.55; cursor: wait; }}
    .library {{
      border-top: 1px solid var(--border);
      padding: 10px 14px;
      max-height: 190px;
      overflow-y: auto;
      background: #fafbfc;
    }}
    .library-title {{
      font-size: 11px;
      font-weight: 700;
      text-transform: uppercase;
      letter-spacing: 0.05em;
      color: var(--muted);
      margin-bottom: 6px;
    }}
    .doc-item {{
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 8px;
      padding: 5px 8px;
      border-radius: 6px;
      cursor: pointer;
      font-size: 12.5px;
    }}
    .doc-item:hover, .doc-item.active {{
      background: #fdf3ec;
      color: var(--orange);
      font-weight: 600;
    }}
    .badge {{
      font-size: 10.5px;
      font-weight: 700;
      text-transform: uppercase;
      background: var(--charcoal);
      color: #ffffff;
      padding: 2px 6px;
      border-radius: 4px;
    }}
    .viewer-pane {{
      display: flex;
      flex-direction: column;
      min-height: 0;
      background: #e9edf2;
    }}
    .viewer-bar {{
      background: #ffffff;
      border-bottom: 1px solid var(--border);
      padding: 8px 16px;
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 12px;
      font-size: 13px;
    }}
    .viewer-actions {{
      display: flex;
      align-items: center;
      gap: 8px;
    }}
    .viewer-frame {{
      flex: 1;
      width: 100%;
      border: 0;
      background: #eef1f5;
    }}
    .empty-viewer {{
      flex: 1;
      display: flex;
      align-items: center;
      justify-content: center;
      color: var(--muted);
      font-size: 14px;
      text-align: center;
      padding: 24px;
    }}
    @media (max-width: 900px) {{
      .workspace {{ grid-template-columns: 1fr; grid-template-rows: 52vh 48vh; }}
      .chat-pane {{ border-right: 0; border-bottom: 1px solid var(--border); }}
    }}
  </style>
</head>
<body>
  <header>
    <div class="brand">
      <img src="/assets/arcadis_logo.png" alt="Arcadis" />
      <div>
        <div class="brand-title">Document Generation Agent</div>
        <div class="brand-sub">Main Orchestrator &rarr; Read Skill &rarr; Prepare Instructions &rarr; Code Agent</div>
      </div>
    </div>
    <button class="chip" id="new-chat-btn" type="button">New Chat</button>
  </header>

  <div class="workspace">
    <section class="chat-pane">
      <div class="messages" id="messages">
        <div class="msg assistant">Ask any question to build conversation context, then request a PDF, DOCX, PPTX, or XLSX. Generated documents open directly in the viewer on the right.</div>
      </div>

      <div class="quick-exports">
        <button class="chip" type="button" onclick="sendQuick('Export as a PDF.')">Export PDF</button>
        <button class="chip" type="button" onclick="sendQuick('Export as a DOCX.')">Export DOCX</button>
        <button class="chip" type="button" onclick="sendQuick('Export as a PPTX.')">Export PPTX</button>
        <button class="chip" type="button" onclick="sendQuick('Export as an XLSX.')">Export XLSX</button>
      </div>

      <form class="composer" id="chat-form">
        <input id="chat-input" type="text" placeholder="Ask a question or request PDF / DOCX / PPTX / XLSX..." autocomplete="off" required />
        <button id="send-btn" type="submit">Send</button>
      </form>

      <div class="library">
        <div class="library-title">Generated Documents (output/)</div>
        <div id="doc-list"></div>
      </div>
    </section>

    <section class="viewer-pane">
      <div class="viewer-bar">
        <span id="viewer-title">No document selected</span>
        <div class="viewer-actions">
          <a id="viewer-tab-link" class="chip" href="#" target="_blank" style="display:none;">Open in New Tab</a>
          <a id="viewer-download-link" class="chip" href="#" download style="display:none;border-color:var(--orange);color:var(--orange);">Download</a>
        </div>
      </div>
      <div id="viewer-empty" class="empty-viewer">
        Select a document from the left list or ask the agent to generate a PDF, DOCX, PPTX, or XLSX to view it directly here.
      </div>
      <iframe id="viewer-frame" class="viewer-frame" style="display:none;"></iframe>
    </section>
  </div>

  <script>
    let threadId = "web-" + Math.random().toString(36).slice(2, 10);
    let activeFile = null;

    const messagesEl = document.getElementById("messages");
    const inputEl = document.getElementById("chat-input");
    const sendBtn = document.getElementById("send-btn");
    const formEl = document.getElementById("chat-form");
    const docListEl = document.getElementById("doc-list");
    const viewerFrame = document.getElementById("viewer-frame");
    const viewerEmpty = document.getElementById("viewer-empty");
    const viewerTitle = document.getElementById("viewer-title");
    const viewerTabLink = document.getElementById("viewer-tab-link");
    const viewerDownloadLink = document.getElementById("viewer-download-link");

    function appendMessage(text, kind) {{
      const div = document.createElement("div");
      div.className = "msg " + kind;
      div.textContent = text;
      messagesEl.appendChild(div);
      messagesEl.scrollTop = messagesEl.scrollHeight;
      return div;
    }}

    function showDocument(doc) {{
      activeFile = doc.filename;
      viewerTitle.textContent = doc.filename + " (" + doc.format.toUpperCase() + ")";
      viewerEmpty.style.display = "none";
      viewerFrame.style.display = "block";
      viewerFrame.src = doc.preview_url + (doc.preview_url.includes("?") ? "&" : "?") + "t=" + Date.now();
      viewerTabLink.href = doc.preview_url;
      viewerTabLink.style.display = "inline-block";
      viewerDownloadLink.href = doc.download_url || (doc.file_url + "?download=1");
      viewerDownloadLink.setAttribute("download", doc.filename);
      viewerDownloadLink.style.display = "inline-block";
      refreshDocumentList();
    }}

    async function refreshDocumentList() {{
      const res = await fetch("/api/files");
      const data = await res.json();
      docListEl.innerHTML = "";
      for (const doc of data.files || []) {{
        const row = document.createElement("div");
        row.className = "doc-item" + (doc.filename === activeFile ? " active" : "");
        const nameSpan = document.createElement("span");
        nameSpan.textContent = doc.filename;
        const badgeSpan = document.createElement("span");
        badgeSpan.className = "badge";
        badgeSpan.textContent = doc.format;
        row.appendChild(nameSpan);
        row.appendChild(badgeSpan);
        row.onclick = () => showDocument(doc);
        docListEl.appendChild(row);
      }}
      if (!activeFile && data.files && data.files.length > 0) {{
        showDocument(data.files[0]);
      }}
    }}

    async function sendMessage(text) {{
      if (!text.trim()) return;
      appendMessage(text, "user");
      inputEl.value = "";
      sendBtn.disabled = true;
      const pending = appendMessage("Thinking...", "status");

      try {{
        const res = await fetch("/api/chat", {{
          method: "POST",
          headers: {{ "Content-Type": "application/json" }},
          body: JSON.stringify({{ message: text, thread_id: threadId }}),
        }});
        const data = await res.json();
        pending.remove();

        if (!res.ok) {{
          appendMessage("Error: " + (data.detail || "Request failed"), "status");
          return;
        }}

        if (data.route === "document_generation") {{
          if (data.document && data.document.status === "success") {{
            appendMessage("Document generated and validated: " + data.document.filename, "status");
            showDocument(data.document);
          }} else {{
            appendMessage(data.reply || "Document generation failed.", "status");
          }}
        }} else {{
          appendMessage(data.reply, "assistant");
        }}
      }} catch (err) {{
        pending.remove();
        appendMessage("Request error: " + err.message, "status");
      }} finally {{
        sendBtn.disabled = false;
        inputEl.focus();
      }}
    }}

    function sendQuick(text) {{
      sendMessage(text);
    }}

    formEl.addEventListener("submit", (e) => {{
      e.preventDefault();
      sendMessage(inputEl.value);
    }});

    document.getElementById("new-chat-btn").addEventListener("click", () => {{
      threadId = "web-" + Math.random().toString(36).slice(2, 10);
      messagesEl.innerHTML = "";
      appendMessage("Started a new conversation. Ask a question or request a document.", "assistant");
    }});

    refreshDocumentList();
  </script>
</body>
</html>"""


def create_web_app(
    *,
    model: str | BaseChatModel | None = None,
    code_agent_model: str | BaseChatModel | None = None,
    project_root: Path | None = None,
) -> FastAPI:
    """Create the FastAPI Web UI wrapping the Main LangGraph Orchestrator."""
    settings = load_settings(project_root=project_root)
    orchestrator = create_langgraph_orchestrator(
        model=model,
        code_agent_model=code_agent_model,
        project_root=settings.project_root,
        checkpointer=MemorySaver(),
    )
    app = FastAPI(title="Arcadis Document Generation Agent UI")
    if _STATIC_DIR.is_dir():
        app.mount("/static", StaticFiles(directory=str(_STATIC_DIR)), name="static")

    @app.get("/", response_class=HTMLResponse)
    def index() -> HTMLResponse:
        return HTMLResponse(_build_ui_html())

    @app.get("/assets/arcadis_logo.png")
    def logo_asset() -> FileResponse:
        return FileResponse(str(get_logo_path()), media_type="image/png")

    @app.get("/api/files")
    def list_files() -> dict[str, Any]:
        return {"files": _list_output_documents(settings.output_dir)}

    @app.get("/api/files/{filename}")
    def serve_file(filename: str, download: bool = Query(default=False)) -> FileResponse:
        target = _resolve_output_file(settings.output_dir, filename)
        media_type = _MIME_TYPES.get(target.suffix.lower(), "application/octet-stream")
        disposition = "attachment" if download else "inline"
        return FileResponse(
            str(target),
            media_type=media_type,
            headers={"Content-Disposition": f'{disposition}; filename="{target.name}"'},
        )

    @app.get("/api/preview/{filename}", response_class=HTMLResponse)
    def preview_file(filename: str) -> HTMLResponse:
        target = _resolve_output_file(settings.output_dir, filename)
        return HTMLResponse(render_document_preview_html(target))

    @app.post("/api/chat")
    def chat(req: ChatRequest) -> dict[str, Any]:
        message_text = req.message.strip()
        if not message_text:
            raise HTTPException(status_code=400, detail="Message cannot be empty.")

        thread_id = req.thread_id or f"web-{uuid.uuid4().hex[:8]}"
        config = {"configurable": {"thread_id": thread_id}}
        state = orchestrator.invoke(
            {"messages": [HumanMessage(content=message_text)]},
            config=config,
        )

        route = state.get("route", "qa")
        messages = state.get("messages", [])
        reply_content = messages[-1].content if messages else ""
        if isinstance(reply_content, list):
            reply_text = "\n".join(
                p.get("text", "") for p in reply_content if isinstance(p, dict) and p.get("type") == "text"
            ).strip()
        else:
            reply_text = str(reply_content).strip()

        doc_payload: dict[str, Any] | None = None
        if route == "document_generation":
            raw_result = state.get("document_result") or {}
            raw_path = raw_result.get("output_file") or state.get("output_file")
            if raw_path and Path(raw_path).is_file():
                doc_payload = _build_doc_payload(
                    Path(raw_path),
                    status=str(state.get("document_status") or "success"),
                    validation=raw_result.get("validation"),
                )
            else:
                doc_payload = {
                    "status": state.get("document_status", "failed"),
                    "validation": raw_result.get("validation"),
                }

        return {
            "thread_id": thread_id,
            "route": route,
            "reply": reply_text,
            "document": doc_payload,
        }

    return app


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="doc-agent-web",
        description="Launch the local Web UI with visual PDF/DOCX/PPTX/XLSX document viewing.",
    )
    parser.add_argument("--host", default="127.0.0.1", help="Host to bind (default: 127.0.0.1).")
    parser.add_argument("--port", type=int, default=8000, help="Port to listen on (default: 8000).")
    parser.add_argument("--no-browser", action="store_true", help="Do not automatically open the browser.")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    app = create_web_app()
    url = f"http://{args.host}:{args.port}"
    if not args.no_browser:
        threading.Timer(1.0, lambda: webbrowser.open(url)).start()
    print(f"Starting Document Generation Agent Web UI at {url}")
    uvicorn.run(app, host=args.host, port=args.port, log_level="info")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
