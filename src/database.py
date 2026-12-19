"""SQLite persistence for notices, extracted data, and checklist state."""

from __future__ import annotations

from typing import Any

from src.models import (
    ChatMessage,
    ChecklistItem,
    ConflictAlert,
    DeadlineItem,
    NoticeExtraction,
    PageChunk,
    ParsedNotice,
    StudentProfile,
)


class DatabaseManager:
    """SQLite-backed storage for ArikkAI."""

    def __init__(self, db_path: str = "arikkai.db") -> None:
        """Create a manager for the given SQLite database path."""
        self.db_path = db_path

    def init_db(self) -> None:
        """Create required tables if they do not exist."""
        raise NotImplementedError

    def notice_exists_by_hash(self, file_hash: str) -> bool:
        """Return True if a notice with the given file hash already exists."""
        raise NotImplementedError

    def save_notice(self, parsed_notice: ParsedNotice, extraction: NoticeExtraction | None = None) -> int:
        """Persist a parsed notice and optional extraction.

        Returns:
            The notice row ID.
        """
        raise NotImplementedError

    def get_all_notices(self) -> list[dict[str, Any]]:
        """Return stored notices with basic metadata."""
        raise NotImplementedError

    def get_notice_by_id(self, notice_id: int) -> dict[str, Any] | None:
        """Return a stored notice by ID, or None if not found."""
        raise NotImplementedError

    def delete_notice(self, notice_id: int) -> bool:
        """Delete a notice and related records. Returns True if a row was deleted."""
        raise NotImplementedError

    def get_all_pages(self, notice_id: int | None = None) -> list[PageChunk]:
        """Return stored page chunks, optionally filtered by notice."""
        raise NotImplementedError

    def get_all_deadlines(self, notice_id: int | None = None) -> list[DeadlineItem]:
        """Return stored deadlines, optionally filtered by notice."""
        raise NotImplementedError

    def save_checklist_items(self, notice_id: int, items: list[ChecklistItem]) -> None:
        """Replace/save checklist items for a notice."""
        raise NotImplementedError

    def get_checklist_items(self, notice_id: int | None = None) -> list[ChecklistItem]:
        """Return checklist items, optionally filtered by notice."""
        raise NotImplementedError

    def toggle_checklist_item(self, item_id: int, completed: bool) -> bool:
        """Update a checklist item's completion state. Returns True if updated."""
        raise NotImplementedError

    def add_manual_checklist_item(self, item: ChecklistItem) -> int:
        """Insert a manual checklist item and return its row ID."""
        raise NotImplementedError

    def save_conflicts(self, conflicts: list[ConflictAlert]) -> None:
        """Persist detected conflicts (replacing or upserting as implementation defines)."""
        raise NotImplementedError

    def get_conflicts(self) -> list[ConflictAlert]:
        """Return stored conflict alerts."""
        raise NotImplementedError

    def save_chat_message(self, message: ChatMessage) -> int:
        """Persist a chat message and return its row ID."""
        raise NotImplementedError

    def get_chat_history(self, limit: int | None = None) -> list[ChatMessage]:
        """Return chat history in chronological order."""
        raise NotImplementedError

    def clear_chat_history(self) -> None:
        """Delete all stored chat messages."""
        raise NotImplementedError

    def save_student_profile(self, profile: StudentProfile) -> None:
        """Persist the student profile (single-profile app setting)."""
        raise NotImplementedError

    def get_student_profile(self) -> StudentProfile | None:
        """Return the saved student profile, if any."""
        raise NotImplementedError

    def get_dashboard_stats(self) -> dict[str, Any]:
        """Return aggregate counts/metrics for the dashboard."""
        raise NotImplementedError
