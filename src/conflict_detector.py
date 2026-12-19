"""Detection of conflicting information across notices."""

from __future__ import annotations

from src.models import ConflictAlert, NoticeExtraction


def detect_conflicts(extractions: list[NoticeExtraction]) -> list[ConflictAlert]:
    """Detect conflicting dates/details across extracted notices."""
    raise NotImplementedError
