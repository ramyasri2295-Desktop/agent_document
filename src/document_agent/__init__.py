"""Reusable document generation agent system built on LangChain, LangGraph, and Deep Agents."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from document_agent.validators import ValidationResult, validate_document
    from document_agent.workflow import (
        create_code_agent,
        create_document_orchestrator,
        create_langgraph_orchestrator,
        export_conversation_document,
    )

__all__ = [
    "ValidationResult",
    "create_code_agent",
    "create_document_orchestrator",
    "create_langgraph_orchestrator",
    "export_conversation_document",
    "validate_document",
]


def __getattr__(name: str) -> Any:
    if name in ("ValidationResult", "validate_document"):
        from document_agent import validators

        return getattr(validators, name)
    if name in (
        "create_code_agent",
        "create_document_orchestrator",
        "create_langgraph_orchestrator",
        "export_conversation_document",
    ):
        from document_agent import workflow

        return getattr(workflow, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
