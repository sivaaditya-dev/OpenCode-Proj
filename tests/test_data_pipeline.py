from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path

import pytest
from pypdf import PdfWriter

from src.config import PDFParseError
from src.database import DatabaseManager
from src.exporters import export_brief_markdown, export_deadlines_to_csv, export_deadlines_to_ics
from src.models import (
    ChatMessage,
    ChecklistItem,
    ConflictAlert,
    DeadlineItem,
    EligibilityRule,
    NoticeExtraction,
)
from src.pdf_parser import extract_fast_signals, parse_multiple_pdfs, parse_pdf_bytes, parse_pdf_file


SAMPLE_DIR = Path(__file__).resolve().parents[1] / "sample_notices"
EXPECTED_SAMPLES = [
    "01_End_Semester_Exam_Circular.pdf",
    "02_Merit_Cum_Means_Scholarship.pdf",
    "03_National_AI_Hackathon_Symposium.pdf",
    "04_Hostel_Fee_And_Mess_Renewal.pdf",
    "05_Revised_Lab_Assessment_Addendum.pdf",
    "06_Pre_Placement_Bootcamp_Notice.pdf",
]


def test_sample_pdfs_exist_and_parse_cleanly() -> None:
    for name in EXPECTED_SAMPLES:
        path = SAMPLE_DIR / name
        assert path.exists(), f"missing sample: {name}"

    notices = [parse_pdf_file(SAMPLE_DIR / name) for name in EXPECTED_SAMPLES]
    assert [n.page_count for n in notices] == [3, 2, 3, 2, 2, 2]
    assert all(n.page_count >= 2 for n in notices)
    assert all(n.word_count > 50 for n in notices)

    # 1-indexed pages and per-file page numbering
    for notice in notices:
        assert [p.page_number for p in notice.pages] == list(range(1, notice.page_count + 1))
        assert all(p.notice_name == notice.notice_name for p in notice.pages)
        assert all(p.char_count == len(p.text) for p in notice.pages)

    all_text = {n.notice_name: "\n".join(p.text for p in n.pages) for n in notices}
    n1 = all_text["01_End_Semester_Exam_Circular.pdf"]
    assert "2027-01-18 09:30 AM" in n1
    assert "2027-01-22 10:00 AM" in n1
    assert "AI Lab 3" in n1
    assert "Condonation form" in n1
    assert "Rs. 1,500" in n1
    assert "2027-01-16 03:00 PM" in n1
    assert "On-Duty (OD) leave is NOT valid" in n1

    n5 = all_text["05_Revised_Lab_Assessment_Addendum.pdf"]
    assert "KITE/EXAM/2027/01-ADD" in n5
    assert "08:30 AM" in n5
    assert "Spiral-Bound Lab Record" in n5
    assert "GitHub Commit Log Printout" in n5


def test_fast_signal_scanner_detects_key_patterns() -> None:
    notice = parse_pdf_file(SAMPLE_DIR / "04_Hostel_Fee_And_Mess_Renewal.pdf")
    signals = extract_fast_signals(notice)

    assert any("KITE/HOSTEL/2027/04" in ref for ref in signals["reference_numbers"])
    assert any("100" in amt for amt in signals["amounts"])
    assert any("2,000" in amt or "2000" in amt for amt in signals["amounts"])
    assert any("Mandatory" in s or "mandatory" in s.lower() for s in signals["fine_print_callouts"])

    n1 = parse_pdf_file(SAMPLE_DIR / "01_End_Semester_Exam_Circular.pdf")
    signals_n1 = extract_fast_signals(n1)
    joined = " ".join(signals_n1["percentages_or_cgpa"]).lower()
    assert "75" in joined or "%" in joined


def test_parse_errors_and_mixed_batch_handling() -> None:
    with pytest.raises(PDFParseError):
        parse_pdf_bytes(b"", "empty.pdf")

    with pytest.raises(PDFParseError):
        parse_pdf_bytes(b"not a pdf at all", "corrupt.pdf")

    # Blank PDF (no extractable text) should raise a clear PDFParseError.
    writer = PdfWriter()
    writer.add_blank_page(width=300, height=300)
    blank_path = Path(SAMPLE_DIR) / "_tmp_blank.pdf"
    try:
        with blank_path.open("wb") as f:
            writer.write(f)
        with pytest.raises(PDFParseError):
            parse_pdf_file(blank_path)
    finally:
        if blank_path.exists():
            blank_path.unlink()

    # Encrypted PDF should raise a clear PDFParseError.
    writer2 = PdfWriter()
    writer2.add_blank_page(width=300, height=300)
    writer2.encrypt("secret")
    encrypted_path = Path(SAMPLE_DIR) / "_tmp_encrypted.pdf"
    try:
        with encrypted_path.open("wb") as f:
            writer2.write(f)
        with pytest.raises(PDFParseError):
            parse_pdf_file(encrypted_path)
    finally:
        if encrypted_path.exists():
            encrypted_path.unlink()

    good = (SAMPLE_DIR / "02_Merit_Cum_Means_Scholarship.pdf").read_bytes()
    parsed, errors = parse_multiple_pdfs(
        [
            ("good.pdf", good),
            ("bad.pdf", b"broken"),
        ]
    )
    assert len(parsed) == 1
    assert parsed[0].notice_name == "good.pdf"
    assert len(errors) == 1
    assert "bad.pdf" in errors[0]


def test_database_manager_crud_fts_and_stats(tmp_path: Path) -> None:
    db = DatabaseManager(str(tmp_path / "arikkai.db"))
    db.init_db()

    parsed_1 = parse_pdf_file(SAMPLE_DIR / "01_End_Semester_Exam_Circular.pdf")
    parsed_2 = parse_pdf_file(SAMPLE_DIR / "05_Revised_Lab_Assessment_Addendum.pdf")

    extraction_1 = NoticeExtraction(
        notice_name=parsed_1.notice_name,
        title="End Semester Examination Circular",
        category="exam",
        urgency="high",
        executive_summary="End semester exam schedule and hall ticket rules.",
        key_points=["Carry hall ticket", "75% attendance required"],
        eligibility=EligibilityRule(summary="Students meeting attendance requirements"),
        required_documents=["Hall Ticket", "College ID Card"],
        penalties_and_warnings=["Rs. 1,500 condonation fee for 65%-74% attendance"],
        deadlines=[
            DeadlineItem(
                notice_name=parsed_1.notice_name,
                title="Theory Exam: CS301 AI Fundamentals",
                due_date="2027-01-18",
                due_time="09:30 AM",
                venue="Block A Hall 201",
                urgency="critical",
                penalty_or_note="Carry Hall Ticket and College ID",
                page_number=1,
            ),
            DeadlineItem(
                notice_name=parsed_1.notice_name,
                title="AI Lab Practical (External)",
                due_date="2027-01-22",
                due_time="10:00 AM",
                venue="AI Lab 3",
                urgency="high",
                penalty_or_note="Record + ID required",
                page_number=1,
            ),
        ],
    )

    notice_id_1 = db.save_notice(parsed_1, extraction_1)
    assert notice_id_1 > 0
    assert db.notice_exists_by_hash(parsed_1.file_hash) is True

    # Duplicate hash should not create a second notice row (upsert behavior).
    notice_id_1b = db.save_notice(parsed_1, extraction_1)
    assert notice_id_1b == notice_id_1
    notices = db.get_all_notices()
    assert len([n for n in notices if n["file_hash"] == parsed_1.file_hash]) == 1

    notice_id_2 = db.save_notice(parsed_2, None)
    assert notice_id_2 > 0
    assert len(db.get_all_notices()) == 2

    pages_n1 = db.get_all_pages(notice_id=notice_id_1)
    assert len(pages_n1) == parsed_1.page_count
    assert pages_n1[0].page_number == 1

    deadlines = db.get_all_deadlines(notice_id=notice_id_1)
    assert len(deadlines) == 2
    assert any(d.title.startswith("Theory Exam") for d in deadlines)

    # Checklist CRUD
    db.save_checklist_items(
        notice_id_1,
        [
            ChecklistItem(notice_id=notice_id_1, notice_name=parsed_1.notice_name, task="Download Hall Ticket", priority="high", due_date="2027-01-17", estimated_minutes=10, required_docs=["Hall Ticket"]),
            ChecklistItem(notice_id=notice_id_1, notice_name=parsed_1.notice_name, task="Pay condonation fee", priority="critical", due_date="2027-01-16", estimated_minutes=30, required_docs=["Condonation form"]),
        ],
    )
    items = db.get_checklist_items(notice_id=notice_id_1)
    assert len(items) == 2
    assert db.toggle_checklist_item(items[0].id, True) is True
    items_after = db.get_checklist_items(notice_id=notice_id_1)
    assert any(i.completed for i in items_after)

    manual_id = db.add_manual_checklist_item(
        ChecklistItem(notice_id=notice_id_1, notice_name=parsed_1.notice_name, task="Pack ID card", priority="medium", estimated_minutes=5)
    )
    assert manual_id > 0
    assert len(db.get_checklist_items(notice_id=notice_id_1)) == 3

    # Conflicts
    db.save_conflicts([
        ConflictAlert(severity="critical", conflict_type="time_collision", title="Lab vs Hackathon", description="Collision", notice_a=parsed_1.notice_name, page_a=1, notice_b=parsed_2.notice_name, page_b=1, conflicting_date="2027-01-22", recommended_action="Confirm revised slot"),
        ConflictAlert(severity="medium", conflict_type="policy_mismatch", title="OD rule mismatch", description="Mismatch", notice_a=parsed_1.notice_name, notice_b=parsed_2.notice_name),
    ])
    conflicts = db.get_conflicts()
    assert len(conflicts) == 2
    assert conflicts[0].severity == "critical"

    # Chat history
    db.save_chat_message(ChatMessage(role="user", content="When is the exam?"))
    db.save_chat_message(ChatMessage(role="assistant", content="2027-01-18 09:30 AM", confidence=0.9, follow_up_questions=["What documents are needed?"]))
    history = db.get_chat_history()
    assert len(history) == 2
    assert history[0].role == "user"
    db.clear_chat_history()
    assert db.get_chat_history() == []

    # Profile
    profile = {"name": "Asha", "department": "AI&DS", "year_of_study": 2, "cgpa": 8.4, "residency": "Hosteller", "scholarship_applicant": True}
    from src.models import StudentProfile
    db.save_student_profile(StudentProfile(**profile))
    loaded_profile = db.get_student_profile()
    assert loaded_profile is not None
    assert loaded_profile.name == "Asha"
    assert loaded_profile.scholarship_applicant is True

    # FTS search
    hits = db.search_pages_fts("Condonation Rs. 1,500", limit=5)
    assert len(hits) >= 1
    assert hits[0]["chunk"].notice_name == parsed_1.notice_name
    assert "snippet" in hits[0]

    # Dashboard stats
    stats = db.get_dashboard_stats()
    for key in [
        "total_notices", "total_pages", "total_deadlines", "upcoming_48h", "upcoming_7d", "overdue_deadlines",
        "critical_conflicts", "total_conflicts", "checklist_completed", "checklist_total", "completion_pct",
        "remaining_effort_minutes", "urgency_breakdown", "category_breakdown", "stress_level",
    ]:
        assert key in stats
    assert stats["total_notices"] == 2
    assert stats["total_pages"] == parsed_1.page_count + parsed_2.page_count
    assert stats["total_deadlines"] == 2
    assert stats["total_conflicts"] == 2
    assert stats["critical_conflicts"] == 1
    assert stats["checklist_total"] == 3
    assert stats["checklist_completed"] == 1
    assert stats["urgency_breakdown"]["Critical"] == 1
    assert stats["urgency_breakdown"]["High"] == 1
    assert "exam" in stats["category_breakdown"]
    assert stats["stress_level"] in {"Calm", "Moderate", "High Crunch", "Critical Overload"}

    # Cascade delete
    assert db.delete_notice(notice_id_1) is True
    assert db.get_notice_by_id(notice_id_1) is None
    assert db.get_all_pages(notice_id=notice_id_1) == []
    assert db.get_all_deadlines(notice_id=notice_id_1) == []
    assert db.get_checklist_items(notice_id=notice_id_1) == []
    # FTS should not return deleted notice
    hits_after = db.search_pages_fts("Condonation", limit=5)
    assert all(h["chunk"].notice_id != notice_id_1 for h in hits_after)

    # Workspace export
    exported = db.export_workspace_json()
    assert '"notices"' in exported
    assert '"dashboard_stats"' in exported


def test_exporters_ics_markdown_and_csv() -> None:
    deadlines = [
        DeadlineItem(notice_name="01_End_Semester_Exam_Circular.pdf", title="Theory Exam", due_date="2027-01-18", due_time="09:30 AM", venue="Block A Hall 201", urgency="critical", penalty_or_note="Carry Hall Ticket", page_number=1),
        DeadlineItem(notice_name="02_Merit_Cum_Means_Scholarship.pdf", title="Scholarship Submission", due_date="2027-01-18", due_time="04:00 PM", venue="Admin Block Room 104", urgency="high", penalty_or_note="Late submission not accepted", page_number=1),
        DeadlineItem(notice_name="06_Pre_Placement_Bootcamp_Notice.pdf", title="Bootcamp Registration", due_date="2027-01-25", due_time="06:00 PM", venue="Placement Cell Seminar Hall", urgency="medium", penalty_or_note="Deposit Rs. 250", page_number=1),
    ]
    ics = export_deadlines_to_ics(deadlines, calendar_name="ArikkAI Test")
    assert "BEGIN:VCALENDAR" in ics
    assert "END:VCALENDAR" in ics
    assert ics.count("BEGIN:VEVENT") == 3
    # Critical gets 3 alarms, high gets 2, medium gets 1
    assert ics.count("BEGIN:VALARM") == 6
    assert "PRIORITY:1" in ics
    assert "PRIORITY:3" in ics
    assert "PRIORITY:5" in ics
    assert "Block A Hall 201" in ics
    assert "Carry Hall Ticket" in ics

    extractions = [
        NoticeExtraction(
            notice_name="01_End_Semester_Exam_Circular.pdf",
            title="End Sem Exam",
            category="exam",
            urgency="critical",
            executive_summary="Exam schedule and rules.",
            key_points=["Theory exam on 2027-01-18"],
            required_documents=["Hall Ticket", "College ID Card"],
            penalties_and_warnings=["Rs. 1,500 condonation fee"],
            deadlines=[deadlines[0]],
        ),
        NoticeExtraction(
            notice_name="04_Hostel_Fee_And_Mess_Renewal.pdf",
            title="Hostel Renewal",
            category="hostel",
            urgency="high",
            executive_summary="Hostel fee renewal for hostellers.",
            required_documents=["Signed Anti-Ragging Affidavit", "Parent Consent Form", "College ID Card"],
            penalties_and_warnings=["Rs. 100/day late fine up to Rs. 2,000 cap"],
            deadlines=[],
        ),
    ]
    conflicts = [ConflictAlert(severity="critical", conflict_type="time_collision", title="Exam clash", description="Clash", notice_a="01", notice_b="03", recommended_action="Check addendum")]
    checklist = [ChecklistItem(notice_name="01_End_Semester_Exam_Circular.pdf", task="Carry Hall Ticket", priority="high", completed=False), ChecklistItem(notice_name="01_End_Semester_Exam_Circular.pdf", task="Pay fee", priority="critical", completed=True)]
    md = export_brief_markdown(extractions, conflicts=conflicts, checklist=checklist)
    assert "# ArikkAI Executive Notice Brief" in md
    assert "## Red-Flag Conflict Matrix" in md
    assert "## Master Document Packing List" in md
    assert "Signed Anti-Ragging Affidavit" in md
    assert "## Deadlines Table" in md
    assert "- [ ]" in md
    assert "- [x]" in md
    # Deduped in master packing list: College ID Card appears once in checklist section
    master_section = md.split("## Master Document Packing List", 1)[1].split("## Notice-by-Notice Summaries", 1)[0]
    assert master_section.count("College ID Card") == 1

    csv_text = export_deadlines_to_csv(deadlines)
    assert "notice_name,title,due_date" in csv_text.splitlines()[0]
    assert "Theory Exam" in csv_text
    assert "Bootcamp Registration" in csv_text
