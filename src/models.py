"""Shared Pydantic models for ArikkAI."""

from __future__ import annotations

from pydantic import BaseModel, Field


class PageChunk(BaseModel):
    """A chunk of text extracted from a specific PDF page."""

    source_name: str = Field(..., description="Original notice/PDF filename")
    page_number: int = Field(..., ge=1, description="1-based page number")
    text: str = Field(..., description="Extracted text content for the page")


class DeadlineItem(BaseModel):
    """A deadline or important date mentioned in a notice."""

    title: str = Field(..., description="What the deadline is for")
    date: str = Field(..., description="Date/deadline text as stated or normalized")
    source_name: str = Field(..., description="Notice/PDF filename")
    page_number: int | None = Field(default=None, ge=1, description="1-based page number")
    notes: str | None = Field(default=None, description="Extra context")


class NoticeExtraction(BaseModel):
    """Structured information extracted from a notice."""

    source_name: str = Field(..., description="Notice/PDF filename")
    summary: str = Field(..., description="Concise summary of the notice")
    category: str = Field(..., description="Notice category (e.g., exam, scholarship, event)")
    deadlines: list[DeadlineItem] = Field(default_factory=list)
    eligibility: list[str] = Field(default_factory=list)
    required_docs: list[str] = Field(default_factory=list)


class ChecklistItem(BaseModel):
    """A personalized action item generated from notice requirements."""

    title: str = Field(..., description="Action to take")
    completed: bool = Field(default=False)
    source_name: str | None = Field(default=None, description="Related notice/PDF filename")
    due_date: str | None = Field(default=None, description="Related deadline, if any")
    notes: str | None = Field(default=None, description="Supporting details")


class ConflictAlert(BaseModel):
    """A detected conflict across notices (e.g., mismatched dates/details)."""

    description: str = Field(..., description="What conflicts")
    conflicting_items: list[str] = Field(default_factory=list, description="Conflicting values/items")
    sources: list[str] = Field(default_factory=list, description="Source notice filenames")
    page_numbers: list[int] = Field(default_factory=list, description="Relevant page numbers")


class ChatCitation(BaseModel):
    """A citation to a specific notice page used in a chat answer."""

    source_name: str = Field(..., description="Notice/PDF filename")
    page_number: int = Field(..., ge=1, description="1-based page number")
    snippet: str | None = Field(default=None, description="Short supporting excerpt")


class ChatResponse(BaseModel):
    """Grounded chat answer with page citations."""

    answer: str = Field(..., description="Answer grounded in uploaded notices")
    citations: list[ChatCitation] = Field(default_factory=list)
