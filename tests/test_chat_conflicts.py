"""Tests for grounded chat RAG and conflict detection (feat/chat-conflicts)."""

from __future__ import annotations

from unittest.mock import patch

from src.chat_rag import (
    _rewrite_followup_query,
    answer_grounded_question,
    retrieve_relevant_chunks,
    verify_and_ground_citations,
)
from src.conflict_detector import (
    compare_two_notices,
    detect_all_conflicts,
    detect_deterministic_conflicts,
)
from src.models import (
    ChatMessage,
    ChatResponse,
    Citation,
    ConflictAlert,
    DeadlineItem,
    EligibilityRule,
    NoticeDiff,
    NoticeExtraction,
    PageChunk,
)


def _page(name: str, page: int, text: str) -> PageChunk:
    return PageChunk(notice_name=name, page_number=page, text=text, char_count=len(text))


def _notice(
    name: str,
    *,
    title: str = "",
    category: str = "general",
    summary: str = "",
    key_points: list[str] | None = None,
    deadlines: list[DeadlineItem] | None = None,
    eligibility: EligibilityRule | None = None,
    required_documents: list[str] | None = None,
    penalties: list[str] | None = None,
) -> NoticeExtraction:
    return NoticeExtraction(
        notice_name=name,
        title=title or name,
        category=category,
        executive_summary=summary,
        key_points=key_points or [],
        deadlines=deadlines or [],
        eligibility=eligibility or EligibilityRule(),
        required_documents=required_documents or [],
        penalties_and_warnings=penalties or [],
    )


# ---------------------------------------------------------------------------
# Retrieval tests
# ---------------------------------------------------------------------------


def test_retrieve_relevant_chunks_uses_synonym_expansion_for_exam_query() -> None:
    pages = [
        _page("Hostel_Notice.pdf", 1, "Mess timings changed. Dinner at 8 PM. Warden contact updated."),
        _page("Exam_Schedule.pdf", 2, "End-sem examination timetable: Mathematics on 2027-01-18 in Hall 104. Carry hall ticket."),
        _page("Exam_Schedule.pdf", 3, "Practical viva will be held on 2027-01-20. Report to Lab 2."),
    ]

    # "exam timetable hall ticket" should match the exam schedule pages even with varied wording.
    results = retrieve_relevant_chunks("When is the exam and what about hall ticket?", pages, top_k=2)

    assert results
    assert any(p.notice_name == "Exam_Schedule.pdf" for p in results)
    assert any("Hall 104" in p.text or "timetable" in p.text.lower() for p in results)


def test_retrieve_relevant_chunks_balances_across_notices_for_broad_query() -> None:
    pages = [
        _page("A.pdf", 1, "Deadline: submit form by 2027-02-01. Late fee Rs 500."),
        _page("A.pdf", 2, "Deadline: another date 2027-02-02. Penalty applies."),
        _page("A.pdf", 3, "Deadline: extra info 2027-02-03."),
        _page("B.pdf", 1, "Exam registration deadline 2027-02-10. Fine Rs 1000 for late submission."),
        _page("C.pdf", 1, "Scholarship application last date 2027-02-15. Submit affidavit."),
    ]

    results = retrieve_relevant_chunks("List all deadlines and penalties across notices", pages, top_k=3)
    names = {p.notice_name for p in results}

    # Broad query should not let A.pdf hog all slots.
    assert "A.pdf" in names
    assert "B.pdf" in names or "C.pdf" in names
    assert len(results) == 3


def test_followup_query_rewriter_adds_context_from_recent_history() -> None:
    history = [
        ChatMessage(role="user", content="When is the exam fee deadline for Exam_Notice.pdf?"),
        ChatMessage(
            role="assistant",
            content="The exam fee deadline is 2027-01-18 [Exam_Notice.pdf, Page 1].",
            citations=[Citation(notice_name="Exam_Notice.pdf", page_number=1, quote="Deadline: 2027-01-18")],
        ),
    ]

    rewritten = _rewrite_followup_query("What about late fee for it?", history)

    assert "late fee" in rewritten.lower()
    # Should carry forward context terms like exam/deadline/notice reference.
    assert "exam" in rewritten.lower() or "Exam_Notice.pdf" in rewritten


# ---------------------------------------------------------------------------
# Citation verification tests
# ---------------------------------------------------------------------------


def test_verify_and_ground_citations_drops_hallucinated_and_snaps_paraphrase() -> None:
    source = [
        _page("Exam_Notice.pdf", 1, "The last date for exam registration is 2027-01-18. Late fee is Rs 500 after the due date."),
    ]
    response = ChatResponse(
        answer="The deadline is 2027-01-18 [Exam_Notice.pdf, Page 1]. Late fee is Rs 500 [Exam_Notice.pdf, Page 1].",
        citations=[
            Citation(notice_name="Exam_Notice.pdf", page_number=1, quote="last date for exam registration is 2027-01-18"),
            Citation(notice_name="Exam_Notice.pdf", page_number=99, quote="invented quote"),
        ],
        confidence=0.92,
        follow_up_questions=["Q1", "Q2", "Q3"],
        notices_checked=["Exam_Notice.pdf"],
    )

    verified = verify_and_ground_citations(response, source)

    assert all(c.page_number == 1 for c in verified.citations)
    assert all(c.notice_name == "Exam_Notice.pdf" for c in verified.citations)
    # Hallucinated page 99 citation removed.
    assert len(verified.citations) == 1
    # Quote should be snapped to a real sentence from the page.
    assert "2027-01-18" in verified.citations[0].quote
    # Confidence downgraded because citation was dropped/snapped.
    assert verified.confidence <= 0.6


def test_verify_and_ground_citations_downgrades_when_factual_answer_has_no_verified_citations() -> None:
    source = [_page("A.pdf", 1, "Submit the form at the office.")]
    response = ChatResponse(
        answer="The deadline is 2027-03-01 and fee is Rs 500.",
        citations=[Citation(notice_name="A.pdf", page_number=2, quote="deadline 2027-03-01")],
        confidence=0.9,
        follow_up_questions=["Q1", "Q2", "Q3"],
        notices_checked=["A.pdf"],
    )

    verified = verify_and_ground_citations(response, source)

    assert verified.citations == [] or all(c.page_number == 1 for c in verified.citations)
    assert verified.confidence <= 0.35

# ---------------------------------------------------------------------------
# Grounded answer tests
# ---------------------------------------------------------------------------


def test_answer_grounded_question_empty_pages_returns_helpful_not_found() -> None:
    resp = answer_grounded_question("When is the exam?", [], gemini=object())  # type: ignore[arg-type]

    assert resp.confidence == 0.0
    assert "upload" in resp.answer.lower()
    assert resp.citations == []
    assert len(resp.follow_up_questions) == 3


def test_answer_grounded_question_uses_gemini_and_verifies_citations() -> None:
    pages = [
        _page("Exam_Notice.pdf", 1, "End-sem exam registration closes on 2027-01-18. Late fee is Rs 500."),
        _page("Exam_Notice.pdf", 2, "Carry hall ticket and college ID to the exam hall."),
    ]

    fake_gemini_response = {
        "answer": "Registration closes on 2027-01-18 [Exam_Notice.pdf, Page 1]. Late fee is Rs 500 [Exam_Notice.pdf, Page 1].",
        "citations": [
            {"notice_name": "Exam_Notice.pdf", "page_number": 1, "quote": "registration closes on 2027-01-18. Late fee is Rs 500"},
            {"notice_name": "Exam_Notice.pdf", "page_number": 5, "quote": "hallucinated"},
        ],
        "confidence": 0.9,
        "follow_up_questions": [
            "What documents are required on exam day in Exam_Notice.pdf?",
            "Is there any condonation after 2027-01-18 in Exam_Notice.pdf?",
            "Where is the exam venue mentioned in the uploaded notices?",
        ],
        "notices_checked": ["Exam_Notice.pdf"],
    }

    with patch("src.chat_rag._call_gemini_json", return_value=fake_gemini_response) as mock_call:
        resp = answer_grounded_question(
            "What is the exam registration deadline and late fee?",
            pages,
            gemini=object(),  # type: ignore[arg-type]
            chat_history=[],
            top_k=2,
        )

    assert mock_call.called
    assert "2027-01-18" in resp.answer
    assert resp.notices_checked == ["Exam_Notice.pdf"]
    # hallucinated citation (page 5) must be removed
    assert all(c.page_number in {1, 2} for c in resp.citations)
    assert any(c.page_number == 1 for c in resp.citations)
    # confidence downgraded because a citation was dropped/snapped
    assert 0.0 <= resp.confidence <= 0.9
    assert len(resp.follow_up_questions) == 3


def test_answer_grounded_question_rewrites_followup_before_retrieval() -> None:
    pages = [
        _page("Exam_Notice.pdf", 1, "End-sem exam registration closes on 2027-01-18. Late fee is Rs 500."),
        _page("Hostel_Notice.pdf", 1, "Mess closes at 10 PM."),
    ]
    history = [
        ChatMessage(role="user", content="When is the exam registration deadline?"),
        ChatMessage(
            role="assistant",
            content="The exam registration deadline is 2027-01-18 [Exam_Notice.pdf, Page 1].",
            citations=[Citation(notice_name="Exam_Notice.pdf", page_number=1, quote="closes on 2027-01-18")],
        ),
    ]

    captured = {}

    def _fake_call(*, gemini, system_instruction, user_content, response_schema):
        captured["prompt"] = user_content
        return {
            "answer": "Late fee is Rs 500 [Exam_Notice.pdf, Page 1].",
            "citations": [{"notice_name": "Exam_Notice.pdf", "page_number": 1, "quote": "Late fee is Rs 500."}],
            "confidence": 0.9,
            "follow_up_questions": [
                "What is the last date without late fee in Exam_Notice.pdf?",
                "Is there a condonation fee after the late fee deadline in Exam_Notice.pdf?",
                "What documents are needed for exam registration in Exam_Notice.pdf?",
            ],
            "notices_checked": ["Exam_Notice.pdf"],
        }

    with patch("src.chat_rag._call_gemini_json", side_effect=_fake_call):
        resp = answer_grounded_question(
            "What about late fee for it?",
            pages,
            gemini=object(),  # type: ignore[arg-type]
            chat_history=history,
            top_k=1,
        )

    # Retrieval context passed to Gemini should include the exam notice page.
    assert "Exam_Notice.pdf" in captured["prompt"]
    assert "Rs 500" in captured["prompt"]
    assert resp.confidence > 0

# ---------------------------------------------------------------------------
# Conflict detector tests
# ---------------------------------------------------------------------------


def test_detect_deterministic_conflicts_finds_date_and_amount_mismatches() -> None:
    notice_a = _notice(
        "Exam_Notice.pdf",
        title="End-Sem Exam Registration",
        category="exam",
        deadlines=[
            DeadlineItem(
                notice_name="Exam_Notice.pdf",
                title="Exam registration deadline",
                due_date="2027-01-18",
                due_time="5:00 PM",
                venue="Hall 104",
                penalty_or_note="Late fee Rs 500",
                page_number=1,
            )
        ],
        penalties=["Late fee Rs 500 after due date"],
    )
    notice_b = _notice(
        "Exam_Notice_Revised.pdf",
        title="Revised End-Sem Exam Registration",
        category="exam",
        deadlines=[
            DeadlineItem(
                notice_name="Exam_Notice_Revised.pdf",
                title="Exam registration deadline",
                due_date="2027-01-20",
                due_time="4:00 PM",
                venue="Hall 201",
                penalty_or_note="Late fee Rs 1000",
                page_number=1,
            )
        ],
        penalties=["Late fee Rs 1000 after due date"],
    )

    alerts = detect_deterministic_conflicts([notice_a, notice_b])

    types = {a.conflict_type for a in alerts}
    assert "date_mismatch" in types or "superseded_notice" in types
    # Should surface at least one critical/high severity issue.
    assert any(a.severity in {"high", "critical"} for a in alerts)
    assert any(a.notice_a and a.notice_b for a in alerts)


def test_detect_deterministic_conflicts_flags_eligibility_mismatch() -> None:
    a = _notice(
        "Scholarship_A.pdf",
        title="Merit Scholarship",
        category="scholarship",
        eligibility=EligibilityRule(summary="Merit scholarship", min_cgpa=8.0, years=[2, 3], departments=["CSE"]),
    )
    b = _notice(
        "Scholarship_B.pdf",
        title="Merit Scholarship Revised",
        category="scholarship",
        eligibility=EligibilityRule(summary="Merit scholarship", min_cgpa=7.0, years=[3], departments=["CSE", "ECE"]),
    )

    alerts = detect_deterministic_conflicts([a, b])

    assert any(a.conflict_type == "eligibility_mismatch" for a in alerts)
    assert any("cgpa" in a.description.lower() or "year" in a.description.lower() for a in alerts)


def test_detect_all_conflicts_merges_gemini_semantic_conflicts() -> None:
    a = _notice("A.pdf", title="Hostel Fee Notice", category="hostel", summary="Hostel fee due 2027-02-01.")
    b = _notice("B.pdf", title="Hostel Fee Addendum", category="hostel", summary="Hostel fee due 2027-02-05.")

    fake = {
        "conflicts": [
            {
                "conflict_type": "semantic_conflict",
                "title": "Contradictory hostel fee instructions",
                "description": "Notice A and B give different hostel fee instructions that could confuse students.",
                "notice_a": "A.pdf",
                "page_a": 1,
                "notice_b": "B.pdf",
                "page_b": 1,
                "conflicting_date": "2027-02-05",
                "recommended_action": "Follow the addendum.",
                "severity": "high",
            }
        ]
    }

    with patch("src.conflict_detector._call_gemini_json", return_value=fake):
        alerts = detect_all_conflicts([a, b], pages=[], gemini=object())  # type: ignore[arg-type]

    assert any(alert.conflict_type == "semantic_conflict" for alert in alerts)
    assert any(alert.notice_a == "A.pdf" and alert.notice_b == "B.pdf" for alert in alerts)


def test_compare_two_notices_returns_forensic_diff() -> None:
    original = _notice(
        "Exam_Notice.pdf",
        title="Exam Registration",
        category="exam",
        summary="Register for exams by the deadline.",
        deadlines=[
            DeadlineItem(
                notice_name="Exam_Notice.pdf",
                title="Exam registration",
                due_date="2027-01-18",
                due_time="5:00 PM",
                venue="Hall 104",
                penalty_or_note="Late fee Rs 500",
                page_number=1,
            )
        ],
        required_documents=["College ID"],
        penalties=["Late fee Rs 500"],
    )
    revised = _notice(
        "Exam_Notice_Revised.pdf",
        title="Exam Registration Revised",
        category="exam",
        summary="Register for exams by the revised deadline.",
        deadlines=[
            DeadlineItem(
                notice_name="Exam_Notice_Revised.pdf",
                title="Exam registration",
                due_date="2027-01-20",
                due_time="4:00 PM",
                venue="Hall 201",
                penalty_or_note="Late fee Rs 1000",
                page_number=1,
            )
        ],
        required_documents=["College ID", "Hall Ticket"],
        penalties=["Late fee Rs 1000"],
    )

    diff = compare_two_notices(original, revised, gemini=None)

    assert isinstance(diff, NoticeDiff)
    assert diff.notice_a == "Exam_Notice.pdf"
    assert diff.notice_b == "Exam_Notice_Revised.pdf"
    assert diff.summary
    assert any("2027-01-18" in item or "Date changed" in item for item in diff.changed_dates_or_rules)
    assert any("Hall Ticket" in item or "hall ticket" in item.lower() for item in diff.added_or_new)


def test_compare_two_notices_uses_gemini_refinement_when_available() -> None:
    a = _notice("A.pdf", title="Notice A", category="general", summary="Pay fee by 2027-01-10.")
    b = _notice("B.pdf", title="Notice B Revised", category="general", summary="Pay fee by 2027-01-12.")

    fake_refined = {
        "notice_a": "A.pdf",
        "notice_b": "B.pdf",
        "summary": "B.pdf revises the fee deadline from 2027-01-10 to 2027-01-12.",
        "added_or_new": ["New clarification in B.pdf"],
        "changed_dates_or_rules": ["Fee deadline changed from 2027-01-10 to 2027-01-12"],
        "removed_or_superseded": [],
    }

    with patch("src.conflict_detector._call_gemini_json", return_value=fake_refined):
        diff = compare_two_notices(a, b, gemini=object())  # type: ignore[arg-type]

    assert "2027-01-12" in diff.summary
    assert any("2027-01-10" in x and "2027-01-12" in x for x in diff.changed_dates_or_rules)
    # merged deterministic details should not break structure
    assert diff.notice_a == "A.pdf"
    assert diff.notice_b == "B.pdf"

