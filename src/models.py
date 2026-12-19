"""Shared Pydantic v2 models for ArikkAI."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class StudentProfile(BaseModel):
    """Student details used for eligibility matching and personalization."""

    name: str = ""
    department: str = ""
    year_of_study: int | None = Field(default=None, ge=1, le=10)
    cgpa: float | None = Field(default=None, ge=0.0, le=10.0)
    residency: str = ""
    scholarship_applicant: bool = False


class PageChunk(BaseModel):
    """Text extracted from a single notice page."""

    notice_id: int | None = Field(default=None, description="Database notice ID, if saved")
    notice_name: str = Field(..., description="Original notice/PDF filename")
    page_number: int = Field(..., ge=1, description="1-based page number")
    text: str = Field(..., description="Extracted page text")
    char_count: int = Field(default=0, ge=0, description="Character count for the page text")


class DeadlineItem(BaseModel):
    """A deadline or important date mentioned in a notice."""

    id: int | None = Field(default=None, description="Database row ID, if saved")
    notice_id: int | None = Field(default=None, description="Database notice ID, if saved")
    notice_name: str = Field(..., description="Source notice/PDF filename")
    title: str = Field(..., description="What the deadline is for")
    due_date: str = Field(..., description="Deadline date (ISO or normalized text)")
    due_time: str | None = Field(default=None, description="Deadline time, if available")
    venue: str | None = Field(default=None, description="Venue/location, if applicable")
    urgency: Literal["low", "medium", "high", "critical"] = "medium"
    penalty_or_note: str | None = Field(default=None, description="Penalty or extra note")
    page_number: int | None = Field(default=None, ge=1, description="1-based page number")


class EligibilityRule(BaseModel):
    """Eligibility constraints extracted from a notice."""

    summary: str = ""
    departments: list[str] = Field(default_factory=list)
    years: list[int] = Field(default_factory=list)
    min_cgpa: float | None = Field(default=None, ge=0.0, le=10.0)
    residency_filter: str | None = None
    extra_conditions: list[str] = Field(default_factory=list)


class NoticeExtraction(BaseModel):
    """Structured information extracted from a notice."""

    notice_id: int | None = Field(default=None, description="Database notice ID, if saved")
    notice_name: str = Field(..., description="Source notice/PDF filename")
    title: str = ""
    category: str = "general"
    urgency: Literal["low", "medium", "high", "critical"] = "medium"
    executive_summary: str = ""
    key_points: list[str] = Field(default_factory=list)
    deadlines: list[DeadlineItem] = Field(default_factory=list)
    eligibility: EligibilityRule = Field(default_factory=EligibilityRule)
    required_documents: list[str] = Field(default_factory=list)
    penalties_and_warnings: list[str] = Field(default_factory=list)
    contact_info: list[str] = Field(default_factory=list)


class EligibilityMatch(BaseModel):
    """Result of matching a notice against a student profile."""

    notice_id: int | None = None
    notice_name: str
    status: Literal["eligible", "not_eligible", "maybe", "unknown"] = "unknown"
    reason: str = ""
    matched_criteria: list[str] = Field(default_factory=list)
    missing_or_warning_criteria: list[str] = Field(default_factory=list)


class ChecklistItem(BaseModel):
    """A personalized action item for a notice."""

    id: int | None = Field(default=None, description="Database row ID, if saved")
    notice_id: int | None = Field(default=None, description="Related notice ID")
    notice_name: str = ""
    task: str = Field(..., description="Action to take")
    priority: Literal["low", "medium", "high", "critical"] = "medium"
    due_date: str | None = None
    estimated_minutes: int | None = Field(default=None, ge=0)
    required_docs: list[str] = Field(default_factory=list)
    completed: bool = False


class ConflictAlert(BaseModel):
    """A detected conflict across two notices."""

    id: int | None = Field(default=None, description="Database row ID, if saved")
    severity: Literal["low", "medium", "high", "critical"] = "medium"
    conflict_type: str = Field(..., description="Type of conflict (e.g., date_mismatch)")
    title: str = Field(..., description="Short conflict title")
    description: str = Field(..., description="What conflicts and why it matters")
    notice_a: str = ""
    page_a: int | None = Field(default=None, ge=1)
    notice_b: str = ""
    page_b: int | None = Field(default=None, ge=1)
    conflicting_date: str | None = None
    recommended_action: str = ""


class Citation(BaseModel):
    """A page-level citation supporting an answer."""

    notice_name: str = Field(..., description="Notice/PDF filename")
    page_number: int = Field(..., ge=1, description="1-based page number")
    quote: str = ""


class ChatMessage(BaseModel):
    """A chat message stored in history."""

    role: Literal["user", "assistant"]
    content: str
    citations: list[Citation] = Field(default_factory=list)
    confidence: float | None = Field(default=None, ge=0.0, le=1.0)
    follow_up_questions: list[str] = Field(default_factory=list)
    timestamp: str | None = None


class ChatResponse(BaseModel):
    """Grounded chat answer with citations and follow-ups."""

    answer: str = Field(..., description="Answer grounded in uploaded notices")
    citations: list[Citation] = Field(default_factory=list)
    confidence: float = Field(default=0.0, ge=0.0, le=1.0)
    follow_up_questions: list[str] = Field(default_factory=list)
    notices_checked: list[str] = Field(default_factory=list)


class NoticeDiff(BaseModel):
    """Comparison between two notice versions/notices."""

    notice_a: str
    notice_b: str
    summary: str = ""
    added_or_new: list[str] = Field(default_factory=list)
    changed_dates_or_rules: list[str] = Field(default_factory=list)
    removed_or_superseded: list[str] = Field(default_factory=list)


class ParsedNotice(BaseModel):
    """Parsed PDF metadata and page chunks."""

    notice_id: int | None = Field(default=None, description="Database notice ID, if saved")
    notice_name: str = Field(..., description="Original notice/PDF filename")
    file_hash: str = Field(..., description="Hash of PDF bytes for deduplication")
    page_count: int = Field(..., ge=0)
    word_count: int = Field(default=0, ge=0)
    pages: list[PageChunk] = Field(default_factory=list)
