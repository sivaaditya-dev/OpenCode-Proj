"""SQLite persistence for notices, extracted data, and checklist state."""

from __future__ import annotations

import sqlite3

from src.models import ChecklistItem, NoticeExtraction, PageChunk


def get_connection(db_path: str) -> sqlite3.Connection:
    """Open a SQLite connection configured for the app."""
    raise NotImplementedError


def init_db(db_path: str) -> None:
    """Create required tables if they do not exist."""
    raise NotImplementedError


def save_notice(
    db_path: str,
    *,
    source_name: str,
    chunks: list[PageChunk],
    extraction: NoticeExtraction,
) -> int:
    """Persist a notice, its page chunks, and extracted fields.

    Returns:
        The inserted notice row ID.
    """
    raise NotImplementedError


def list_notices(db_path: str) -> list[dict[str, object]]:
    """Return stored notices with basic metadata."""
    raise NotImplementedError


def get_notice_chunks(db_path: str, notice_id: int) -> list[PageChunk]:
    """Return stored page chunks for a notice."""
    raise NotImplementedError


def save_checklist_items(db_path: str, notice_id: int, items: list[ChecklistItem]) -> None:
    """Replace/save checklist items for a notice."""
    raise NotImplementedError


def list_checklist_items(db_path: str, notice_id: int | None = None) -> list[ChecklistItem]:
    """Return checklist items, optionally filtered by notice."""
    raise NotImplementedError
