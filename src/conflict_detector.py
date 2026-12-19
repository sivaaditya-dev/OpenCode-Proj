"""Detection and comparison of conflicting information across notices."""

from __future__ import annotations

from typing import TYPE_CHECKING

from src.models import ConflictAlert, NoticeDiff, NoticeExtraction, PageChunk

if TYPE_CHECKING:
    from src.gemini_service import GeminiService


def detect_deterministic_conflicts(
    notices: list[NoticeExtraction],
    pages: list[PageChunk] | None = None,
) -> list[ConflictAlert]:
    """Detect obvious conflicts using deterministic rules (dates/times/venues/etc.)."""
    raise NotImplementedError


def detect_all_conflicts(
    notices: list[NoticeExtraction],
    pages: list[PageChunk] | None = None,
    gemini: GeminiService | None = None,
) -> list[ConflictAlert]:
    """Detect conflicts using deterministic checks and optional Gemini-assisted analysis."""
    raise NotImplementedError


def compare_two_notices(
    notice_a: NoticeExtraction,
    notice_b: NoticeExtraction,
    gemini: GeminiService | None = None,
) -> NoticeDiff:
    """Compare two notices and summarize additions, changes, and removals."""
    raise NotImplementedError
