from __future__ import annotations

import json
import os
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from src.config import GeminiConfigError, GeminiRateLimitError
from src.gemini_service import GeminiService
from src.models import (
    ChecklistItem,
    ConflictAlert,
    DeadlineItem,
    EligibilityMatch,
    EligibilityRule,
    NoticeExtraction,
    PageChunk,
    ParsedNotice,
    StudentProfile,
)


def _parsed_notice() -> ParsedNotice:
    return ParsedNotice(
        notice_id=101,
        notice_name="exam_notice.pdf",
        file_hash="abc123hash",
        page_count=2,
        word_count=120,
        pages=[
            PageChunk(
                notice_id=101,
                notice_name="exam_notice.pdf",
                page_number=1,
                text="End semester exam registration closes on 15/04/2026. Submit form to exam cell.",
                char_count=78,
            ),
            PageChunk(
                notice_id=101,
                notice_name="exam_notice.pdf",
                page_number=2,
                text="Late fee Rs. 500 per day after due date. Hall ticket and ID card required. Min CGPA 8.0 for merit list.",
                char_count=103,
            ),
        ],
    )


def _extraction_payload() -> dict:
    return {
        "notice_id": 999,  # should be backfilled to parsed notice id
        "notice_name": "WRONG_NAME.pdf",  # should be backfilled
        "title": "End Semester Exam Registration",
        "category": "exam",
        "urgency": "high",
        "executive_summary": "Students must register for end semester exams by the deadline.",
        "key_points": ["Registration required", "Late fee applies"],
        "deadlines": [
            {
                "id": None,
                "notice_id": 999,
                "notice_name": "WRONG_NAME.pdf",
                "title": "Exam registration deadline",
                "due_date": "15/04/2026",  # malformed for ISO, should be normalized
                "due_time": "5:00 PM",
                "venue": "Exam Cell",
                "urgency": "high",
                "penalty_or_note": "Late fee Rs. 500 per day",
                "page_number": 1,
            }
        ],
        "eligibility": {
            "summary": "Merit list requires minimum CGPA.",
            "departments": ["AI&DS", "AIDS", "All Departments?"],
            "years": [2, 3],
            "min_cgpa": 8.0,
            "residency_filter": "Hosteller",
            "extra_conditions": ["Ineligible if availing another scholarship waiver"],
        },
        "required_documents": ["Hall ticket", "ID card", "Hall ticket", "  ID card  "],
        "penalties_and_warnings": ["Late fee Rs. 500 per day after due date"],
        "contact_info": ["Exam Cell"],
    }


def _mock_response(text: str) -> SimpleNamespace:
    return SimpleNamespace(text=text)


class _FakeRateLimitError(Exception):
    def __init__(self, message: str = "429 RESOURCE_EXHAUSTED", status_code: int = 429):
        super().__init__(message)
        self.status_code = status_code


def test_missing_api_key_raises_config_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    # Clear cached settings and prevent local .env from repopulating the key.
    from src.config import get_settings
    import src.config as config_module

    monkeypatch.setattr(config_module, "load_dotenv", lambda *args, **kwargs: False)
    get_settings.cache_clear()
    service = GeminiService()
    with pytest.raises(GeminiConfigError):
        service._resolved_api_key()


def test_extract_notice_details_parses_and_sanitizes(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    from src.config import get_settings

    get_settings.cache_clear()

    service = GeminiService(api_key="test-key", model="gemini-helium")
    fake_client = MagicMock()
    fake_client.models.generate_content.return_value = _mock_response(json.dumps(_extraction_payload()))
    service._client = fake_client

    extraction = service.extract_notice_details(_parsed_notice())

    assert isinstance(extraction, NoticeExtraction)
    assert extraction.notice_id == 101
    assert extraction.notice_name == "exam_notice.pdf"
    assert extraction.deadlines[0].notice_id == 101
    assert extraction.deadlines[0].notice_name == "exam_notice.pdf"
    assert extraction.deadlines[0].due_date == "2026-04-15"
    assert extraction.deadlines[0].page_number == 1
    # required docs deduped
    assert extraction.required_documents == ["Hall ticket", "ID card"]
    # sanitizer preserves key fields
    assert extraction.title == "End Semester Exam Registration"

    # Verify structured output call shape
    call = fake_client.models.generate_content.call_args
    assert call.kwargs["model"] == "gemini-helium"
    config = call.kwargs["config"]
    assert getattr(config, "response_mime_type", None) == "application/json"


def test_extract_notice_details_uses_cache_for_identical_input(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    from src.config import get_settings

    get_settings.cache_clear()

    service = GeminiService(api_key="test-key", model="gemini-helium")
    fake_client = MagicMock()
    fake_client.models.generate_content.return_value = _mock_response(json.dumps(_extraction_payload()))
    service._client = fake_client

    parsed = _parsed_notice()
    first = service.extract_notice_details(parsed)
    second = service.extract_notice_details(parsed)

    assert first.notice_name == second.notice_name
    assert fake_client.models.generate_content.call_count == 1
    telemetry = service.get_usage_telemetry()
    assert telemetry["cache_hits"] >= 1
    assert telemetry["api_calls"] == 1

def test_retry_on_429_then_fallback_model(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    from src.config import get_settings

    get_settings.cache_clear()

    service = GeminiService(
        api_key="test-key",
        model="gemini-helium",
        fallback_model="gemini-3.5-flash-lite",
    )
    fake_client = MagicMock()

    # Primary model fails with 429 three times, fallback succeeds.
    fake_client.models.generate_content.side_effect = [
        _FakeRateLimitError("429 quota exhausted"),
        _FakeRateLimitError("429 quota exhausted"),
        _FakeRateLimitError("429 quota exhausted"),
        _mock_response(json.dumps(_extraction_payload())),
    ]
    service._client = fake_client

    sleeps: list[float] = []

    def _fake_sleep(seconds: float) -> None:
        sleeps.append(seconds)

    monkeypatch.setattr("src.gemini_service.time.sleep", _fake_sleep)
    monkeypatch.setattr("src.gemini_service.random.uniform", lambda a, b: 0.0)

    extraction = service.extract_notice_details(_parsed_notice())

    assert extraction.notice_name == "exam_notice.pdf"
    # 3 attempts on primary + 1 on fallback
    assert fake_client.models.generate_content.call_count == 4
    models_used = [call.kwargs["model"] for call in fake_client.models.generate_content.call_args_list]
    assert models_used[:3] == ["gemini-helium", "gemini-helium", "gemini-helium"]
    assert models_used[3] == "gemini-3.5-flash-lite"
    # exponential backoff delays (base 0.5, 1.0 for first two retries; third breaks to fallback)
    assert sleeps == [0.5, 1.0]
    telemetry = service.get_usage_telemetry()
    assert telemetry["fallback_triggers"] == 1
    assert telemetry["last_active_model"] == "gemini-3.5-flash-lite"


def test_evaluate_student_eligibility_deterministic_cgpa_and_residency(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    from src.config import get_settings

    get_settings.cache_clear()

    service = GeminiService(api_key="test-key")

    notice = NoticeExtraction(
        notice_id=1,
        notice_name="hostel_notice.pdf",
        title="Hostel Fee Renewal",
        eligibility=EligibilityRule(
            summary="Hostellers only, min CGPA 8.0",
            departments=["AI&DS"],
            years=[2, 3],
            min_cgpa=8.0,
            residency_filter="Hosteller",
            extra_conditions=[],
        ),
    )

    profile = StudentProfile(
        name="Ram",
        department="Artificial Intelligence and Data Science",
        year_of_study=2,
        cgpa=7.8,
        residency="Day Scholar",
    )

    # Force Gemini path to fail so we confirm deterministic fallback behavior.
    fake_client = MagicMock()
    fake_client.models.generate_content.side_effect = RuntimeError("api down")
    service._client = fake_client

    result = service.evaluate_student_eligibility(notice, profile)

    assert isinstance(result, EligibilityMatch)
    assert result.status == "not_eligible"
    # Must catch CGPA shortfall with exact gap
    assert any("7.80" in msg and "8.00" in msg and "-0.20" in msg for msg in result.missing_or_warning_criteria)
    # Must catch residency mismatch (hostel-only vs day scholar)
    assert any("residency" in msg.lower() and "day scholar" in msg.lower() for msg in result.missing_or_warning_criteria)
    # Department alias should match (AI&DS == Artificial Intelligence and Data Science)
    assert any("department matches" in msg.lower() or "department open" in msg.lower() for msg in result.matched_criteria)
    # Year should match
    assert any("year 2" in msg.lower() and "eligible" in msg.lower() for msg in result.matched_criteria)


def test_evaluate_student_eligibility_batch_and_semantic_merge(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    from src.config import get_settings

    get_settings.cache_clear()

    service = GeminiService(api_key="test-key")
    fake_client = MagicMock()

    # Gemini returns a nuanced maybe for the second notice (no hard fail) but we ensure hard fail stays not_eligible.
    llm_response = [
        {
            "notice_name": "scholarship.pdf",
            "status": "eligible",
            "reason": "LLM should not override hard fail.",
            "matched_criteria": ["All good"],
            "missing_or_warning_criteria": [],
        },
        {
            "notice_name": "seminar.pdf",
            "status": "maybe",
            "reason": "Student meets department/year but should confirm registration link.",
            "matched_criteria": ["Department matches", "Year matches"],
            "missing_or_warning_criteria": ["Confirm registration before deadline"],
        },
    ]
    fake_client.models.generate_content.return_value = _mock_response(json.dumps(llm_response))
    service._client = fake_client

    hard_fail_notice = NoticeExtraction(
        notice_id=1,
        notice_name="scholarship.pdf",
        title="Merit Scholarship",
        eligibility=EligibilityRule(min_cgpa=9.0, departments=["CSE"], years=[3]),
    )
    soft_notice = NoticeExtraction(
        notice_id=2,
        notice_name="seminar.pdf",
        title="AI Seminar",
        eligibility=EligibilityRule(departments=["CSE"], years=[3], extra_conditions=["Registration required on portal"]),
    )
    profile = StudentProfile(department="Computer Science and Engineering", year_of_study=3, cgpa=8.0, residency="Day Scholar")

    results = service.evaluate_student_eligibility([hard_fail_notice, soft_notice], profile)

    assert isinstance(results, list)
    assert len(results) == 2
    # Hard fail must remain not_eligible despite LLM saying eligible
    assert results[0].status == "not_eligible"
    assert any("-1.00" in m for m in results[0].missing_or_warning_criteria)
    # Soft notice can be refined by LLM
    assert results[1].status == "maybe"
    assert "confirm registration" in results[1].reason.lower() or results[1].missing_or_warning_criteria

def test_generate_action_checklist_filters_ineligible_and_handles_empty(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    from src.config import get_settings

    get_settings.cache_clear()

    service = GeminiService(api_key="test-key")

    # Empty input
    assert service.generate_action_checklist([], StudentProfile(name="Ram")) == []

    hostel_notice = NoticeExtraction(
        notice_id=1,
        notice_name="hostel_notice.pdf",
        title="Hostel Fee Renewal",
        urgency="high",
        eligibility=EligibilityRule(residency_filter="Hosteller"),
        deadlines=[
            DeadlineItem(
                notice_name="hostel_notice.pdf",
                title="Pay hostel fee",
                due_date="2026-04-20",
                urgency="high",
                page_number=1,
            )
        ],
        required_documents=["Hostel ID"],
    )
    exam_notice = NoticeExtraction(
        notice_id=2,
        notice_name="exam_notice.pdf",
        title="Exam Registration",
        urgency="critical",
        eligibility=EligibilityRule(departments=["AI&DS"], years=[3]),
        deadlines=[
            DeadlineItem(
                notice_name="exam_notice.pdf",
                title="Submit exam form",
                due_date="2026-04-15",
                urgency="critical",
                page_number=1,
            )
        ],
        required_documents=["Hall ticket", "ID card"],
    )

    profile = StudentProfile(
        name="Ram",
        department="Artificial Intelligence and Data Science",
        year_of_study=3,
        cgpa=8.5,
        residency="Day Scholar",
    )

    # Mock Gemini to return a clean checklist for the eligible notice only.
    fake_client = MagicMock()
    fake_client.models.generate_content.return_value = _mock_response(
        json.dumps(
            [
                {
                    "notice_id": 2,
                    "notice_name": "exam_notice.pdf",
                    "task": "Collect Hall ticket and ID card for exam registration",
                    "priority": "high",
                    "due_date": "2026-04-15",
                    "estimated_minutes": 20,
                    "required_docs": ["Hall ticket", "ID card"],
                    "completed": False,
                },
                {
                    "notice_id": 2,
                    "notice_name": "exam_notice.pdf",
                    "task": "Submit exam registration form at exam cell before deadline",
                    "priority": "critical",
                    "due_date": "2026-04-15",
                    "estimated_minutes": 30,
                    "required_docs": ["Hall ticket", "ID card"],
                    "completed": False,
                },
            ]
        )
    )
    service._client = fake_client

    items = service.generate_action_checklist([hostel_notice, exam_notice], profile)

    assert isinstance(items, list)
    assert len(items) >= 1
    # No hostel tasks should be present for a Day Scholar
    assert all("hostel" not in item.task.lower() for item in items)
    assert all(item.notice_name != "hostel_notice.pdf" for item in items)
    # Should be sorted by priority then due date (critical before high)
    priorities = [item.priority for item in items]
    assert priorities == sorted(priorities, key=lambda p: {"critical": 0, "high": 1, "medium": 2, "low": 3}[p])


def test_generate_action_checklist_fallback_when_gemini_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    from src.config import get_settings

    get_settings.cache_clear()

    service = GeminiService(api_key="test-key")
    fake_client = MagicMock()
    fake_client.models.generate_content.side_effect = RuntimeError("boom")
    service._client = fake_client

    notice = NoticeExtraction(
        notice_id=2,
        notice_name="exam_notice.pdf",
        title="Exam Registration",
        urgency="high",
        deadlines=[
            DeadlineItem(
                notice_name="exam_notice.pdf",
                title="Submit exam form",
                due_date="2026-04-15",
                urgency="high",
                page_number=1,
            )
        ],
        required_documents=["Hall ticket"],
    )
    profile = StudentProfile(department="CSE", year_of_study=3, cgpa=8.0, residency="Day Scholar")

    items = service.generate_action_checklist(notice, profile)
    assert len(items) >= 1
    assert any("submit exam form" in item.task.lower() for item in items)


def test_generate_whatsapp_digest_formats_conflicts_and_sections(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    from src.config import get_settings

    get_settings.cache_clear()

    service = GeminiService(api_key="test-key")
    fake_client = MagicMock()
    fake_client.models.generate_content.return_value = _mock_response(
        "*ArikkAI Notice Digest* (2 notices)\n\n"
        "*RED-ALERT CONFLICTS*\n- *Exam date mismatch*: Exam notice says Apr 15 but revision says Apr 16. Confirm with exam cell.\n\n"
        "*KEY DEADLINES*\n- Exam registration (exam_notice.pdf): 2026-04-15 5:00 PM @ Exam Cell (Late fee Rs. 500/day)\n\n"
        "*DOCUMENTS TO KEEP READY*\n- Hall ticket\n- ID card\n\n"
        "*HIDDEN FINE PRINT*\n- Late fee Rs. 500 per day after due date.\n\n"
        "_Source: ArikkAI_"
    )
    service._client = fake_client

    notices = [
        NoticeExtraction(
            notice_id=1,
            notice_name="exam_notice.pdf",
            title="Exam Registration",
            deadlines=[
                DeadlineItem(
                    notice_name="exam_notice.pdf",
                    title="Exam registration",
                    due_date="2026-04-15",
                    due_time="5:00 PM",
                    venue="Exam Cell",
                    urgency="high",
                    penalty_or_note="Late fee Rs. 500/day",
                    page_number=1,
                )
            ],
            required_documents=["Hall ticket", "ID card"],
            penalties_and_warnings=["Late fee Rs. 500 per day after due date."],
        )
    ]
    conflicts = [
        ConflictAlert(
            severity="high",
            conflict_type="date_mismatch",
            title="Exam date mismatch",
            description="Exam notice says Apr 15 but revision says Apr 16.",
            notice_a="exam_notice.pdf",
            notice_b="exam_revision.pdf",
            recommended_action="Confirm with exam cell.",
        )
    ]

    digest = service.generate_whatsapp_digest(notices, conflicts, tone="cr_pro")

    assert isinstance(digest, str)
    assert "*ArikkAI Notice Digest*" in digest
    assert "*RED-ALERT CONFLICTS*" in digest
    assert "Exam date mismatch" in digest
    assert "*KEY DEADLINES*" in digest
    assert "Hall ticket" in digest
    # ensure it's WhatsApp-friendly (no markdown headers)
    assert "\n# " not in digest


def test_generate_whatsapp_digest_handles_empty_input() -> None:
    service = GeminiService(api_key="test-key")
    digest = service.generate_whatsapp_digest([], [])
    assert "No notices available" in digest


def test_health_check_missing_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    from src.config import get_settings
    import src.config as config_module

    monkeypatch.setattr(config_module, "load_dotenv", lambda *args, **kwargs: False)
    get_settings.cache_clear()
    service = GeminiService()
    result = service.health_check()
    assert isinstance(result, dict)
    assert result["ok"] == "false"
    assert "GEMINI_API_KEY" in result["message"]


def test_health_check_success_mocked(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    from src.config import get_settings

    get_settings.cache_clear()

    service = GeminiService(api_key="test-key", model="gemini-helium")
    fake_client = MagicMock()
    fake_client.models.generate_content.return_value = _mock_response("OK")
    service._client = fake_client

    result = service.health_check()
    assert result["ok"] == "true"
    assert "Connected to gemini-helium" in result["message"]
    assert result["model"] == "gemini-helium"


@pytest.mark.skipif(not os.getenv("GEMINI_API_KEY"), reason="No live key")
def test_health_check_live() -> None:
    """Optional live integration test (runs only when GEMINI_API_KEY is set)."""
    service = GeminiService()
    result = service.health_check()
    assert isinstance(result, dict)
    assert "ok" in result
    assert "message" in result
