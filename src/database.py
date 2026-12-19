"""SQLite persistence for notices, extracted data, and checklist state."""

from __future__ import annotations

import json
import re
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from typing import Any, Iterator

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


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _json_dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _json_loads(value: str | None, default: Any) -> Any:
    if not value:
        return default
    try:
        return json.loads(value)
    except Exception:
        return default


def _safe_int(value: Any, default: int = 0) -> int:
    try:
        return int(value)
    except Exception:
        return default


class DatabaseManager:
    """SQLite-backed storage for ArikkAI."""

    def __init__(self, db_path: str = "arikkai.db") -> None:
        """Create a manager for the given SQLite database path."""
        self.db_path = db_path

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, timeout=30, isolation_level=None)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA foreign_keys=ON;")
        conn.execute("PRAGMA busy_timeout=30000;")
        conn.execute("PRAGMA synchronous=NORMAL;")
        return conn

    @contextmanager
    def _transaction(self) -> Iterator[sqlite3.Connection]:
        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE;")
            yield conn
            conn.execute("COMMIT;")
        except Exception:
            try:
                conn.execute("ROLLBACK;")
            except Exception:
                pass
            raise
        finally:
            conn.close()

    def init_db(self) -> None:
        """Create required tables if they do not exist."""
        conn = self._connect()
        try:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS notices (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    notice_name TEXT NOT NULL,
                    file_hash TEXT NOT NULL UNIQUE,
                    page_count INTEGER NOT NULL DEFAULT 0,
                    word_count INTEGER NOT NULL DEFAULT 0,
                    title TEXT NOT NULL DEFAULT '',
                    category TEXT NOT NULL DEFAULT 'general',
                    urgency TEXT NOT NULL DEFAULT 'medium',
                    executive_summary TEXT NOT NULL DEFAULT '',
                    key_points_json TEXT NOT NULL DEFAULT '[]',
                    eligibility_json TEXT NOT NULL DEFAULT '{}',
                    required_documents_json TEXT NOT NULL DEFAULT '[]',
                    penalties_and_warnings_json TEXT NOT NULL DEFAULT '[]',
                    contact_info_json TEXT NOT NULL DEFAULT '[]',
                    extraction_json TEXT NOT NULL DEFAULT '{}',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS notice_pages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    notice_id INTEGER NOT NULL,
                    notice_name TEXT NOT NULL,
                    page_number INTEGER NOT NULL,
                    text TEXT NOT NULL DEFAULT '',
                    char_count INTEGER NOT NULL DEFAULT 0,
                    FOREIGN KEY (notice_id) REFERENCES notices(id) ON DELETE CASCADE,
                    UNIQUE(notice_id, page_number)
                );

                CREATE VIRTUAL TABLE IF NOT EXISTS notice_pages_fts USING fts5(
                    notice_name,
                    text,
                    content='notice_pages',
                    content_rowid='id',
                    tokenize='porter unicode61'
                );

                CREATE TRIGGER IF NOT EXISTS notice_pages_ai AFTER INSERT ON notice_pages BEGIN
                    INSERT INTO notice_pages_fts(rowid, notice_name, text)
                    VALUES (new.id, new.notice_name, new.text);
                END;

                CREATE TRIGGER IF NOT EXISTS notice_pages_ad AFTER DELETE ON notice_pages BEGIN
                    INSERT INTO notice_pages_fts(notice_pages_fts, rowid, notice_name, text)
                    VALUES ('delete', old.id, old.notice_name, old.text);
                END;

                CREATE TRIGGER IF NOT EXISTS notice_pages_au AFTER UPDATE ON notice_pages BEGIN
                    INSERT INTO notice_pages_fts(notice_pages_fts, rowid, notice_name, text)
                    VALUES ('delete', old.id, old.notice_name, old.text);
                    INSERT INTO notice_pages_fts(rowid, notice_name, text)
                    VALUES (new.id, new.notice_name, new.text);
                END;

                CREATE TABLE IF NOT EXISTS deadlines (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    notice_id INTEGER,
                    notice_name TEXT NOT NULL,
                    title TEXT NOT NULL,
                    due_date TEXT NOT NULL,
                    due_time TEXT,
                    venue TEXT,
                    urgency TEXT NOT NULL DEFAULT 'medium',
                    penalty_or_note TEXT,
                    page_number INTEGER,
                    created_at TEXT NOT NULL,
                    FOREIGN KEY (notice_id) REFERENCES notices(id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS checklist_items (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    notice_id INTEGER,
                    notice_name TEXT NOT NULL DEFAULT '',
                    task TEXT NOT NULL,
                    priority TEXT NOT NULL DEFAULT 'medium',
                    due_date TEXT,
                    estimated_minutes INTEGER,
                    required_docs_json TEXT NOT NULL DEFAULT '[]',
                    completed INTEGER NOT NULL DEFAULT 0,
                    source TEXT NOT NULL DEFAULT 'ai',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    FOREIGN KEY (notice_id) REFERENCES notices(id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS conflicts (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    severity TEXT NOT NULL DEFAULT 'medium',
                    conflict_type TEXT NOT NULL,
                    title TEXT NOT NULL,
                    description TEXT NOT NULL,
                    notice_a TEXT NOT NULL DEFAULT '',
                    page_a INTEGER,
                    notice_b TEXT NOT NULL DEFAULT '',
                    page_b INTEGER,
                    conflicting_date TEXT,
                    recommended_action TEXT NOT NULL DEFAULT '',
                    fingerprint TEXT NOT NULL UNIQUE,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS chat_history (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    role TEXT NOT NULL,
                    content TEXT NOT NULL,
                    citations_json TEXT NOT NULL DEFAULT '[]',
                    confidence REAL,
                    follow_up_questions_json TEXT NOT NULL DEFAULT '[]',
                    timestamp TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS student_profile (
                    id INTEGER PRIMARY KEY CHECK (id = 1),
                    name TEXT NOT NULL DEFAULT '',
                    department TEXT NOT NULL DEFAULT '',
                    year_of_study INTEGER,
                    cgpa REAL,
                    residency TEXT NOT NULL DEFAULT '',
                    scholarship_applicant INTEGER NOT NULL DEFAULT 0,
                    updated_at TEXT NOT NULL
                );

                CREATE INDEX IF NOT EXISTS idx_pages_notice_id ON notice_pages(notice_id);
                CREATE INDEX IF NOT EXISTS idx_deadlines_notice_id ON deadlines(notice_id);
                CREATE INDEX IF NOT EXISTS idx_deadlines_due_date ON deadlines(due_date);
                CREATE INDEX IF NOT EXISTS idx_checklist_notice_id ON checklist_items(notice_id);
                CREATE INDEX IF NOT EXISTS idx_notices_hash ON notices(file_hash);
                """
            )
        finally:
            conn.close()

    def notice_exists_by_hash(self, file_hash: str) -> bool:
        """Return True if a notice with the given file hash already exists."""
        self.init_db()
        with self._connect() as conn:
            row = conn.execute(
                "SELECT 1 FROM notices WHERE file_hash = ? LIMIT 1",
                (file_hash,),
            ).fetchone()
        return row is not None

    def save_notice(self, parsed_notice: ParsedNotice, extraction: NoticeExtraction | None = None) -> int:
        """Persist a parsed notice and optional extraction.

        Returns:
            The notice row ID.
        """
        self.init_db()
        now = _utc_now_iso()
        extraction = extraction or NoticeExtraction(notice_name=parsed_notice.notice_name)
        with self._transaction() as conn:
            cur = conn.execute(
                """
                INSERT INTO notices (
                    notice_name, file_hash, page_count, word_count, title, category, urgency,
                    executive_summary, key_points_json, eligibility_json, required_documents_json,
                    penalties_and_warnings_json, contact_info_json, extraction_json, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(file_hash) DO UPDATE SET
                    notice_name=excluded.notice_name,
                    page_count=excluded.page_count,
                    word_count=excluded.word_count,
                    title=CASE WHEN excluded.title != '' THEN excluded.title ELSE notices.title END,
                    category=CASE WHEN excluded.category != 'general' THEN excluded.category ELSE notices.category END,
                    urgency=excluded.urgency,
                    executive_summary=CASE WHEN excluded.executive_summary != '' THEN excluded.executive_summary ELSE notices.executive_summary END,
                    key_points_json=CASE WHEN excluded.key_points_json != '[]' THEN excluded.key_points_json ELSE notices.key_points_json END,
                    eligibility_json=CASE WHEN excluded.eligibility_json != '{}' THEN excluded.eligibility_json ELSE notices.eligibility_json END,
                    required_documents_json=CASE WHEN excluded.required_documents_json != '[]' THEN excluded.required_documents_json ELSE notices.required_documents_json END,
                    penalties_and_warnings_json=CASE WHEN excluded.penalties_and_warnings_json != '[]' THEN excluded.penalties_and_warnings_json ELSE notices.penalties_and_warnings_json END,
                    contact_info_json=CASE WHEN excluded.contact_info_json != '[]' THEN excluded.contact_info_json ELSE notices.contact_info_json END,
                    extraction_json=CASE WHEN excluded.extraction_json != '{}' THEN excluded.extraction_json ELSE notices.extraction_json END,
                    updated_at=excluded.updated_at
                """,
                (
                    parsed_notice.notice_name,
                    parsed_notice.file_hash,
                    parsed_notice.page_count,
                    parsed_notice.word_count,
                    extraction.title,
                    extraction.category,
                    extraction.urgency,
                    extraction.executive_summary,
                    _json_dumps(extraction.key_points),
                    _json_dumps(extraction.eligibility.model_dump()),
                    _json_dumps(extraction.required_documents),
                    _json_dumps(extraction.penalties_and_warnings),
                    _json_dumps(extraction.contact_info),
                    _json_dumps(extraction.model_dump()),
                    now,
                    now,
                ),
            )
            notice_id = cur.lastrowid
            if not notice_id:
                row = conn.execute(
                    "SELECT id FROM notices WHERE file_hash = ?",
                    (parsed_notice.file_hash,),
                ).fetchone()
                notice_id = int(row["id"]) if row else 0

            # Replace pages for idempotent re-save.
            conn.execute("DELETE FROM notice_pages WHERE notice_id = ?", (notice_id,))
            for page in parsed_notice.pages:
                conn.execute(
                    """
                    INSERT INTO notice_pages (notice_id, notice_name, page_number, text, char_count)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (notice_id, parsed_notice.notice_name, page.page_number, page.text, len(page.text)),
                )

            # Replace extracted deadlines when extraction is provided.
            if extraction is not None:
                conn.execute("DELETE FROM deadlines WHERE notice_id = ?", (notice_id,))
                for d in extraction.deadlines:
                    conn.execute(
                        """
                        INSERT INTO deadlines (
                            notice_id, notice_name, title, due_date, due_time, venue,
                            urgency, penalty_or_note, page_number, created_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            notice_id,
                            d.notice_name or parsed_notice.notice_name,
                            d.title,
                            d.due_date,
                            d.due_time,
                            d.venue,
                            d.urgency,
                            d.penalty_or_note,
                            d.page_number,
                            now,
                        ),
                    )

        return int(notice_id)
    def get_all_notices(self) -> list[dict[str, Any]]:
        """Return stored notices with basic metadata."""
        self.init_db()
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT id, notice_name, file_hash, page_count, word_count, title, category, urgency,
                       executive_summary, created_at, updated_at
                FROM notices ORDER BY datetime(created_at) DESC, id DESC
                """
            ).fetchall()
        return [dict(row) for row in rows]

    def get_notice_by_id(self, notice_id: int) -> dict[str, Any] | None:
        """Return a stored notice by ID, or None if not found."""
        self.init_db()
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM notices WHERE id = ?", (notice_id,)).fetchone()
        if not row:
            return None
        data = dict(row)
        data["key_points"] = _json_loads(data.pop("key_points_json", "[]"), [])
        data["eligibility"] = _json_loads(data.pop("eligibility_json", "{}"), {})
        data["required_documents"] = _json_loads(data.pop("required_documents_json", "[]"), [])
        data["penalties_and_warnings"] = _json_loads(data.pop("penalties_and_warnings_json", "[]"), [])
        data["contact_info"] = _json_loads(data.pop("contact_info_json", "[]"), [])
        data["extraction"] = _json_loads(data.pop("extraction_json", "{}"), {})
        return data

    def delete_notice(self, notice_id: int) -> bool:
        """Delete a notice and related records. Returns True if a row was deleted."""
        self.init_db()
        with self._transaction() as conn:
            # Explicit deletes keep FTS in sync even on older SQLite builds.
            conn.execute("DELETE FROM notice_pages WHERE notice_id = ?", (notice_id,))
            conn.execute("DELETE FROM deadlines WHERE notice_id = ?", (notice_id,))
            conn.execute("DELETE FROM checklist_items WHERE notice_id = ?", (notice_id,))
            cur = conn.execute("DELETE FROM notices WHERE id = ?", (notice_id,))
        return cur.rowcount > 0

    def get_all_pages(self, notice_id: int | None = None) -> list[PageChunk]:
        """Return stored page chunks, optionally filtered by notice."""
        self.init_db()
        sql = "SELECT notice_id, notice_name, page_number, text, char_count FROM notice_pages"
        params: tuple[Any, ...] = ()
        if notice_id is not None:
            sql += " WHERE notice_id = ?"
            params = (notice_id,)
        sql += " ORDER BY notice_name ASC, page_number ASC, id ASC"
        with self._connect() as conn:
            rows = conn.execute(sql, params).fetchall()
        return [
            PageChunk(
                notice_id=row["notice_id"],
                notice_name=row["notice_name"],
                page_number=row["page_number"],
                text=row["text"],
                char_count=row["char_count"],
            )
            for row in rows
        ]

    def get_all_deadlines(self, notice_id: int | None = None) -> list[DeadlineItem]:
        """Return stored deadlines, optionally filtered by notice."""
        self.init_db()
        sql = """
            SELECT id, notice_id, notice_name, title, due_date, due_time, venue, urgency,
                   penalty_or_note, page_number
            FROM deadlines
        """
        params: tuple[Any, ...] = ()
        if notice_id is not None:
            sql += " WHERE notice_id = ?"
            params = (notice_id,)
        sql += " ORDER BY due_date ASC, COALESCE(due_time, '99:99') ASC, id ASC"
        with self._connect() as conn:
            rows = conn.execute(sql, params).fetchall()
        return [
            DeadlineItem(
                id=row["id"],
                notice_id=row["notice_id"],
                notice_name=row["notice_name"],
                title=row["title"],
                due_date=row["due_date"],
                due_time=row["due_time"],
                venue=row["venue"],
                urgency=row["urgency"] or "medium",
                penalty_or_note=row["penalty_or_note"],
                page_number=row["page_number"],
            )
            for row in rows
        ]

    def save_checklist_items(self, notice_id: int, items: list[ChecklistItem]) -> None:
        """Replace/save checklist items for a notice."""
        self.init_db()
        now = _utc_now_iso()
        with self._transaction() as conn:
            conn.execute(
                "DELETE FROM checklist_items WHERE notice_id = ? AND source = 'ai'",
                (notice_id,),
            )
            for item in items:
                conn.execute(
                    """
                    INSERT INTO checklist_items (
                        notice_id, notice_name, task, priority, due_date, estimated_minutes,
                        required_docs_json, completed, source, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'ai', ?, ?)
                    """,
                    (
                        notice_id,
                        item.notice_name,
                        item.task,
                        item.priority,
                        item.due_date,
                        item.estimated_minutes,
                        _json_dumps(item.required_docs),
                        1 if item.completed else 0,
                        now,
                        now,
                    ),
                )

    def get_checklist_items(self, notice_id: int | None = None) -> list[ChecklistItem]:
        """Return checklist items, optionally filtered by notice."""
        self.init_db()
        sql = """
            SELECT id, notice_id, notice_name, task, priority, due_date, estimated_minutes,
                   required_docs_json, completed
            FROM checklist_items
        """
        params: tuple[Any, ...] = ()
        if notice_id is not None:
            sql += " WHERE notice_id = ?"
            params = (notice_id,)
        sql += " ORDER BY completed ASC, CASE priority WHEN 'critical' THEN 0 WHEN 'high' THEN 1 WHEN 'medium' THEN 2 ELSE 3 END, COALESCE(due_date, '9999-12-31') ASC, id ASC"
        with self._connect() as conn:
            rows = conn.execute(sql, params).fetchall()
        return [
            ChecklistItem(
                id=row["id"],
                notice_id=row["notice_id"],
                notice_name=row["notice_name"] or "",
                task=row["task"],
                priority=row["priority"] or "medium",
                due_date=row["due_date"],
                estimated_minutes=row["estimated_minutes"],
                required_docs=_json_loads(row["required_docs_json"], []),
                completed=bool(row["completed"]),
            )
            for row in rows
        ]

    def toggle_checklist_item(self, item_id: int, completed: bool) -> bool:
        """Update a checklist item's completion state. Returns True if updated."""
        self.init_db()
        with self._transaction() as conn:
            cur = conn.execute(
                "UPDATE checklist_items SET completed = ?, updated_at = ? WHERE id = ?",
                (1 if completed else 0, _utc_now_iso(), item_id),
            )
        return cur.rowcount > 0

    def add_manual_checklist_item(self, item: ChecklistItem) -> int:
        """Insert a manual checklist item and return its row ID."""
        self.init_db()
        now = _utc_now_iso()
        with self._transaction() as conn:
            cur = conn.execute(
                """
                INSERT INTO checklist_items (
                    notice_id, notice_name, task, priority, due_date, estimated_minutes,
                    required_docs_json, completed, source, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'manual', ?, ?)
                """,
                (
                    item.notice_id,
                    item.notice_name,
                    item.task,
                    item.priority,
                    item.due_date,
                    item.estimated_minutes,
                    _json_dumps(item.required_docs),
                    1 if item.completed else 0,
                    now,
                    now,
                ),
            )
            return int(cur.lastrowid)

    def save_conflicts(self, conflicts: list[ConflictAlert]) -> None:
        """Persist detected conflicts (replacing or upserting as implementation defines)."""
        self.init_db()
        now = _utc_now_iso()
        with self._transaction() as conn:
            conn.execute("DELETE FROM conflicts")
            for c in conflicts:
                fingerprint = "|".join(
                    [
                        c.conflict_type,
                        c.title,
                        c.notice_a,
                        str(c.page_a or ""),
                        c.notice_b,
                        str(c.page_b or ""),
                        c.conflicting_date or "",
                        c.description,
                    ]
                )
                conn.execute(
                    """
                    INSERT OR REPLACE INTO conflicts (
                        severity, conflict_type, title, description, notice_a, page_a,
                        notice_b, page_b, conflicting_date, recommended_action, fingerprint, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        c.severity,
                        c.conflict_type,
                        c.title,
                        c.description,
                        c.notice_a,
                        c.page_a,
                        c.notice_b,
                        c.page_b,
                        c.conflicting_date,
                        c.recommended_action,
                        fingerprint,
                        now,
                    ),
                )

    def get_conflicts(self) -> list[ConflictAlert]:
        """Return stored conflict alerts."""
        self.init_db()
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT id, severity, conflict_type, title, description, notice_a, page_a,
                       notice_b, page_b, conflicting_date, recommended_action
                FROM conflicts
                ORDER BY CASE severity WHEN 'critical' THEN 0 WHEN 'high' THEN 1 WHEN 'medium' THEN 2 ELSE 3 END, id DESC
                """
            ).fetchall()
        return [
            ConflictAlert(
                id=row["id"],
                severity=row["severity"] or "medium",
                conflict_type=row["conflict_type"],
                title=row["title"],
                description=row["description"],
                notice_a=row["notice_a"] or "",
                page_a=row["page_a"],
                notice_b=row["notice_b"] or "",
                page_b=row["page_b"],
                conflicting_date=row["conflicting_date"],
                recommended_action=row["recommended_action"] or "",
            )
            for row in rows
        ]

    def save_chat_message(self, message: ChatMessage) -> int:
        """Persist a chat message and return its row ID."""
        self.init_db()
        ts = message.timestamp or _utc_now_iso()
        with self._transaction() as conn:
            cur = conn.execute(
                """
                INSERT INTO chat_history (role, content, citations_json, confidence, follow_up_questions_json, timestamp)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    message.role,
                    message.content,
                    _json_dumps([c.model_dump() for c in message.citations]),
                    message.confidence,
                    _json_dumps(message.follow_up_questions),
                    ts,
                ),
            )
            return int(cur.lastrowid)

    def get_chat_history(self, limit: int | None = None) -> list[ChatMessage]:
        """Return chat history in chronological order."""
        self.init_db()
        sql = "SELECT role, content, citations_json, confidence, follow_up_questions_json, timestamp FROM chat_history ORDER BY id ASC"
        params: tuple[Any, ...] = ()
        if limit is not None:
            sql = "SELECT * FROM (" + sql + " ORDER BY id DESC LIMIT ?) sub ORDER BY id ASC"
            params = (limit,)
        with self._connect() as conn:
            rows = conn.execute(sql, params).fetchall()
        return [
            ChatMessage(
                role=row["role"],
                content=row["content"],
                citations=_json_loads(row["citations_json"], []),
                confidence=row["confidence"],
                follow_up_questions=_json_loads(row["follow_up_questions_json"], []),
                timestamp=row["timestamp"],
            )
            for row in rows
        ]

    def clear_chat_history(self) -> None:
        """Delete all stored chat messages."""
        self.init_db()
        with self._transaction() as conn:
            conn.execute("DELETE FROM chat_history")

    def save_student_profile(self, profile: StudentProfile) -> None:
        """Persist the student profile (single-profile app setting)."""
        self.init_db()
        with self._transaction() as conn:
            conn.execute(
                """
                INSERT INTO student_profile (id, name, department, year_of_study, cgpa, residency, scholarship_applicant, updated_at)
                VALUES (1, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    name=excluded.name,
                    department=excluded.department,
                    year_of_study=excluded.year_of_study,
                    cgpa=excluded.cgpa,
                    residency=excluded.residency,
                    scholarship_applicant=excluded.scholarship_applicant,
                    updated_at=excluded.updated_at
                """,
                (
                    profile.name,
                    profile.department,
                    profile.year_of_study,
                    profile.cgpa,
                    profile.residency,
                    1 if profile.scholarship_applicant else 0,
                    _utc_now_iso(),
                ),
            )

    def get_student_profile(self) -> StudentProfile | None:
        """Return the saved student profile, if any."""
        self.init_db()
        with self._connect() as conn:
            row = conn.execute(
                "SELECT name, department, year_of_study, cgpa, residency, scholarship_applicant FROM student_profile WHERE id = 1"
            ).fetchone()
        if not row:
            return None
        return StudentProfile(
            name=row["name"] or "",
            department=row["department"] or "",
            year_of_study=row["year_of_study"],
            cgpa=row["cgpa"],
            residency=row["residency"] or "",
            scholarship_applicant=bool(row["scholarship_applicant"]),
        )

    def get_dashboard_stats(self) -> dict[str, Any]:
        """Return aggregate counts/metrics for the dashboard."""
        self.init_db()
        now = datetime.now()
        in_48h = (now + timedelta(hours=48)).isoformat(sep=" ", timespec="minutes")
        in_7d = (now + timedelta(days=7)).isoformat(sep=" ", timespec="minutes")
        now_s = now.isoformat(sep=" ", timespec="minutes")
        with self._connect() as conn:
            total_notices = _safe_int(conn.execute("SELECT COUNT(*) FROM notices").fetchone()[0])
            total_pages = _safe_int(conn.execute("SELECT COUNT(*) FROM notice_pages").fetchone()[0])
            total_deadlines = _safe_int(conn.execute("SELECT COUNT(*) FROM deadlines").fetchone()[0])

            def _count_due(sql: str, *params: Any) -> int:
                row = conn.execute(sql, params).fetchone()
                return _safe_int(row[0]) if row else 0

            upcoming_48h = _count_due(
                "SELECT COUNT(*) FROM deadlines WHERE datetime(due_date || ' ' || COALESCE(due_time,'00:00')) BETWEEN datetime(?) AND datetime(?)",
                now_s,
                in_48h,
            )
            upcoming_7d = _count_due(
                "SELECT COUNT(*) FROM deadlines WHERE datetime(due_date || ' ' || COALESCE(due_time,'00:00')) BETWEEN datetime(?) AND datetime(?)",
                now_s,
                in_7d,
            )
            overdue_deadlines = _count_due(
                "SELECT COUNT(*) FROM deadlines WHERE datetime(due_date || ' ' || COALESCE(due_time,'23:59')) < datetime(?)",
                now_s,
            )

            conflict_rows = conn.execute("SELECT severity, COUNT(*) as c FROM conflicts GROUP BY severity").fetchall()
            conflict_counts = {str(r["severity"]).lower(): _safe_int(r["c"]) for r in conflict_rows}
            total_conflicts = sum(conflict_counts.values())
            critical_conflicts = conflict_counts.get("critical", 0)

            checklist_rows = conn.execute(
                "SELECT SUM(CASE WHEN completed = 1 THEN 1 ELSE 0 END), COUNT(*), SUM(CASE WHEN completed = 0 THEN COALESCE(estimated_minutes,0) ELSE 0 END) FROM checklist_items"
            ).fetchone()
            checklist_completed = _safe_int(checklist_rows[0]) if checklist_rows else 0
            checklist_total = _safe_int(checklist_rows[1]) if checklist_rows else 0
            remaining_effort_minutes = _safe_int(checklist_rows[2]) if checklist_rows else 0
            completion_pct = round((checklist_completed / checklist_total) * 100, 1) if checklist_total else 0.0

            urgency_rows = conn.execute(
                "SELECT urgency, COUNT(*) as c FROM deadlines GROUP BY urgency"
            ).fetchall()
            urgency_breakdown = {"Critical": 0, "High": 0, "Medium": 0, "Low": 0}
            for row in urgency_rows:
                key = str(row["urgency"] or "medium").capitalize()
                if key in urgency_breakdown:
                    urgency_breakdown[key] = _safe_int(row["c"])

            cat_rows = conn.execute(
                "SELECT COALESCE(NULLIF(category,''), 'general') as category, COUNT(*) as c FROM notices GROUP BY COALESCE(NULLIF(category,''), 'general')"
            ).fetchall()
            category_breakdown = {str(r["category"]): _safe_int(r["c"]) for r in cat_rows}

        stress_score = (upcoming_48h * 2) + (upcoming_7d) + (critical_conflicts * 3) + overdue_deadlines
        if stress_score == 0:
            stress_level = "Calm"
        elif stress_score <= 3:
            stress_level = "Moderate"
        elif stress_score <= 7:
            stress_level = "High Crunch"
        else:
            stress_level = "Critical Overload"

        return {
            "total_notices": total_notices,
            "total_pages": total_pages,
            "total_deadlines": total_deadlines,
            "upcoming_48h": upcoming_48h,
            "upcoming_7d": upcoming_7d,
            "overdue_deadlines": overdue_deadlines,
            "critical_conflicts": critical_conflicts,
            "total_conflicts": total_conflicts,
            "checklist_completed": checklist_completed,
            "checklist_total": checklist_total,
            "completion_pct": completion_pct,
            "remaining_effort_minutes": remaining_effort_minutes,
            "urgency_breakdown": urgency_breakdown,
            "category_breakdown": category_breakdown,
            "stress_level": stress_level,
        }

    def search_pages_fts(self, query: str, limit: int = 10) -> list[dict[str, Any]]:
        """Return ranked FTS5 matches for notice pages with snippets."""
        self.init_db()
        q = (query or "").strip()
        if not q:
            return []
        # Use FTS5 MATCH with parameterized query.
        sql = """
            SELECT p.notice_id, p.notice_name, p.page_number, p.text, p.char_count,
                   snippet(notice_pages_fts, 1, '[', ']', ' ... ', 12) AS snippet,
                   bm25(notice_pages_fts) AS rank
            FROM notice_pages_fts
            JOIN notice_pages p ON p.id = notice_pages_fts.rowid
            WHERE notice_pages_fts MATCH ?
            ORDER BY rank ASC
            LIMIT ?
        """
        with self._connect() as conn:
            try:
                rows = conn.execute(sql, (q, limit)).fetchall()
            except sqlite3.OperationalError:
                # Fallback for queries with special chars: quote tokens.
                safe = " ".join(re.findall(r"[A-Za-z0-9_]+", q))
                if not safe:
                    return []
                rows = conn.execute(sql, (safe, limit)).fetchall()
        results: list[dict[str, Any]] = []
        for row in rows:
            chunk = PageChunk(
                notice_id=row["notice_id"],
                notice_name=row["notice_name"],
                page_number=row["page_number"],
                text=row["text"],
                char_count=row["char_count"],
            )
            results.append({"chunk": chunk, "snippet": row["snippet"], "rank": float(row["rank"])})
        return results

    def export_workspace_json(self) -> str:
        """Export full workspace state as a JSON string for backup."""
        self.init_db()
        payload = {
            "exported_at": _utc_now_iso(),
            "notices": self.get_all_notices(),
            "pages": [p.model_dump() for p in self.get_all_pages()],
            "deadlines": [d.model_dump() for d in self.get_all_deadlines()],
            "checklist": [c.model_dump() for c in self.get_checklist_items()],
            "conflicts": [c.model_dump() for c in self.get_conflicts()],
            "chat_history": [m.model_dump() for m in self.get_chat_history()],
            "student_profile": (self.get_student_profile().model_dump() if self.get_student_profile() else None),
            "dashboard_stats": self.get_dashboard_stats(),
        }
        return json.dumps(payload, ensure_ascii=False, indent=2)
