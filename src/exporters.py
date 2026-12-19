"""Export helpers for deadlines and notice briefs."""

from __future__ import annotations

from src.models import ChecklistItem, ConflictAlert, DeadlineItem, NoticeExtraction


def export_deadlines_to_ics(
    deadlines: list[DeadlineItem],
    *,
    calendar_name: str = "ArikkAI Deadlines",
) -> str:
    """Export deadlines as an iCalendar (.ics) string.

    Args:
        deadlines: Deadline items to include.
        calendar_name: Calendar display name.

    Returns:
        ICS file content as a string.
    """
    raise NotImplementedError


def export_brief_markdown(
    notices: list[NoticeExtraction],
    *,
    conflicts: list[ConflictAlert] | None = None,
    checklist: list[ChecklistItem] | None = None,
) -> str:
    """Export a human-readable Markdown brief for notices.

    Args:
        notices: Extracted notices to summarize.
        conflicts: Optional detected conflicts to include.
        checklist: Optional action checklist items to include.

    Returns:
        Markdown content as a string.
    """
    raise NotImplementedError
