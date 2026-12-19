"""Gemini-powered extraction and generation services (google-genai SDK)."""

from __future__ import annotations

from src.models import ChecklistItem, NoticeExtraction, PageChunk


def extract_notice(chunks: list[PageChunk], *, model: str, api_key: str) -> NoticeExtraction:
    """Extract structured notice information from page chunks using Gemini."""
    raise NotImplementedError


def generate_checklist(
    extraction: NoticeExtraction,
    *,
    model: str,
    api_key: str,
) -> list[ChecklistItem]:
    """Generate a personalized action checklist from an extracted notice."""
    raise NotImplementedError
