"""Streamlit page/tab renderers for ArikkAI."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any

import streamlit as st

from src.chat_rag import answer_grounded_question
from src.config import (
    GeminiAPIError,
    GeminiConfigError,
    GeminiRateLimitError,
    PDFParseError,
    get_settings,
)
from src.conflict_detector import compare_two_notices, detect_all_conflicts
from src.exporters import export_brief_markdown, export_deadlines_to_ics
from src.gemini_service import GeminiService
from src.models import ChatMessage, ChecklistItem, StudentProfile
from src.pdf_parser import parse_multiple_pdfs, parse_pdf_bytes
from src.ui.components import (
    _as_list,
    _esc,
    _get,
    render_chat_message,
    render_conflict_card,
    render_crunch_timeline,
    render_deadline_card,
    render_empty_onboarding,
    render_notice_card,
)


# -----------------------------
# Shared helpers
# -----------------------------

def _safe_call(fn, *args, default=None, label: str = "Operation", **kwargs):
    """Run a backend call safely and surface friendly errors."""
    try:
        return fn(*args, **kwargs), None
    except NotImplementedError:
        return default, f"{label} is not wired yet (backend stub). It will work once the module is implemented."
    except GeminiConfigError as e:
        return default, f"Gemini config issue: {e}"
    except GeminiRateLimitError as e:
        return default, f"Gemini rate limit: {e}"
    except GeminiAPIError as e:
        return default, f"Gemini API error: {e}"
    except PDFParseError as e:
        return default, f"PDF parse error: {e}"
    except FileNotFoundError as e:
        return default, f"File not found: {e}"
    except Exception as e:
        return default, f"{label} failed: {e}"


def _show_error(msg: str | None, kind: str = "warning") -> None:
    if not msg:
        return
    if kind == "error":
        st.error(msg)
    elif kind == "info":
        st.info(msg)
    else:
        st.warning(msg)


def _get_db():
    return st.session_state.get("db")


def _get_gemini() -> GeminiService | None:
    return st.session_state.get("gemini")


def _get_profile() -> StudentProfile | None:
    return st.session_state.get("student_profile")


def _ensure_state_defaults() -> None:
    st.session_state.setdefault("active_tab", "Command Center")
    st.session_state.setdefault("chat_draft", "")
    st.session_state.setdefault("pending_chat_prompt", None)
    st.session_state.setdefault("extractions_cache", {})  # notice_name -> NoticeExtraction
    st.session_state.setdefault("eligibility_cache", {})   # notice_name -> EligibilityMatch
    st.session_state.setdefault("last_digest", "")
    st.session_state.setdefault("last_diff", None)
    st.session_state.setdefault("last_diff_error", None)
    st.session_state.setdefault("last_answer_followups", [])


def _normalize_notice_row(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": row.get("id", row.get("notice_id")),
        "notice_name": row.get("notice_name", row.get("name", row.get("filename", "Unnamed notice"))),
        "page_count": row.get("page_count", row.get("pages", 0)) or 0,
        "file_hash": row.get("file_hash", ""),
        "raw": row,
    }


def _load_notices() -> tuple[list[dict[str, Any]], str | None]:
    db = _get_db()
    if db is None:
        return [], "Database is not initialized."
    rows, err = _safe_call(db.get_all_notices, default=[], label="Loading notices")
    notices = []
    for r in (rows or []):
        if isinstance(r, dict):
            notices.append(_normalize_notice_row(r))
        else:
            # tolerate objects
            notices.append(_normalize_notice_row({
                "id": _get(r, "id", None),
                "notice_name": _get(r, "notice_name", "Unnamed notice"),
                "page_count": _get(r, "page_count", 0),
            }))
    return notices, err


def _load_deadlines() -> tuple[list[Any], str | None]:
    db = _get_db()
    if db is None:
        return [], "Database is not initialized."
    items, err = _safe_call(db.get_all_deadlines, default=[], label="Loading deadlines")
    return list(items or []), err


def _load_conflicts() -> tuple[list[Any], str | None]:
    db = _get_db()
    if db is None:
        return [], "Database is not initialized."
    items, err = _safe_call(db.get_conflicts, default=[], label="Loading conflicts")
    return list(items or []), err


def _load_checklist() -> tuple[list[Any], str | None]:
    db = _get_db()
    if db is None:
        return [], "Database is not initialized."
    items, err = _safe_call(db.get_checklist_items, default=[], label="Loading checklist")
    return list(items or []), err


def _load_chat_history() -> tuple[list[Any], str | None]:
    db = _get_db()
    if db is None:
        return [], "Database is not initialized."
    items, err = _safe_call(db.get_chat_history, default=[], label="Loading chat history")
    return list(items or []), err


def _load_stats() -> dict[str, Any]:
    db = _get_db()
    if db is None:
        return {}
    stats, _err = _safe_call(db.get_dashboard_stats, default={}, label="Loading dashboard stats")
    if not isinstance(stats, dict):
        return {}
    # safe defaults / normalize common key names
    return {
        "total_notices": stats.get("total_notices", stats.get("notices_analyzed", 0)) or 0,
        "total_pages": stats.get("total_pages", stats.get("pages_scanned", 0)) or 0,
        "total_deadlines": stats.get("total_deadlines", stats.get("deadlines_tracked", 0)) or 0,
        "active_conflicts": stats.get("active_conflicts", stats.get("conflicts", 0)) or 0,
        "deadlines_next_48h": stats.get("deadlines_next_48h", stats.get("due_48h", 0)) or 0,
        "deadlines_next_7d": stats.get("deadlines_next_7d", stats.get("due_7d", 0)) or 0,
        "checklist_completed": stats.get("checklist_completed", stats.get("completed_tasks", 0)) or 0,
        "checklist_total": stats.get("checklist_total", stats.get("total_tasks", 0)) or 0,
        "remaining_effort_minutes": stats.get("remaining_effort_minutes", stats.get("remaining_minutes", 0)) or 0,
        "pending_checklist_items": stats.get("pending_checklist_items", stats.get("pending_tasks", 0)) or 0,
    }


def _all_extractions() -> list[Any]:
    # Prefer session cache; it holds real NoticeExtraction objects from this run.
    cache = st.session_state.get("extractions_cache", {}) or {}
    return list(cache.values())


def _extraction_for_notice(notice_name: str) -> Any | None:
    cache = st.session_state.get("extractions_cache", {}) or {}
    return cache.get(notice_name)


def _eligibility_for_notice(notice_name: str) -> Any | None:
    cache = st.session_state.get("eligibility_cache", {}) or {}
    return cache.get(notice_name)


def _save_extraction_to_cache(extraction: Any) -> None:
    name = _get(extraction, "notice_name", None)
    if name:
        st.session_state.setdefault("extractions_cache", {})[str(name)] = extraction


def _save_eligibility_to_cache(match: Any) -> None:
    name = _get(match, "notice_name", None)
    if name:
        st.session_state.setdefault("eligibility_cache", {})[str(name)] = match


def _make_gemini(model: str | None = None) -> GeminiService:
    settings = get_settings(require_api_key=False)
    return GeminiService(
        api_key=settings.gemini_api_key or None,
        model=model or settings.gemini_model,
        fallback_model=settings.gemini_fallback_model,
    )


def _friendly_exception_banner(exc: Exception) -> None:
    if isinstance(exc, GeminiConfigError):
        st.error(f"Gemini configuration error: {exc}")
    elif isinstance(exc, GeminiRateLimitError):
        st.warning(f"Gemini rate limit hit: {exc}")
    elif isinstance(exc, GeminiAPIError):
        st.error(f"Gemini API error: {exc}")
    elif isinstance(exc, PDFParseError):
        st.error(f"PDF parsing error: {exc}")
    elif isinstance(exc, NotImplementedError):
        st.info("This backend feature is not wired yet (stub). The UI is ready and will light up once the module is implemented.")
    else:
        st.error(f"Something went wrong: {exc}")


def _run_pipeline(files: list[tuple[str, bytes]], *, use_sample: bool = False) -> None:
    """Analyze uploaded PDFs end-to-end with status feedback."""
    db = _get_db()
    gemini = _get_gemini()
    profile = _get_profile()
    if db is None:
        st.error("Database is not available.")
        return
    if not files:
        st.warning("No PDF files to analyze.")
        return

    status_fn = getattr(st, "status", None)
    if status_fn is None:
        class _DummyStatus:
            def write(self, *a, **k): st.write(*a)
            def update(self, **k): pass
        progress = _DummyStatus()
        st.info("⚡ ArikkAI Analysis Pipeline running...")
    else:
        progress = status_fn("⚡ ArikkAI Analysis Pipeline", expanded=True)
    saved_count = 0
    skipped = 0
    errors: list[str] = []
    try:
        progress.write("1) Parsing PDFs...")
        parsed_notices = []
        for name, data in files:
            try:
                parsed = parse_pdf_bytes(data, name)
                parsed_notices.append(parsed)
            except NotImplementedError:
                # Fallback: try parse_multiple_pdfs for the whole batch once
                try:
                    batch = parse_multiple_pdfs([(n, d) for n, d in files])
                    if isinstance(batch, tuple) and len(batch) == 2:
                        batch_notices, batch_errors = batch
                        parsed_notices = list(batch_notices or [])
                        errors.extend([str(e) for e in (batch_errors or [])])
                    else:
                        parsed_notices = list(batch or [])
                    break
                except Exception:
                    raise
            except Exception as e:
                errors.append(f"{name}: {e}")

        if not parsed_notices:
            progress.update(label="Pipeline stopped", state="error")
            if errors:
                for err in errors:
                    st.error(err)
            else:
                st.info("No parsed notices were produced. The PDF parser may not be implemented yet.")
            return

        progress.write(f"2) Checking duplicates & preparing {len(parsed_notices)} notice(s)…")
        to_process = []
        for parsed in parsed_notices:
            file_hash = _get(parsed, "file_hash", "")
            exists = False
            if file_hash:
                exists_res, exists_err = _safe_call(db.notice_exists_by_hash, file_hash, default=False, label="Duplicate check")
                exists = bool(exists_res) if exists_err is None else False
            if exists:
                skipped += 1
                continue
            to_process.append(parsed)

        progress.write("3) Gemini forensic extraction…")
        extracted_items = []
        for parsed in to_process:
            extraction, err = _safe_call(gemini.extract_notice_details, parsed, default=None, label="Gemini extraction") if gemini else (None, "Gemini service is not configured.")
            if err:
                errors.append(f"{_get(parsed, 'notice_name', 'notice')}: {err}")
                continue
            if extraction is not None:
                extracted_items.append((parsed, extraction))
                _save_extraction_to_cache(extraction)

        progress.write("4) Running conflict radar…")
        all_extractions = _all_extractions()
        if all_extractions:
            pages, _ = _safe_call(db.get_all_pages, default=[], label="Loading pages for conflicts")
            conflicts, conflict_err = _safe_call(
                detect_all_conflicts,
                all_extractions,
                list(pages or []) or None,
                None,
                default=[],
                label="Conflict detection",
            )
            if conflict_err:
                errors.append(conflict_err)
            elif conflicts is not None:
                _safe_call(db.save_conflicts, list(conflicts), default=None, label="Saving conflicts")

        progress.write("5) Matching eligibility & generating checklist…")
        for parsed, extraction in extracted_items:
            notice_id = None
            # Save notice + extraction
            saved_id, save_err = _safe_call(db.save_notice, parsed, extraction, default=None, label="Saving notice")
            if save_err:
                errors.append(save_err)
            else:
                notice_id = saved_id
                if notice_id is not None:
                    try:
                        # attach notice_id to extraction in cache if possible
                        if hasattr(extraction, "notice_id"):
                            extraction.notice_id = notice_id
                    except Exception:
                        pass

            # Eligibility
            if profile is not None and gemini is not None:
                match, match_err = _safe_call(gemini.evaluate_student_eligibility, extraction, profile, default=None, label="Eligibility evaluation")
                if match_err:
                    errors.append(match_err)
                elif match is not None:
                    _save_eligibility_to_cache(match)

            # Checklist
            if gemini is not None:
                items, cl_err = _safe_call(gemini.generate_action_checklist, extraction, profile, default=[], label="Checklist generation")
                if cl_err:
                    errors.append(cl_err)
                elif items and notice_id is not None:
                    # ensure notice_id on items when possible
                    fixed = []
                    for it in list(items):
                        try:
                            if _get(it, "notice_id", None) is None and hasattr(it, "notice_id"):
                                it.notice_id = notice_id
                            if not _get(it, "notice_name", None) and hasattr(it, "notice_name"):
                                it.notice_name = _get(extraction, "notice_name", "")
                        except Exception:
                            pass
                        fixed.append(it)
                    _safe_call(db.save_checklist_items, notice_id, fixed, default=None, label="Saving checklist")
            saved_count += 1

        progress.write("6) Finalizing dashboard state…")
        if saved_count or skipped:
            msg = f"Processed {saved_count} notice(s)"
            if skipped:
                msg += f", skipped {skipped} duplicate(s)"
            if errors:
                progress.update(label=f"{msg} (with warnings)", state="complete")
            else:
                progress.update(label=msg, state="complete")
        else:
            progress.update(label="No new notices saved", state="error")

        if errors:
            with st.expander("Pipeline warnings / errors", expanded=True):
                for err in errors:
                    st.write(f"- {err}")
        st.session_state["last_pipeline_errors"] = errors
        st.rerun()
    except NotImplementedError as e:
        progress.update(label="Backend not wired yet", state="error")
        _friendly_exception_banner(e)
    except Exception as e:
        progress.update(label="Pipeline failed", state="error")
        _friendly_exception_banner(e)
        with st.expander("Technical details", expanded=False):
            st.code(str(e))


def _ingest_sample_notices() -> None:
    sample_dir = Path("sample_notices")
    if not sample_dir.exists() or not sample_dir.is_dir():
        st.warning("`sample_notices/` folder was not found. Add sample PDFs there or upload notices manually.")
        return
    pdfs = sorted(sample_dir.glob("*.pdf"))
    if not pdfs:
        st.warning("No PDF files found in `sample_notices/`.")
        return
    files: list[tuple[str, bytes]] = []
    for p in pdfs:
        try:
            files.append((p.name, p.read_bytes()))
        except Exception as e:
            st.error(f"Could not read {p.name}: {e}")
    if files:
        _run_pipeline(files, use_sample=True)


# -----------------------------
# Sidebar
# -----------------------------

def render_sidebar() -> None:
    db = _get_db()
    settings = get_settings(require_api_key=False)
    _ensure_state_defaults()

    with st.sidebar:
        st.markdown(
            """
<div class="sidebar-brand">
  <div class="sb-title">Arikk<span>AI</span></div>
  <div class="sb-sub">Doomsday-grade notice intelligence console</div>
</div>
            """,
            unsafe_allow_html=True,
        )

        st.markdown('<div class="sidebar-section-label">Model / System</div>', unsafe_allow_html=True)
        model_options = ["gemini-helium", "gemini-3.5-flash-lite", "gemini-4-hydrogen", "gemini-3.8-flash"]
        default_model = settings.gemini_model if settings.gemini_model in model_options else "gemini-helium"
        selected_model = st.selectbox(
            "Gemini model",
            options=model_options,
            index=model_options.index(default_model),
            key="selected_model",
        )
        # Keep gemini in session in sync
        if st.session_state.get("_gemini_model") != selected_model:
            st.session_state["_gemini_model"] = selected_model
            st.session_state["gemini"] = GeminiService(
                api_key=settings.gemini_api_key or None,
                model=selected_model,
                fallback_model=settings.gemini_fallback_model,
            )

        col_a, col_b = st.columns([1, 1])
        with col_a:
            if st.button("Test Connection", use_container_width=True):
                gemini = _get_gemini() or _make_gemini(selected_model)
                result, err = _safe_call(gemini.health_check, default=None, label="Health check")
                if err:
                    _show_error(err)
                elif isinstance(result, dict):
                    ok = str(result.get("status", "")).lower() in {"ok", "healthy", "connected", "success"}
                    msg = result.get("message") or result.get("detail") or str(result)
                    st.session_state["api_health"] = {"ok": ok, "msg": msg, "model": result.get("model", selected_model)}
                    if ok:
                        st.success(msg)
                    else:
                        st.warning(msg)
                else:
                    st.session_state["api_health"] = {"ok": True, "msg": "Health check returned a response.", "model": selected_model}
                    st.success("Gemini health check responded.")
        with col_b:
            if st.button("Refresh State", use_container_width=True):
                st.rerun()

        health = st.session_state.get("api_health")
        if isinstance(health, dict):
            dot = "🟢" if health.get("ok") else "🟠"
            st.caption(f"{dot} {health.get('msg', 'No status')}")

        st.divider()
        st.markdown('<div class="sidebar-section-label">Student Profile</div>', unsafe_allow_html=True)
        profile = _get_profile()
        with st.form("profile_form", clear_on_submit=False):
            name = st.text_input("Name", value=_get(profile, "name", ""))
            department = st.text_input("Department", value=_get(profile, "department", ""))
            year_val = _get(profile, "year_of_study", None)
            year_options = ["Not set", "1", "2", "3", "4"]
            year_index = 0
            if year_val in {1, 2, 3, 4}:
                year_index = int(year_val)
            year_choice = st.selectbox("Year", options=year_options, index=year_index)
            cgpa_val = _get(profile, "cgpa", None)
            cgpa = st.number_input("CGPA (0.0 - 10.0)", min_value=0.0, max_value=10.0, value=float(cgpa_val) if cgpa_val is not None else 0.0, step=0.1)
            residency = st.selectbox(
                "Residency",
                options=["", "Hosteller", "Day Scholar"],
                index=(["", "Hosteller", "Day Scholar"].index(_get(profile, "residency", "")) if _get(profile, "residency", "") in {"", "Hosteller", "Day Scholar"} else 0),
            )
            scholarship = st.checkbox("Scholarship applicant", value=bool(_get(profile, "scholarship_applicant", False)))
            submitted = st.form_submit_button("Save Profile", use_container_width=True)
        if submitted:
            if db is None:
                st.error("Database not available; cannot save profile.")
            else:
                new_profile = StudentProfile(
                    name=name.strip(),
                    department=department.strip(),
                    year_of_study=None if year_choice == "Not set" else int(year_choice),
                    cgpa=float(cgpa) if cgpa > 0 or cgpa_val is not None else None,
                    residency=residency.strip(),
                    scholarship_applicant=bool(scholarship),
                )
                _, err = _safe_call(db.save_student_profile, new_profile, default=None, label="Saving profile")
                if err:
                    _show_error(err)
                else:
                    st.session_state["student_profile"] = new_profile
                    st.session_state["eligibility_cache"] = {}
                    st.success("Profile saved. Eligibility verdicts will refresh.")
                    st.info("Tip: Use 'Regenerate AI Checklist for My Profile' in Smart Checklist to refresh actions.")
                    st.rerun()

        st.divider()
        st.markdown('<div class="sidebar-section-label">Upload & Analyze Center</div>', unsafe_allow_html=True)
        uploads = st.file_uploader(
            "Upload college notice PDFs",
            type=["pdf"],
            accept_multiple_files=True,
            key="notice_uploader",
        )
        analyze = st.button("⚡ Analyze Uploaded PDFs", type="primary", use_container_width=True)
        if analyze:
            if not uploads:
                st.warning("Please upload at least one PDF first.")
            else:
                files = [(f.name, f.getvalue()) for f in uploads]
                _run_pipeline(files)

        if st.button("📂 Load Sample College Notices", use_container_width=True):
            _ingest_sample_notices()

        st.divider()
        st.markdown('<div class="sidebar-section-label">Uploaded Notices</div>', unsafe_allow_html=True)
        notices, notices_err = _load_notices()
        if notices_err and not notices:
            st.caption(notices_err)
        if not notices:
            st.caption("No notices stored yet.")
        else:
            for n in notices[:20]:
                nid = n.get("id")
                label = str(n.get("notice_name", "Unnamed notice"))
                pages = n.get("page_count", 0) or 0
                cols = st.columns([4, 1])
                with cols[0]:
                    st.markdown(
                        f"""<div class="mini-note"><div class="mn-title">{_esc(label)}</div><div class="mn-meta">{_esc(str(pages))} pages • ID: {_esc(str(nid))}</div></div>""",
                        unsafe_allow_html=True,
                    )
                with cols[1]:
                    if st.button("🗑", key=f"del_notice_{nid}_{label}", help=f"Delete {label}"):
                        if db is None:
                            st.error("Database not available.")
                        else:
                            _, err = _safe_call(db.delete_notice, nid, default=False, label="Deleting notice")
                            if err:
                                _show_error(err)
                            else:
                                # best-effort: recompute conflicts after deletion
                                all_extractions = _all_extractions()
                                if all_extractions:
                                    pages_data, _ = _safe_call(db.get_all_pages, default=[], label="Loading pages")
                                    conflicts, _cerr = _safe_call(detect_all_conflicts, all_extractions, list(pages_data or []) or None, None, default=[], label="Conflict rescan")
                                    if _cerr is None and conflicts is not None:
                                        _safe_call(db.save_conflicts, list(conflicts), default=None, label="Saving conflicts")
                                st.rerun()

        st.divider()
        st.markdown('<div class="sidebar-section-label">1-Click Export Dock</div>', unsafe_allow_html=True)
        deadlines, _ = _load_deadlines()
        conflicts, _ = _load_conflicts()
        checklist, _ = _load_checklist()
        extractions = _all_extractions()

        ics_data = ""
        ics_err = None
        if deadlines:
            ics_data, ics_err = _safe_call(export_deadlines_to_ics, deadlines, default="", label="ICS export")
            if ics_err:
                ics_data = ""
        st.download_button(
            "⬇ Export Calendar (.ics)",
            data=ics_data or "BEGIN:VCALENDAR\nVERSION:2.0\nPRODID:-//ArikkAI//EN\nEND:VCALENDAR\n",
            file_name="arikkai_deadlines.ics",
            mime="text/calendar",
            use_container_width=True,
            disabled=not bool(deadlines) or bool(ics_err),
            help=(ics_err or "Export all tracked deadlines to your calendar."),
        )

        md_data = ""
        md_err = None
        if extractions or deadlines or conflicts or checklist:
            md_data, md_err = _safe_call(
                export_brief_markdown,
                extractions,
                conflicts=conflicts,
                checklist=checklist,
                default="",
                label="Markdown export",
            )
            if md_err:
                md_data = ""
        st.download_button(
            "⬇ Export Executive Brief (.md)",
            data=md_data or "# ArikkAI Brief\n\nNo data available yet.\n",
            file_name="arikkai_executive_brief.md",
            mime="text/markdown",
            use_container_width=True,
            disabled=not bool(extractions or checklist or conflicts),
            help=(md_err or "Export a shareable executive action brief."),
        )
        if ics_err:
            st.caption(f"ICS export: {ics_err}")
        if md_err:
            st.caption(f"Brief export: {md_err}")


# -----------------------------
# Tab 1: Command Center
# -----------------------------

def render_command_center() -> None:
    _ensure_state_defaults()
    stats = _load_stats()
    notices, notices_err = _load_notices()
    deadlines, deadlines_err = _load_deadlines()
    conflicts, conflicts_err = _load_conflicts()
    checklist, checklist_err = _load_checklist()
    extractions = _all_extractions()

    # KPI strip
    from src.ui.components import render_kpi_strip
    render_kpi_strip(stats)

    if notices_err:
        _show_error(notices_err, "info")
    if deadlines_err:
        _show_error(deadlines_err, "info")
    if conflicts_err:
        _show_error(conflicts_err, "info")
    if checklist_err:
        _show_error(checklist_err, "info")

    if not notices and not extractions:
        render_empty_onboarding()
        return

    st.markdown('<div class="divider"></div>', unsafe_allow_html=True)
    st.markdown('<div class="section-kicker">Command Center</div>', unsafe_allow_html=True)
    st.markdown('<div class="section-title">Notice Intelligence Board</div>', unsafe_allow_html=True)
    st.markdown('<div class="section-subtitle">Filter, triage, and act on extracted notices with zero noise.</div>', unsafe_allow_html=True)

    # Filters
    f1, f2, f3 = st.columns([2, 2, 2])
    with f1:
        keyword = st.text_input("Keyword search", placeholder="Search title, summary, docs, points...", key="cc_keyword")
    with f2:
        categories = sorted({str(_get(e, "category", "general") or "general").lower() for e in extractions}) or ["exam","scholarship","fee","event","academic","hostel","placement","general"]
        selected_cats = st.multiselect("Category", options=categories, default=[], key="cc_categories")
    with f3:
        elig_filter = st.selectbox("Eligibility filter", options=["All", "Eligible & Partial", "Critical Only"], key="cc_elig_filter")

    def _matches(extraction: Any) -> bool:
        text_blob = " ".join([
            str(_get(extraction, "title", "")),
            str(_get(extraction, "notice_name", "")),
            str(_get(extraction, "executive_summary", "")),
            " ".join(str(x) for x in _as_list(_get(extraction, "key_points", []))),
            " ".join(str(x) for x in _as_list(_get(extraction, "required_documents", []))),
        ]).lower()
        if keyword and keyword.strip().lower() not in text_blob:
            return False
        cat = str(_get(extraction, "category", "general") or "general").lower()
        if selected_cats and cat not in [c.lower() for c in selected_cats]:
            return False
        if elig_filter != "All":
            match = _eligibility_for_notice(str(_get(extraction, "notice_name", "")))
            status = str(_get(match, "status", "unknown") or "unknown").lower() if match else "unknown"
            urgency = str(_get(extraction, "urgency", "medium") or "medium").lower()
            if elig_filter == "Eligible & Partial":
                if status not in {"eligible", "partially_eligible", "partial"}:
                    return False
            if elig_filter == "Critical Only":
                if not (urgency == "critical" or status in {"eligible", "partially_eligible", "partial"}):
                    # show critical urgency or strong personal relevance
                    if urgency != "critical":
                        return False
        return True

    filtered = [e for e in extractions if _matches(e)]

    # Master document packing list
    with st.expander("🎒 Master Document Packing List", expanded=False):
        docs = []
        seen = set()
        source_items = filtered if filtered else extractions
        for e in source_items:
            match = _eligibility_for_notice(str(_get(e, "notice_name", "")))
            status = str(_get(match, "status", "unknown") or "unknown").lower() if match else "unknown"
            # prefer eligible/partial/unknown when filter is not strict; include all for visibility
            for doc in _as_list(_get(e, "required_documents", [])):
                d = str(doc).strip()
                if not d:
                    continue
                key = d.lower()
                if key in seen:
                    continue
                seen.add(key)
                docs.append(d)
        if not docs:
            st.caption("No required documents found across the current notices.")
        else:
            st.markdown("**Unique required documents across notices:**")
            cols = st.columns(2)
            for i, d in enumerate(docs):
                cols[i % 2].markdown(f"- {d}")

    # Notice cards grid
    if not extractions:
        st.info("Notices are stored, but extracted details are not available in this session yet. Re-analyze PDFs to populate rich cards.")
        # show basic stored notices
        for n in notices:
            st.markdown(
                f"""<div class="bento-card"><div class="card-title">{_esc(n.get('notice_name','Unnamed notice'))}</div><div class="card-meta">Stored notice • {_esc(str(n.get('page_count',0)))} pages</div><div class="card-summary">Extraction details will appear here after AI analysis is wired/available.</div></div>""",
                unsafe_allow_html=True,
            )
    elif not filtered:
        st.warning("No notices match the current filters.")
    else:
        cols = st.columns(2)
        for idx, extraction in enumerate(filtered):
            with cols[idx % 2]:
                match = _eligibility_for_notice(str(_get(extraction, "notice_name", "")))
                render_notice_card(extraction, eligibility_match=match)

    st.markdown('<div class="divider"></div>', unsafe_allow_html=True)
    st.markdown("### 📱 WhatsApp Class Group Digest")
    st.caption("Generate a crisp, copy-paste-ready digest for your class group.")
    if st.button("Generate WhatsApp Digest", key="gen_digest_btn"):
        gemini = _get_gemini()
        if gemini is None:
            st.error("Gemini service is not available.")
        elif not extractions:
            st.warning("No extracted notices available to summarize.")
        else:
            digest, err = _safe_call(
                gemini.generate_whatsapp_digest,
                extractions,
                checklist=checklist or None,
                conflicts=conflicts or None,
                default="",
                label="WhatsApp digest generation",
            )
            if err:
                _show_error(err)
            else:
                st.session_state["last_digest"] = str(digest or "")
    if st.session_state.get("last_digest"):
        st.code(st.session_state["last_digest"], language="text")


# -----------------------------
# Tab 2: Deadlines & Conflict Radar
# -----------------------------

def render_deadlines_conflicts() -> None:
    _ensure_state_defaults()
    deadlines, deadlines_err = _load_deadlines()
    conflicts, conflicts_err = _load_conflicts()
    extractions = _all_extractions()
    db = _get_db()

    st.markdown('<div class="section-kicker">Risk & Timing</div>', unsafe_allow_html=True)
    st.markdown('<div class="section-title">Deadlines & Conflict Radar</div>', unsafe_allow_html=True)
    st.markdown('<div class="section-subtitle">Spot crunch days, detect clashes, and compare circulars before they hurt.</div>', unsafe_allow_html=True)

    if deadlines_err:
        _show_error(deadlines_err, "info")
    if conflicts_err:
        _show_error(conflicts_err, "info")

    # Conflict radar controls
    st.markdown("#### 📡 Conflict Radar")
    c1, c2, c3, c4 = st.columns([1, 1, 1, 1.2])
    sev_counts = {"critical": 0, "high": 0, "medium": 0, "low": 0}
    for c in conflicts:
        sev = str(_get(c, "severity", "medium") or "medium").lower()
        if sev in sev_counts:
            sev_counts[sev] += 1
    c1.metric("Critical", sev_counts["critical"])
    c2.metric("High", sev_counts["high"])
    c3.metric("Medium/Low", sev_counts["medium"] + sev_counts["low"])
    with c4:
        _toggle = getattr(st, "toggle", None)
        if _toggle:
            ai_audit = _toggle("AI Semantic Audit", value=False, help="Use Gemini for deeper semantic conflict analysis when available.")
        else:
            ai_audit = st.checkbox("AI Semantic Audit", value=False, help="Use Gemini for deeper semantic conflict analysis when available.")
        if st.button("Re-scan Conflicts", use_container_width=True):
            if not extractions:
                st.warning("No extracted notices available. Analyze notices first.")
            else:
                gemini = _get_gemini() if ai_audit else None
                pages, _ = _safe_call(db.get_all_pages, default=[], label="Loading pages") if db else ([], None)
                new_conflicts, err = _safe_call(
                    detect_all_conflicts,
                    extractions,
                    list(pages or []) or None,
                    gemini,
                    default=[],
                    label="Conflict scan",
                )
                if err:
                    _show_error(err)
                else:
                    if db:
                        _, save_err = _safe_call(db.save_conflicts, list(new_conflicts or []), default=None, label="Saving conflicts")
                        if save_err:
                            _show_error(save_err)
                    st.success(f"Conflict scan complete. {len(new_conflicts or [])} conflict(s) found.")
                    st.rerun()

    if not conflicts:
        st.markdown(
            """<div class="empty-state"><div class="empty-icon">✅</div><div class="empty-title">No conflicts detected</div><div class="empty-copy">Your notices look consistent so far. Run a rescan after adding more PDFs.</div></div>""",
            unsafe_allow_html=True,
        )
    else:
        for conflict in conflicts:
            render_conflict_card(conflict)

    st.markdown('<div class="divider"></div>', unsafe_allow_html=True)
    st.markdown("#### ⏱ Chronological Crunch Timeline")
    render_crunch_timeline(deadlines)

    st.markdown("#### 📋 Deadline Details")
    view = st.radio("View", options=["Cards", "Compact Table"], horizontal=True, key="deadline_view")
    if not deadlines:
        st.caption("No deadlines available yet.")
    else:
        # sort deadlines by date
        def _dkey(d: Any):
            raw = _get(d, "due_date", None)
            parsed = None
            if raw:
                try:
                    from datetime import datetime as _dt
                    parsed = _dt.strptime(str(raw)[:10], "%Y-%m-%d").date()
                except Exception:
                    parsed = None
            return (0, parsed.isoformat()) if parsed else (1, str(raw or ""))

        ordered = sorted(deadlines, key=_dkey)
        if view == "Cards":
            cols = st.columns(2)
            for i, d in enumerate(ordered):
                with cols[i % 2]:
                    render_deadline_card(d)
        else:
            rows = []
            for d in ordered:
                rows.append({
                    "Due Date": str(_get(d, "due_date", "") or ""),
                    "Time": str(_get(d, "due_time", "") or ""),
                    "Title": str(_get(d, "title", "") or ""),
                    "Notice": str(_get(d, "notice_name", "") or ""),
                    "Urgency": str(_get(d, "urgency", "") or ""),
                    "Venue": str(_get(d, "venue", "") or ""),
                    "Page": _get(d, "page_number", ""),
                })
            st.dataframe(rows, use_container_width=True, hide_index=True)

    st.markdown('<div class="divider"></div>', unsafe_allow_html=True)
    st.markdown("#### 🔍 Forensic Notice Diff Comparator")
    if len(extractions) < 2:
        st.info("Upload/analyze at least two notices to compare them.")
    else:
        names = [str(_get(e, "notice_name", f"Notice {i+1}")) for i, e in enumerate(extractions)]
        d1, d2, d3 = st.columns([2, 2, 1])
        with d1:
            a_name = st.selectbox("Notice A", options=names, index=0, key="diff_a")
        with d2:
            b_name = st.selectbox("Notice B", options=names, index=min(1, len(names)-1), key="diff_b")
        with d3:
            st.write("")
            st.write("")
            do_compare = st.button("Compare Circulars", use_container_width=True)
        if do_compare:
            if a_name == b_name:
                st.warning("Pick two different notices to compare.")
            else:
                ex_a = next((e for e in extractions if str(_get(e, "notice_name", "")) == a_name), None)
                ex_b = next((e for e in extractions if str(_get(e, "notice_name", "")) == b_name), None)
                if ex_a is None or ex_b is None:
                    st.error("Could not resolve selected notices.")
                else:
                    gemini = _get_gemini()
                    diff, err = _safe_call(compare_two_notices, ex_a, ex_b, gemini, default=None, label="Notice comparison")
                    if err:
                        _show_error(err)
                        st.session_state["last_diff"] = None
                    else:
                        st.session_state["last_diff"] = diff

        diff = st.session_state.get("last_diff")
        if diff is not None:
            summary = str(_get(diff, "summary", "") or "")
            added = _as_list(_get(diff, "added_or_new", []))
            changed = _as_list(_get(diff, "changed_dates_or_rules", []))
            removed = _as_list(_get(diff, "removed_or_superseded", []))
            st.markdown(
                f"""<div class="bento-card"><div class="card-title">Diff Summary</div><div class="card-summary">{_esc(summary or 'No summary returned.')}</div></div>""",
                unsafe_allow_html=True,
            )
            colA, colB, colC = st.columns(3)
            with colA:
                st.markdown("**Added / New**")
                if added:
                    for it in added:
                        st.markdown(f"- {it}")
                else:
                    st.caption("No additions detected.")
            with colB:
                st.markdown("**Changed Dates & Rules**")
                if changed:
                    for it in changed:
                        st.markdown(f"- {it}")
                else:
                    st.caption("No changes detected.")
            with colC:
                st.markdown("**Removed / Superseded**")
                if removed:
                    for it in removed:
                        st.markdown(f"- {it}")
                else:
                    st.caption("No removals detected.")


# -----------------------------
# Tab 3: Smart Checklist
# -----------------------------

def render_checklist() -> None:
    _ensure_state_defaults()
    db = _get_db()
    checklist, err = _load_checklist()
    extractions = _all_extractions()
    profile = _get_profile()

    st.markdown('<div class="section-kicker">Action Engine</div>', unsafe_allow_html=True)
    st.markdown('<div class="section-title">Smart Checklist</div>', unsafe_allow_html=True)
    st.markdown('<div class="section-subtitle">Turn notice chaos into a clear, prioritized execution plan.</div>', unsafe_allow_html=True)
    if err:
        _show_error(err, "info")

    total = len(checklist)
    done = sum(1 for item in checklist if bool(_get(item, "completed", False)))
    pending = total - done
    pct = int(round((done / total) * 100)) if total else 0
    remaining_minutes = 0
    for item in checklist:
        if not bool(_get(item, "completed", False)):
            try:
                remaining_minutes += int(_get(item, "estimated_minutes", 0) or 0)
            except Exception:
                pass

    m1, m2, m3 = st.columns([2, 1, 1])
    with m1:
        st.progress(pct / 100 if total else 0.0, text=f"Progress: {done}/{total} completed ({pct}%)")
    with m2:
        st.metric("Pending", pending)
    with m3:
        st.metric("Remaining Effort", f"{remaining_minutes} min")

    f1, f2 = st.columns([2, 1])
    with f1:
        filter_opt = st.radio("Filter", options=["All", "Pending", "Completed", "High Priority"], horizontal=True, key="cl_filter")
    with f2:
        st.write("")
        st.write("")
        if st.button("✨ Regenerate AI Checklist for My Profile", use_container_width=True):
            gemini = _get_gemini()
            if gemini is None:
                st.error("Gemini service not available.")
            elif not extractions:
                st.warning("No extracted notices available. Analyze notices first.")
            else:
                created = 0
                errors = []
                for ex in extractions:
                    items, gen_err = _safe_call(gemini.generate_action_checklist, ex, profile, default=[], label="Checklist generation")
                    if gen_err:
                        errors.append(f"{_get(ex,'notice_name','notice')}: {gen_err}")
                        continue
                    notice_id = _get(ex, "notice_id", None)
                    if notice_id is None:
                        # cannot save without notice_id in stub contract; keep in session fallback
                        stash = st.session_state.setdefault("manual_checklist_fallback", [])
                        for it in (items or []):
                            stash.append(it)
                        created += len(items or [])
                        continue
                    fixed = []
                    for it in list(items or []):
                        try:
                            if _get(it, "notice_id", None) is None and hasattr(it, "notice_id"):
                                it.notice_id = notice_id
                            if not _get(it, "notice_name", None) and hasattr(it, "notice_name"):
                                it.notice_name = _get(ex, "notice_name", "")
                        except Exception:
                            pass
                        fixed.append(it)
                    _, save_err = _safe_call(db.save_checklist_items, notice_id, fixed, default=None, label="Saving checklist") if db else (None, "Database not available")
                    if save_err:
                        errors.append(save_err)
                    else:
                        created += len(fixed)
                if errors:
                    with st.expander("Checklist generation warnings", expanded=True):
                        for e in errors:
                            st.write(f"- {e}")
                st.success(f"Checklist regeneration finished. {created} item(s) generated.")
                st.rerun()

    def _visible(item: Any) -> bool:
        completed = bool(_get(item, "completed", False))
        priority = str(_get(item, "priority", "medium") or "medium").lower()
        if filter_opt == "Pending":
            return not completed
        if filter_opt == "Completed":
            return completed
        if filter_opt == "High Priority":
            return priority in {"high", "critical"}
        return True

    visible_items = [it for it in checklist if _visible(it)]
    if not visible_items:
        st.markdown(
            """<div class="empty-state"><div class="empty-icon">🧾</div><div class="empty-title">No checklist items to show</div><div class="empty-copy">Analyze notices or add a manual task to get started.</div></div>""",
            unsafe_allow_html=True,
        )
    else:
        for idx, item in enumerate(visible_items):
            item_id = _get(item, "id", None)
            task = str(_get(item, "task", "Untitled task") or "Untitled task")
            completed = bool(_get(item, "completed", False))
            priority = str(_get(item, "priority", "medium") or "medium").lower()
            due = _get(item, "due_date", None)
            est = _get(item, "estimated_minutes", None)
            docs = _as_list(_get(item, "required_docs", []))
            notice_name = str(_get(item, "notice_name", "") or "")

            cols = st.columns([0.7, 6, 1.6])
            with cols[0]:
                new_val = st.checkbox(" ", value=completed, key=f"cl_done_{item_id}_{idx}", label_visibility="collapsed")
            with cols[1]:
                # Render a compact card
                from src.ui.components import _urgency_pill, _esc as __esc, _render_pill_row as __pill_row
                due_txt = f" • Due: {__esc(str(due))}" if due else ""
                est_txt = f" • ~{__esc(str(est))} min" if est else ""
                notice_txt = f" • {__esc(notice_name)}" if notice_name else ""
                docs_html = __pill_row([str(d) for d in docs if d]) if docs else ""
                st.markdown(
                    f"""<div class="bento-card" style="margin-bottom:0.45rem; padding:0.85rem 1rem;">
  <div style="display:flex; justify-content:space-between; gap:0.6rem; align-items:flex-start; flex-wrap:wrap;">
    <div style="font-weight:700; color:#ECFAF2; line-height:1.45;">{__esc(task)}</div>
    {_urgency_pill(priority)}
  </div>
  <div style="color:#8FA79C; font-size:0.75rem; margin-top:0.3rem;">{notice_txt}{due_txt}{est_txt}</div>
  {f'<div style="margin-top:0.5rem;">{docs_html}</div>' if docs_html else ''}
</div>""",
                    unsafe_allow_html=True,
                )
            with cols[2]:
                st.caption("Completed" if completed else "Pending")

            if new_val != completed and item_id is not None and db is not None:
                _, toggle_err = _safe_call(db.toggle_checklist_item, int(item_id), bool(new_val), default=False, label="Updating checklist item")
                if toggle_err:
                    _show_error(toggle_err)
                else:
                    st.rerun()

    st.markdown('<div class="divider"></div>', unsafe_allow_html=True)
    with st.expander("➕ Add Custom Task", expanded=False):
        with st.form("manual_task_form", clear_on_submit=True):
            task = st.text_input("Task", placeholder="e.g., Collect bonafide certificate from admin office")
            c1, c2, c3 = st.columns(3)
            with c1:
                priority = st.selectbox("Priority", options=["low", "medium", "high", "critical"], index=1)
            with c2:
                due = st.text_input("Due date (YYYY-MM-DD, optional)")
            with c3:
                est = st.number_input("Estimated minutes", min_value=0, max_value=10000, value=15, step=5)
            notice_name = st.text_input("Notice name (optional)")
            docs_raw = st.text_input("Required docs (comma-separated, optional)")
            submitted = st.form_submit_button("Add Task")
        if submitted:
            if not task.strip():
                st.warning("Task description is required.")
            elif db is None:
                st.error("Database not available.")
            else:
                item = ChecklistItem(
                    notice_id=None,
                    notice_name=notice_name.strip(),
                    task=task.strip(),
                    priority=priority,
                    due_date=due.strip() or None,
                    estimated_minutes=int(est) if est else None,
                    required_docs=[d.strip() for d in docs_raw.split(",") if d.strip()],
                    completed=False,
                )
                _, err2 = _safe_call(db.add_manual_checklist_item, item, default=None, label="Adding checklist item")
                if err2:
                    _show_error(err2)
                else:
                    st.success("Custom task added.")
                    st.rerun()


# -----------------------------
# Tab 4: Ask ArikkAI (Chat)
# -----------------------------

def _run_chat_question(question: str) -> None:
    db = _get_db()
    gemini = _get_gemini()
    question = (question or "").strip()
    if not question:
        return

    # Save/show user message
    user_msg = ChatMessage(role="user", content=question, citations=[], confidence=None, follow_up_questions=[])
    if db is not None:
        _safe_call(db.save_chat_message, user_msg, default=None, label="Saving chat message")

    history, _ = _load_chat_history()
    pages, pages_err = _safe_call(db.get_all_pages, default=[], label="Loading notice pages") if db else ([], "Database not available")
    if pages_err:
        # Still try to answer, but warn
        st.warning(pages_err)

    resp, err = _safe_call(
        answer_grounded_question,
        question,
        list(pages or []),
        gemini,
        chat_history=list(history or []),
        top_k=6,
        default=None,
        label="Grounded chat answer",
    )
    if err:
        _show_error(err)
        # Save an assistant error message for continuity
        if db is not None:
            err_msg = ChatMessage(
                role="assistant",
                content=f"I couldn't generate a grounded answer right now. {err}",
                citations=[],
                confidence=0.0,
                follow_up_questions=[],
            )
            _safe_call(db.save_chat_message, err_msg, default=None, label="Saving chat error")
        st.session_state["last_answer_followups"] = []
        return

    if resp is None:
        return

    answer = str(_get(resp, "answer", "") or "")
    citations = _as_list(_get(resp, "citations", []))
    confidence = _get(resp, "confidence", None)
    follow_ups = [str(x) for x in _as_list(_get(resp, "follow_up_questions", [])) if str(x).strip()]
    asst_msg = ChatMessage(
        role="assistant",
        content=answer,
        citations=citations,
        confidence=float(confidence) if confidence is not None else None,
        follow_up_questions=follow_ups,
    )
    if db is not None:
        _safe_call(db.save_chat_message, asst_msg, default=None, label="Saving assistant message")
    st.session_state["last_answer_followups"] = follow_ups


def render_chat() -> None:
    _ensure_state_defaults()
    db = _get_db()

    st.markdown('<div class="section-kicker">Grounded Answers</div>', unsafe_allow_html=True)
    st.markdown('<div class="section-title">Ask ArikkAI</div>', unsafe_allow_html=True)
    st.markdown('<div class="section-subtitle">Ask questions grounded in your uploaded circulars, with page-level citations.</div>', unsafe_allow_html=True)

    starter_prompts = [
        "My attendance is 70%—what's the fine and can Hackathon OD cover my Lab Practical?",
        "Which deadlines clash on the same day?",
        "Which notices am I actually eligible for?",
        "List all late fees and penalties across notices",
    ]
    st.markdown("**Demo starter prompts**")
    cols = st.columns(2)
    for i, prompt in enumerate(starter_prompts):
        with cols[i % 2]:
            if st.button(prompt, key=f"starter_{i}", use_container_width=True):
                st.session_state["pending_chat_prompt"] = prompt
                st.rerun()

    # Consume pending prompt (from follow-up or starter chip)
    pending = st.session_state.pop("pending_chat_prompt", None)
    if pending:
        _run_chat_question(str(pending))
        st.rerun()

    history, err = _load_chat_history()
    if err:
        _show_error(err, "info")

    if not history:
        st.markdown(
            """<div class="empty-state"><div class="empty-icon">💬</div><div class="empty-title">No chat yet</div><div class="empty-copy">Ask a question about your uploaded notices. ArikkAI will answer with citations and source quotes.</div></div>""",
            unsafe_allow_html=True,
        )
    else:
        for msg in history:
            render_chat_message(msg)

    # Follow-up buttons from latest assistant answer
    follow_ups = st.session_state.get("last_answer_followups", []) or []
    if not follow_ups:
        # try derive from last assistant message
        for msg in reversed(history or []):
            role = str(_get(msg, "role", ""))
            if role == "assistant":
                follow_ups = [str(x) for x in _as_list(_get(msg, "follow_up_questions", [])) if str(x).strip()]
                break
    if follow_ups:
        st.markdown("**Suggested follow-ups**")
        fcols = st.columns(min(3, max(1, len(follow_ups))))
        for i, q in enumerate(follow_ups[:3]):
            with fcols[i % len(fcols)]:
                if st.button(q, key=f"followup_{i}", use_container_width=True):
                    st.session_state["pending_chat_prompt"] = q
                    st.rerun()

    prompt = st.chat_input("Ask anything grounded in your uploaded circulars...")
    if prompt:
        _run_chat_question(prompt)
        st.rerun()

    c1, c2 = st.columns([1, 5])
    with c1:
        if st.button("Clear Chat", use_container_width=True):
            if db is None:
                st.error("Database not available.")
            else:
                _, cerr = _safe_call(db.clear_chat_history, default=None, label="Clearing chat history")
                if cerr:
                    _show_error(cerr)
                else:
                    st.session_state["last_answer_followups"] = []
                    st.rerun()
