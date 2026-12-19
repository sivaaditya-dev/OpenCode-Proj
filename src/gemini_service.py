"""Gemini-powered extraction and generation services using the official google-genai SDK."""

from __future__ import annotations

from src.models import (
    ChecklistItem,
    ConflictAlert,
    EligibilityMatch,
    NoticeExtraction,
    ParsedNotice,
    StudentProfile,
)


class GeminiService:
    """Wrapper around the official google-genai client.

    Uses `from google import genai` (never the deprecated google-generativeai package).
    """

    def __init__(
        self,
        api_key: str | None = None,
        model: str | None = None,
        fallback_model: str | None = None,
    ) -> None:
        """Initialize the Gemini service configuration.

        Args:
            api_key: Gemini API key. When omitted, load from settings/env.
            model: Primary model name.
            fallback_model: Fallback model name used when the primary model fails.
        """
        self.api_key = api_key
        self.model = model
        self.fallback_model = fallback_model

    def health_check(self) -> dict[str, str]:
        """Verify Gemini configuration/connectivity and return status details."""
        raise NotImplementedError

    def extract_notice_details(self, parsed_notice: ParsedNotice) -> NoticeExtraction:
        """Extract structured notice details from parsed PDF content."""
        raise NotImplementedError

    def evaluate_student_eligibility(
        self,
        notice: NoticeExtraction,
        profile: StudentProfile,
    ) -> EligibilityMatch:
        """Evaluate whether a student profile matches a notice's eligibility rules."""
        raise NotImplementedError

    def generate_action_checklist(
        self,
        notice: NoticeExtraction,
        profile: StudentProfile | None = None,
    ) -> list[ChecklistItem]:
        """Generate a personalized action checklist for a notice."""
        raise NotImplementedError

    def generate_whatsapp_digest(
        self,
        notices: list[NoticeExtraction],
        *,
        checklist: list[ChecklistItem] | None = None,
        conflicts: list[ConflictAlert] | None = None,
    ) -> str:
        """Generate a short WhatsApp-friendly digest for notices."""
        raise NotImplementedError
