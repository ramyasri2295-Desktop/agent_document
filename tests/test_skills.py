"""Tests for Deep Agents SkillsMiddleware discovery and SKILL.md compliance."""

from __future__ import annotations

from pathlib import Path

from deepagents.backends import FilesystemBackend
from deepagents.middleware.skills import _list_skills

PROJECT_ROOT = Path(__file__).resolve().parent.parent
EXPECTED_SKILLS = {
    "pdf-generation",
    "docx-generation",
    "pptx-generation",
    "xlsx-generation",
}


def test_skills_middleware_discovers_all_four_document_skills() -> None:
    backend = FilesystemBackend(root_dir=PROJECT_ROOT, virtual_mode=True)
    skills = _list_skills(backend, "/skills/")
    discovered_names = {skill["name"] for skill in skills}

    assert discovered_names == EXPECTED_SKILLS
    for skill in skills:
        assert skill["path"].endswith("/SKILL.md")
        assert 20 <= len(skill["description"]) <= 1024


def test_each_skill_references_expected_library_and_validation() -> None:
    expected_libraries = {
        "pdf-generation": "reportlab",
        "docx-generation": "python-docx",
        "pptx-generation": "python-pptx",
        "xlsx-generation": "openpyxl",
    }
    for skill_name, library_name in expected_libraries.items():
        skill_text = (PROJECT_ROOT / "skills" / skill_name / "SKILL.md").read_text(encoding="utf-8")
        assert library_name in skill_text
        assert "document_agent.validators" in skill_text
