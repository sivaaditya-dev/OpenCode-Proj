"""Smoke tests for the ArikkAI Streamlit UI."""

from __future__ import annotations

from pathlib import Path

from streamlit.testing.v1 import AppTest

from src.ui.components import (
    _countdown_label,
    _esc,
    _highlight_citations_html,
    _normalize_notice_dict,
)


def test_esc_escapes_script_tags() -> None:
    raw = '<script>alert(1)</script>'
    escaped = _esc(raw)
    assert '<script>' not in escaped
    assert '&lt;script&gt;alert(1)&lt;/script&gt;' == escaped


def test_highlight_citations_escapes_html_and_marks_citations() -> None:
    text = 'See <script>alert(1)</script> [Notice A, Page 2] for details.'
    out = _highlight_citations_html(text)
    assert '<script>' not in out
    assert '&lt;script&gt;alert(1)&lt;/script&gt;' in out
    assert '<span class="citation-chip">[Notice A, Page 2]</span>' in out


def test_helpers_handle_empty_edge_cases() -> None:
    assert _esc(None) == ""
    assert _esc("") == ""
    assert _highlight_citations_html("") == ""
    # no citation present
    out = _highlight_citations_html("No citations here")
    assert "No citations here" in out
    # odd but safe
    label, cls = _countdown_label(None)
    assert label == "DATE TBD"
    assert isinstance(cls, str)


def test_normalize_notice_dict_handles_missing_keys() -> None:
    out = _normalize_notice_dict({})
    assert out["name"] == "Unnamed notice"
    assert out["page_count"] == 0
    assert out["id"] is None


def test_app_boots_cleanly_with_stubs(monkeypatch) -> None:
    """App should boot without unhandled exceptions when backends are stubs and key is unset."""
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GEMINI_MODEL", raising=False)
    monkeypatch.delenv("GEMINI_FALLBACK_MODEL", raising=False)
    monkeypatch.delenv("ARIKKAI_DB_PATH", raising=False)

    app_path = Path(__file__).resolve().parents[1] / "app.py"
    at = AppTest.from_file(str(app_path), default_timeout=30)
    at.run()

    # No uncaught exceptions during render
    assert not at.exception, f"App booted with exception: {at.exception[0].value!r}"

    # Basic smoke: tabs render (4 tabs)
    assert len(at.tabs) == 4

def test_render_helpers_handle_edge_case_data() -> None:
    """UI render functions should not crash on empty/minimal data."""

    def _render():
        from src.ui.components import (
            render_chat_message,
            render_conflict_card,
            render_crunch_timeline,
            render_deadline_card,
            render_empty_onboarding,
            render_notice_card,
        )

        render_empty_onboarding()
        render_notice_card({}, eligibility_match=None)
        render_notice_card(
            {
                "notice_name": "x.pdf",
                "title": "Test <b>",
                "category": "exam",
                "urgency": "critical",
                "executive_summary": "Summary",
                "key_points": ["a"],
                "required_documents": ["ID <card>"],
                "penalties_and_warnings": ["Late fee <script>"],
                "contact_info": ["office@example.com"],
                "eligibility": {
                    "summary": "All",
                    "departments": ["CSE"],
                    "years": [2],
                    "min_cgpa": 7.0,
                    "extra_conditions": ["None"],
                },
            },
            eligibility_match={
                "status": "eligible",
                "reason": "ok",
                "matched_criteria": ["CGPA"],
                "missing_or_warning_criteria": [],
            },
        )
        render_conflict_card(
            {
                "severity": "high",
                "conflict_type": "date_mismatch",
                "title": "Clash <script>",
                "description": "desc",
                "notice_a": "A.pdf",
                "page_a": 1,
                "notice_b": "B.pdf",
                "page_b": 2,
                "conflicting_date": "2026-04-10",
                "recommended_action": "Check office",
            }
        )
        render_crunch_timeline([])
        render_crunch_timeline(
            [{"title": "Exam", "due_date": "2026-04-10", "notice_name": "A.pdf", "urgency": "critical"}]
        )
        render_deadline_card({"title": "Fee", "due_date": "2099-01-01", "notice_name": "N.pdf", "page_number": 1})
        render_chat_message({"role": "user", "content": "hi <script>", "citations": [], "confidence": None})
        render_chat_message(
            {
                "role": "assistant",
                "content": "See [N.pdf, Page 1]",
                "citations": [{"notice_name": "N.pdf", "page_number": 1, "quote": "<b>quote</b>"}],
                "confidence": 0.9,
                "follow_up_questions": ["next?"],
            }
        )

    at = AppTest.from_function(_render, default_timeout=30)
    at.run()
    assert not at.exception, f"Render failed: {at.exception[0].value!r}"
