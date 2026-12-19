"""Reusable, XSS-safe UI components for the ArikkAI dashboard."""

from __future__ import annotations

import html
import re
from collections import defaultdict
from datetime import date, datetime
from typing import Any

import streamlit as st


# -----------------------------
# Safe access / formatting helpers
# -----------------------------

def _esc(value: Any) -> str:
    """HTML-escape any value safely."""
    if value is None:
        return ""
    return html.escape(str(value), quote=True)


def _get(obj: Any, key: str, default: Any = None) -> Any:
    """Read from dicts or objects safely."""
    if obj is None:
        return default
    if isinstance(obj, dict):
        return obj.get(key, default)
    return getattr(obj, key, default)


def _as_list(value: Any) -> list[Any]:
    if value is None:
        return []
    if isinstance(value, list):
        return value
    if isinstance(value, tuple):
        return list(value)
    return [value]


def _fmt_date_label(raw: str | None) -> str:
    d = _parse_date(raw)
    if not d:
        return (raw or "DATE TBD").strip() or "DATE TBD"
    return d.strftime("%d %b %Y")


def _parse_date(raw: str | None) -> date | None:
    if not raw:
        return None
    text = str(raw).strip()
    if not text:
        return None
    # Common ISO / normalized formats
    fmts = [
        "%Y-%m-%d",
        "%Y/%m/%d",
        "%d-%m-%Y",
        "%d/%m/%Y",
        "%d %b %Y",
        "%d %B %Y",
        "%b %d, %Y",
        "%B %d, %Y",
        "%Y-%m-%dT%H:%M:%S",
        "%Y-%m-%d %H:%M:%S",
    ]
    for fmt in fmts:
        try:
            return datetime.strptime(text[: len(text)], fmt).date()
        except Exception:
            continue
    # Try extracting YYYY-MM-DD from longer strings
    m = re.search(r"(\d{4}-\d{2}-\d{2})", text)
    if m:
        try:
            return datetime.strptime(m.group(1), "%Y-%m-%d").date()
        except Exception:
            return None
    return None


def _countdown_label(raw: str | None) -> tuple[str, str]:
    """Return (label, pill_class)."""
    d = _parse_date(raw)
    if not d:
        return ("DATE TBD", "pill-slate")
    today = date.today()
    delta = (d - today).days
    if delta < 0:
        return (f"OVERDUE • {abs(delta)}D", "pill-red")
    if delta == 0:
        return ("TODAY", "pill-red")
    if delta == 1:
        return ("IN 1 DAY", "pill-amber")
    if delta <= 7:
        return (f"IN {delta} DAYS", "pill-amber")
    return (f"IN {delta} DAYS", "pill-green")


def _urgency_pill(urgency: str | None) -> str:
    u = (urgency or "medium").strip().lower()
    mapping = {
        "critical": ("Critical", "pill-critical"),
        "high": ("High", "pill-high"),
        "medium": ("Medium", "pill-medium"),
        "low": ("Low", "pill-low"),
    }
    label, cls = mapping.get(u, (u.title() or "Medium", "pill-medium"))
    return f'<span class="pill {cls}">⚡ {_esc(label)}</span>'


def _category_pill(category: str | None) -> str:
    c = (category or "general").strip().lower()
    labels = {
        "exam": "Exam",
        "scholarship": "Scholarship",
        "fee": "Fee",
        "event": "Event",
        "academic": "Academic",
        "hostel": "Hostel",
        "placement": "Placement",
        "general": "General",
    }
    label = labels.get(c, c.title() or "General")
    cls = f"pill-cat-{c}" if c in labels else "pill-cat-general"
    return f'<span class="pill {cls}">📌 {_esc(label)}</span>'


def _eligibility_pill(status: str | None) -> str:
    s = (status or "unknown").strip().lower()
    mapping = {
        "eligible": ("Eligible", "pill-eligible", "✅"),
        "partially_eligible": ("Partially Eligible", "pill-partial", "🟡"),
        "partial": ("Partially Eligible", "pill-partial", "🟡"),
        "not_eligible": ("Not Eligible", "pill-not-eligible", "⛔"),
        "check_manually": ("Check Manually", "pill-unknown", "🧭"),
        "maybe": ("Check Manually", "pill-unknown", "🧭"),
        "unknown": ("Check Manually", "pill-unknown", "🧭"),
    }
    label, cls, icon = mapping.get(s, ("Check Manually", "pill-unknown", "🧭"))
    return f'<span class="pill {cls}">{icon} {_esc(label)}</span>'


def _confidence_badge(confidence: float | None) -> str:
    try:
        c = float(confidence) if confidence is not None else 0.0
    except Exception:
        c = 0.0
    if c >= 0.75:
        return '<span class="pill pill-green">● High Confidence</span>'
    if c >= 0.4:
        return '<span class="pill pill-amber">● Medium Confidence</span>'
    return '<span class="pill pill-rose">● Not Found / Low Confidence</span>'


def _highlight_citations_html(text: str) -> str:
    """Escape text then highlight [Notice, Page X] style citations as chips."""
    safe = _esc(text)
    pattern = re.compile(r"(\[[^\[\]]*?(?:page|p\.?)\s*\d+[^\[\]]*?\])", re.IGNORECASE)

    def repl(match: re.Match[str]) -> str:
        inner = match.group(1)
        return f'<span class="citation-chip">{inner}</span>'

    return pattern.sub(repl, safe).replace("\n", "<br>")


def _render_pill_row(items: list[str]) -> str:
    pills = []
    for it in items:
        if not it:
            continue
        pills.append(f'<span class="doc-chip">📄 {_esc(it)}</span>')
    return "".join(pills)


def _status_class_for_stress(label: str) -> str:
    k = label.lower()
    if "critical" in k:
        return "critical"
    if "high" in k or "crunch" in k:
        return "high"
    if "moderate" in k:
        return "moderate"
    return "calm"


def _compute_stress(stats: dict[str, Any]) -> tuple[str, str]:
    """Return (stress_label, detail)."""
    conflicts = int(stats.get("active_conflicts", stats.get("conflicts", 0)) or 0)
    deadlines_48h = int(stats.get("deadlines_next_48h", stats.get("due_48h", 0)) or 0)
    deadlines_7d = int(stats.get("deadlines_next_7d", stats.get("due_7d", 0)) or 0)
    pending = int(stats.get("pending_checklist_items", stats.get("pending_tasks", 0)) or 0)

    score = conflicts * 3 + deadlines_48h * 2 + deadlines_7d + max(0, pending // 3)
    if score >= 12 or conflicts >= 3:
        return ("Critical Overload", f"{conflicts} conflicts • {deadlines_48h} due in 48h")
    if score >= 7 or deadlines_48h >= 2:
        return ("High Crunch", f"{deadlines_7d} due in 7d • {pending} tasks pending")
    if score >= 3:
        return ("Moderate", f"{deadlines_7d} due in 7d • steady load")
    return ("Calm", "No immediate pressure detected")


def _normalize_notice_dict(notice: dict[str, Any]) -> dict[str, Any]:
    """Normalize notice dict keys from possible DB shapes."""
    return {
        "id": notice.get("id", notice.get("notice_id")),
        "name": notice.get("notice_name", notice.get("name", notice.get("filename", "Unnamed notice"))),
        "page_count": notice.get("page_count", notice.get("pages", 0)) or 0,
        "category": notice.get("category", "general"),
        "urgency": notice.get("urgency", "medium"),
    }


# -----------------------------
# Public components
# -----------------------------

def render_hero_header(stats: dict[str, Any] | None, api_ok: bool, api_msg: str, active_model: str) -> None:
    """Render the ArikkAI hero header."""
    stats = stats or {}
    stress_label, stress_detail = _compute_stress(stats)
    stress_cls = _status_class_for_stress(stress_label)
    status_cls = "" if api_ok else "amber"
    status_text = "Gemini Connected" if api_ok else "API Key Needed"
    status_detail = _esc(api_msg or ("Live extraction ready" if api_ok else "Set GEMINI_API_KEY in .env"))
    model = _esc(active_model or "gemini-helium")
    notices = int(stats.get("total_notices", stats.get("notices_analyzed", 0)) or 0)
    conflicts = int(stats.get("active_conflicts", stats.get("conflicts", 0)) or 0)

    st.markdown(
        f"""
<div class="hero-shell">
  <div class="hero-topline">
    <div>
      <div class="section-kicker">Doomsday Command Interface</div>
      <div class="hero-wordmark">ArikkAI</div>
      <div class="hero-subtitle">AI College Notice Intelligence &amp; Conflict Radar</div>
      <div style="margin-top:0.7rem; display:flex; gap:0.5rem; flex-wrap:wrap;">
        <span class="pill pill-green">☢ {_esc(str(notices))} notices in system</span>
        <span class="pill {'pill-red' if conflicts > 0 else 'pill-slate'}">◉ {_esc(str(conflicts))} active conflicts</span>
        <span class="pill pill-slate">⚙ {_esc(stress_detail)}</span>
      </div>
    </div>
    <div class="hero-meta">
      <span class="status-pill"><span class="status-dot {status_cls}"></span>{_esc(status_text)}</span>
      <span class="model-chip">⚡ MODEL: {model}</span>
      <span class="stress-pill {stress_cls}">☣ WORKLOAD: {_esc(stress_label.upper())}</span>
    </div>
  </div>
  <div style="margin-top:0.75rem; color:#89A79A; font-size:0.76rem;">
    <span class="mono">STATUS://</span> {status_detail}
  </div>
</div>
        """,
        unsafe_allow_html=True,
    )


def render_kpi_strip(stats: dict[str, Any] | None) -> None:
    """Render the 4-card KPI strip."""
    stats = stats or {}
    notices = int(stats.get("total_notices", stats.get("notices_analyzed", 0)) or 0)
    pages = int(stats.get("total_pages", stats.get("pages_scanned", 0)) or 0)
    deadlines = int(stats.get("total_deadlines", stats.get("deadlines_tracked", 0)) or 0)
    due_48h = int(stats.get("deadlines_next_48h", stats.get("due_48h", 0)) or 0)
    due_7d = int(stats.get("deadlines_next_7d", stats.get("due_7d", 0)) or 0)
    conflicts = int(stats.get("active_conflicts", stats.get("conflicts", 0)) or 0)
    checklist_done = int(stats.get("checklist_completed", stats.get("completed_tasks", 0)) or 0)
    checklist_total = int(stats.get("checklist_total", stats.get("total_tasks", 0)) or 0)
    remaining_minutes = int(stats.get("remaining_effort_minutes", stats.get("remaining_minutes", 0)) or 0)

    progress = 0
    if checklist_total > 0:
        progress = int(round((checklist_done / checklist_total) * 100))
        progress = max(0, min(100, progress))

    conflict_accent = "crimson" if conflicts > 0 else "cyan"
    conflict_class = "kpi-card danger" if conflicts > 0 else "kpi-card"
    conflict_sub = "Immediate review required" if conflicts > 0 else "No conflicting dates detected"
    due_sub = f"{due_48h} due in 48h • {due_7d} due in 7d" if (due_48h or due_7d) else "No imminent deadlines"

    cards = [
        {
            "label": "Notices Analyzed",
            "value": str(notices),
            "sub": f"{pages} pages scanned across uploads",
            "accent": "cyan",
            "cls": "kpi-card",
        },
        {
            "label": "Deadlines Tracked",
            "value": str(deadlines),
            "sub": due_sub,
            "accent": "amber",
            "cls": "kpi-card",
        },
        {
            "label": "Active Conflicts",
            "value": str(conflicts),
            "sub": conflict_sub,
            "accent": conflict_accent,
            "cls": conflict_class,
        },
        {
            "label": "Checklist Progress",
            "value": f"{progress}%",
            "sub": f"{checklist_done}/{checklist_total} done • {remaining_minutes} min remaining",
            "accent": "cyan",
            "cls": "kpi-card",
        },
    ]

    cols = st.columns(4)
    for col, card in zip(cols, cards):
        with col:
            st.markdown(
                f"""
<div class="{card['cls']}">
  <div class="kpi-accent {card['accent']}"></div>
  <div class="kpi-label">{_esc(card['label'])}</div>
  <div class="kpi-value">{_esc(card['value'])}</div>
  <div class="kpi-sub">{_esc(card['sub'])}</div>
</div>
                """,
                unsafe_allow_html=True,
            )


def render_empty_onboarding() -> None:
    """Render a first-run onboarding state."""
    st.markdown(
        """
<div class="bento-card" style="padding:1.6rem 1.4rem; text-align:center; margin-top:0.2rem;">
  <div class="section-kicker">Welcome to the bunker</div>
  <div style="font-family:'Plus Jakarta Sans',sans-serif; font-size:1.7rem; font-weight:800; color:#F1FFF7; margin:0.2rem 0 0.4rem 0;">
    Boot the <span style="color:#39FF88;">ArikkAI</span> Notice Intelligence Engine
  </div>
  <div style="max-width:760px; margin:0 auto 1.1rem auto; color:#9AB8A9; line-height:1.7;">
    Drop your college circular PDFs and ArikkAI will extract what matters, flag risky conflicts,
    personalize actions for your profile, and answer questions with page-level proof.
  </div>
  <div style="display:grid; grid-template-columns:repeat(4, minmax(0,1fr)); gap:0.8rem; text-align:left; margin-top:1rem;">
    <div class="bento-card" style="margin:0; padding:1rem;">
      <div style="font-size:1.2rem; margin-bottom:0.35rem;">🧬</div>
      <div style="font-weight:800; color:#ECFFF5; margin-bottom:0.25rem;">Forensic Extraction</div>
      <div style="font-size:0.8rem; color:#95AEA1; line-height:1.55;">Pulls deadlines, eligibility rules, required docs, and penalties from messy PDFs.</div>
    </div>
    <div class="bento-card" style="margin:0; padding:1rem;">
      <div style="font-size:1.2rem; margin-bottom:0.35rem;">🎯</div>
      <div style="font-weight:800; color:#ECFFF5; margin-bottom:0.25rem;">Eligibility Match</div>
      <div style="font-size:0.8rem; color:#95AEA1; line-height:1.55;">Instantly shows whether <em>you</em> qualify based on your student profile.</div>
    </div>
    <div class="bento-card" style="margin:0; padding:1rem;">
      <div style="font-size:1.2rem; margin-bottom:0.35rem;">📡</div>
      <div style="font-weight:800; color:#ECFFF5; margin-bottom:0.25rem;">3-Layer Conflict Radar</div>
      <div style="font-size:0.8rem; color:#95AEA1; line-height:1.55;">Catches clashing dates, venues, and rules across multiple circulars.</div>
    </div>
    <div class="bento-card" style="margin:0; padding:1rem;">
      <div style="font-size:1.2rem; margin-bottom:0.35rem;">💬</div>
      <div style="font-weight:800; color:#ECFFF5; margin-bottom:0.25rem;">Verified-Citation Chat</div>
      <div style="font-size:0.8rem; color:#95AEA1; line-height:1.55;">Ask anything and get grounded answers with exact page-number evidence.</div>
    </div>
  </div>
  <div style="margin-top:1rem; color:#7DFFB0; font-size:0.82rem; font-weight:700;">
    ⬅ Use the Control Dock to upload PDFs or load sample notices.
  </div>
</div>
        """,
        unsafe_allow_html=True,
    )

def render_notice_card(extraction: Any, eligibility_match: Any = None) -> None:
    """Render a notice extraction card."""
    title = _get(extraction, "title", "") or _get(extraction, "notice_name", "Untitled Notice")
    notice_name = _get(extraction, "notice_name", "Unknown notice")
    category = _get(extraction, "category", "general")
    urgency = _get(extraction, "urgency", "medium")
    summary = _get(extraction, "executive_summary", "") or "No summary available."
    key_points = _as_list(_get(extraction, "key_points", []))
    required_docs = _as_list(_get(extraction, "required_documents", []))
    penalties = _as_list(_get(extraction, "penalties_and_warnings", []))
    contact_info = _as_list(_get(extraction, "contact_info", []))
    eligibility = _get(extraction, "eligibility", None)

    elig_status = _get(eligibility_match, "status", None) if eligibility_match is not None else None
    elig_reason = _get(eligibility_match, "reason", "") if eligibility_match is not None else ""
    matched_criteria = _as_list(_get(eligibility_match, "matched_criteria", [])) if eligibility_match is not None else []
    missing_criteria = _as_list(_get(eligibility_match, "missing_or_warning_criteria", [])) if eligibility_match is not None else []

    pills = [_category_pill(category), _urgency_pill(urgency)]
    if eligibility_match is not None:
        pills.append(_eligibility_pill(elig_status))

    docs_html = _render_pill_row([str(d) for d in required_docs if d])
    if not docs_html:
        docs_html = '<span class="small-muted">No required documents listed.</span>'

    penalty_html = ""
    if penalties:
        penalty_items = "".join(f"<li>{_esc(str(p))}</li>" for p in penalties if p)
        penalty_html = f"""
<div class="warn-strip danger">
  <strong>⚠ Fine Print &amp; Penalty Warning</strong>
  <ul style="margin:0.4rem 0 0 1rem; padding:0;">{penalty_items}</ul>
</div>
"""

    st.markdown(
        f"""
<div class="bento-card">
  <div class="card-title">{_esc(title)}</div>
  <div class="card-meta">SOURCE: <span class="mono">{_esc(notice_name)}</span></div>
  <div class="badge-row">{''.join(pills)}</div>
  <div class="card-summary">{_esc(summary)}</div>
  {penalty_html}
  <div class="kv-label">Required documents</div>
  <div style="margin-bottom:0.25rem;">{docs_html}</div>
</div>
        """,
        unsafe_allow_html=True,
    )

    with st.expander("Deep dive: key points, eligibility & contact", expanded=False):
        if key_points:
            st.markdown("**Key points**")
            for kp in key_points:
                if kp:
                    st.markdown(f"- {str(kp)}")
        else:
            st.caption("No key points extracted.")

        st.markdown("**Eligibility (extracted)**")
        if eligibility is None:
            st.caption("No eligibility rules extracted.")
        else:
            summary_text = _get(eligibility, "summary", "")
            depts = _as_list(_get(eligibility, "departments", []))
            years = _as_list(_get(eligibility, "years", []))
            min_cgpa = _get(eligibility, "min_cgpa", None)
            residency = _get(eligibility, "residency_filter", None)
            extra = _as_list(_get(eligibility, "extra_conditions", []))
            if summary_text:
                st.write(str(summary_text))
            meta_bits = []
            if depts:
                meta_bits.append("Departments: " + ", ".join(str(x) for x in depts))
            if years:
                meta_bits.append("Years: " + ", ".join(str(x) for x in years))
            if min_cgpa is not None:
                meta_bits.append(f"Min CGPA: {min_cgpa}")
            if residency:
                meta_bits.append(f"Residency: {residency}")
            for bit in meta_bits:
                st.caption(bit)
            for cond in extra:
                if cond:
                    st.markdown(f"- {str(cond)}")
            if not (summary_text or meta_bits or extra):
                st.caption("No structured eligibility constraints found.")

        if eligibility_match is not None:
            st.markdown("**Student eligibility match**")
            if elig_reason:
                st.write(str(elig_reason))
            if matched_criteria:
                st.markdown("Matched criteria:")
                for item in matched_criteria:
                    if item:
                        st.markdown(f"- ✅ {str(item)}")
            if missing_criteria:
                st.markdown("Missing / warning criteria:")
                for item in missing_criteria:
                    if item:
                        st.markdown(f"- ⚠️ {str(item)}")
            if not (elig_reason or matched_criteria or missing_criteria):
                st.caption("No match details available.")

        st.markdown("**Contact info**")
        if contact_info:
            for c in contact_info:
                if c:
                    st.markdown(f"- {str(c)}")
        else:
            st.caption("No contact info extracted.")


def render_conflict_card(conflict: Any) -> None:
    """Render a conflict radar card."""
    severity = str(_get(conflict, "severity", "medium") or "medium").lower()
    conflict_type = str(_get(conflict, "conflict_type", "conflict") or "conflict")
    title = str(_get(conflict, "title", "Conflict detected") or "Conflict detected")
    description = str(_get(conflict, "description", "") or "No description provided.")
    notice_a = str(_get(conflict, "notice_a", "Notice A") or "Notice A")
    notice_b = str(_get(conflict, "notice_b", "Notice B") or "Notice B")
    page_a = _get(conflict, "page_a", None)
    page_b = _get(conflict, "page_b", None)
    conflicting_date = _get(conflict, "conflicting_date", None)
    recommended = str(_get(conflict, "recommended_action", "") or "")

    sev_map = {
        "critical": ("Critical", "pill-critical"),
        "high": ("High", "pill-high"),
        "medium": ("Medium", "pill-medium"),
        "low": ("Low", "pill-low"),
    }
    sev_label, sev_cls = sev_map.get(severity, (severity.title(), "pill-medium"))
    type_label = conflict_type.replace("_", " ").title()

    page_a_txt = f" • p.{page_a}" if page_a is not None else ""
    page_b_txt = f" • p.{page_b}" if page_b is not None else ""
    date_html = (
        f'<span class="date-pill">📅 { _esc(str(conflicting_date)) }</span>'
        if conflicting_date else ""
    )
    rec_html = (
        f'<div class="resolution-box"><strong>Recommended Resolution:</strong> {_esc(recommended)}</div>'
        if recommended else ""
    )

    st.markdown(
        f"""
<div class="conflict-card severity-{_esc(severity)}">
  <div class="badge-row" style="margin-top:0;">
    <span class="pill {sev_cls}">◉ { _esc(sev_label) }</span>
    <span class="pill pill-slate">⌁ {_esc(type_label)}</span>
    <span class="pill pill-red">CONFLICT RADAR</span>
  </div>
  <div class="conflict-title">{_esc(title)}</div>
  <div class="conflict-compare">
    <span class="source-pill">📄 {_esc(notice_a)}{_esc(page_a_txt)}</span>
    <span class="source-pill vs">VS</span>
    <span class="source-pill">📄 {_esc(notice_b)}{_esc(page_b_txt)}</span>
    {date_html}
  </div>
  <div style="color:#E7D7DB; font-size:0.86rem; line-height:1.65;">{_esc(description)}</div>
  {rec_html}
</div>
        """,
        unsafe_allow_html=True,
    )


def render_crunch_timeline(deadlines: list[Any] | None) -> None:
    """Render a chronological crunch timeline grouped by due date."""
    deadlines = deadlines or []
    if not deadlines:
        st.markdown(
            """
<div class="empty-state">
  <div class="empty-icon">🗓️</div>
  <div class="empty-title">No deadlines on radar</div>
  <div class="empty-copy">When notices contain dates, they’ll appear here as a chronological crunch timeline.</div>
</div>
            """,
            unsafe_allow_html=True,
        )
        return

    grouped: dict[str, list[Any]] = defaultdict(list)
    for d in deadlines:
        raw = _get(d, "due_date", None)
        parsed = _parse_date(str(raw) if raw is not None else None)
        key = parsed.isoformat() if parsed else str(raw or "DATE TBD")


def render_notice_card(extraction: Any, eligibility_match: Any = None) -> None:
    """Render a notice extraction card."""
    title = _get(extraction, "title", "") or _get(extraction, "notice_name", "Untitled Notice")
    notice_name = _get(extraction, "notice_name", "Unknown notice")
    category = _get(extraction, "category", "general")
    urgency = _get(extraction, "urgency", "medium")
    summary = _get(extraction, "executive_summary", "") or "No summary available."
    key_points = _as_list(_get(extraction, "key_points", []))
    required_docs = _as_list(_get(extraction, "required_documents", []))
    penalties = _as_list(_get(extraction, "penalties_and_warnings", []))
    contact_info = _as_list(_get(extraction, "contact_info", []))
    eligibility = _get(extraction, "eligibility", None)

    elig_status = _get(eligibility_match, "status", None) if eligibility_match is not None else None
    elig_reason = _get(eligibility_match, "reason", "") if eligibility_match is not None else ""
    matched_criteria = _as_list(_get(eligibility_match, "matched_criteria", [])) if eligibility_match is not None else []
    missing_criteria = _as_list(_get(eligibility_match, "missing_or_warning_criteria", [])) if eligibility_match is not None else []

    pills = [_category_pill(category), _urgency_pill(urgency)]
    if eligibility_match is not None:
        pills.append(_eligibility_pill(elig_status))

    docs_html = _render_pill_row([str(d) for d in required_docs if d])
    if not docs_html:
        docs_html = '<span class="small-muted">No required documents listed.</span>'

    penalty_html = ""
    if penalties:
        penalty_items = "".join(f"<li>{_esc(str(p))}</li>" for p in penalties if p)
        penalty_html = f"""
<div class="warn-strip danger">
  <strong>⚠ Fine Print &amp; Penalty Warning</strong>
  <ul style="margin:0.4rem 0 0 1rem; padding:0;">{penalty_items}</ul>
</div>
"""

    st.markdown(
        f"""
<div class="bento-card">
  <div class="card-title">{_esc(title)}</div>
  <div class="card-meta">SOURCE: <span class="mono">{_esc(notice_name)}</span></div>
  <div class="badge-row">{''.join(pills)}</div>
  <div class="card-summary">{_esc(summary)}</div>
  {penalty_html}
  <div class="kv-label">Required documents</div>
  <div style="margin-bottom:0.25rem;">{docs_html}</div>
</div>
        """,
        unsafe_allow_html=True,
    )

    with st.expander("Deep dive: key points, eligibility & contact", expanded=False):
        if key_points:
            st.markdown("**Key points**")
            for kp in key_points:
                if kp:
                    st.markdown(f"- {str(kp)}")
        else:
            st.caption("No key points extracted.")

        st.markdown("**Eligibility (extracted)**")
        if eligibility is None:
            st.caption("No eligibility rules extracted.")
        else:
            summary_text = _get(eligibility, "summary", "")
            depts = _as_list(_get(eligibility, "departments", []))
            years = _as_list(_get(eligibility, "years", []))
            min_cgpa = _get(eligibility, "min_cgpa", None)
            residency = _get(eligibility, "residency_filter", None)
            extra = _as_list(_get(eligibility, "extra_conditions", []))
            if summary_text:
                st.write(str(summary_text))
            meta_bits = []
            if depts:
                meta_bits.append("Departments: " + ", ".join(str(x) for x in depts))
            if years:
                meta_bits.append("Years: " + ", ".join(str(x) for x in years))
            if min_cgpa is not None:
                meta_bits.append(f"Min CGPA: {min_cgpa}")
            if residency:
                meta_bits.append(f"Residency: {residency}")
            for bit in meta_bits:
                st.caption(bit)
            for cond in extra:
                if cond:
                    st.markdown(f"- {str(cond)}")
            if not (summary_text or meta_bits or extra):
                st.caption("No structured eligibility constraints found.")

        if eligibility_match is not None:
            st.markdown("**Student eligibility match**")
            if elig_reason:
                st.write(str(elig_reason))
            if matched_criteria:
                st.markdown("Matched criteria:")
                for item in matched_criteria:
                    if item:
                        st.markdown(f"- ✅ {str(item)}")
            if missing_criteria:
                st.markdown("Missing / warning criteria:")
                for item in missing_criteria:
                    if item:
                        st.markdown(f"- ⚠️ {str(item)}")
            if not (elig_reason or matched_criteria or missing_criteria):
                st.caption("No match details available.")

        st.markdown("**Contact info**")
        if contact_info:
            for c in contact_info:
                if c:
                    st.markdown(f"- {str(c)}")
        else:
            st.caption("No contact info extracted.")


def render_conflict_card(conflict: Any) -> None:
    """Render a conflict radar card."""
    severity = str(_get(conflict, "severity", "medium") or "medium").lower()
    conflict_type = str(_get(conflict, "conflict_type", "conflict") or "conflict")
    title = str(_get(conflict, "title", "Conflict detected") or "Conflict detected")
    description = str(_get(conflict, "description", "") or "No description provided.")
    notice_a = str(_get(conflict, "notice_a", "Notice A") or "Notice A")
    notice_b = str(_get(conflict, "notice_b", "Notice B") or "Notice B")
    page_a = _get(conflict, "page_a", None)
    page_b = _get(conflict, "page_b", None)
    conflicting_date = _get(conflict, "conflicting_date", None)
    recommended = str(_get(conflict, "recommended_action", "") or "")

    sev_map = {
        "critical": ("Critical", "pill-critical"),
        "high": ("High", "pill-high"),
        "medium": ("Medium", "pill-medium"),
        "low": ("Low", "pill-low"),
    }
    sev_label, sev_cls = sev_map.get(severity, (severity.title(), "pill-medium"))
    type_label = conflict_type.replace("_", " ").title()
    page_a_txt = f" • p.{page_a}" if page_a is not None else ""
    page_b_txt = f" • p.{page_b}" if page_b is not None else ""
    date_html = f'<span class="date-pill">📅 {_esc(str(conflicting_date))}</span>' if conflicting_date else ""
    rec_html = f'<div class="resolution-box"><strong>Recommended Resolution:</strong> {_esc(recommended)}</div>' if recommended else ""

    st.markdown(
        f"""
<div class="conflict-card severity-{_esc(severity)}">
  <div class="badge-row" style="margin-top:0;">
    <span class="pill {sev_cls}">◉ {_esc(sev_label)}</span>
    <span class="pill pill-slate">⌁ {_esc(type_label)}</span>
    <span class="pill pill-red">CONFLICT RADAR</span>
  </div>
  <div class="conflict-title">{_esc(title)}</div>
  <div class="conflict-compare">
    <span class="source-pill">📄 {_esc(notice_a)}{_esc(page_a_txt)}</span>
    <span class="source-pill vs">VS</span>
    <span class="source-pill">📄 {_esc(notice_b)}{_esc(page_b_txt)}</span>
    {date_html}
  </div>
  <div style="color:#E7D7DB; font-size:0.86rem; line-height:1.65;">{_esc(description)}</div>
  {rec_html}
</div>
        """,
        unsafe_allow_html=True,
    )


def render_crunch_timeline(deadlines: list[Any] | None) -> None:
    """Render a chronological crunch timeline grouped by due date."""
    deadlines = deadlines or []
    if not deadlines:
        st.markdown(
            """
<div class="empty-state">
  <div class="empty-icon">🗓️</div>
  <div class="empty-title">No deadlines on radar</div>
  <div class="empty-copy">When notices contain dates, they’ll appear here as a chronological crunch timeline.</div>
</div>
            """,
            unsafe_allow_html=True,
        )
        return

    grouped: dict[str, list[Any]] = defaultdict(list)
    for d in deadlines:
        raw = _get(d, "due_date", None)
        parsed = _parse_date(str(raw) if raw is not None else None)
        key = parsed.isoformat() if parsed else str(raw or "DATE TBD")
        grouped[key].append(d)

    def sort_key(k: str) -> tuple[int, str]:
        p = _parse_date(k)
        if p:
            return (0, p.isoformat())
        return (1, k)

    ordered_keys = sorted(grouped.keys(), key=sort_key)
    st.markdown('<div class="timeline-wrap">', unsafe_allow_html=True)
    for key in ordered_keys:
        items = grouped[key]
        parsed = _parse_date(key)
        day_label = parsed.strftime("%A") if parsed else "UNSCHEDULED"
        date_label = parsed.strftime("%d %b %Y") if parsed else key
        count = len(items)
        crunch = count >= 2
        crunch_cls = "crunch" if crunch else ""
        has_critical = any(str(_get(it, "urgency", "")).lower() == "critical" for it in items)
        badge_cls = "critical" if (has_critical or count >= 3) else ""
        badge_html = (
            f'<div class="crunch-badge {badge_cls}">⚠ CRUNCH DAY • {count} DEADLINES</div>'
            if crunch else f'<div class="tcount">{count} item{"s" if count != 1 else ""}</div>'
        )
        item_rows = []
        for it in items:
            title = str(_get(it, "title", "Untitled deadline") or "Untitled deadline")
            notice = str(_get(it, "notice_name", "Unknown notice") or "Unknown notice")
            due_time = _get(it, "due_time", None)
            venue = _get(it, "venue", None)
            urgency = str(_get(it, "urgency", "medium") or "medium")
            meta_parts = [notice]
            if due_time:
                meta_parts.append(f"⏰ {due_time}")
            if venue:
                meta_parts.append(f"📍 {venue}")
            meta = " • ".join(str(p) for p in meta_parts if p)
            item_rows.append(
                f"""<div class="timeline-item">
  <div class="timeline-item-title">{_esc(title)} {_urgency_pill(urgency)}</div>
  <div class="timeline-item-meta">{_esc(meta)}</div>
</div>"""
            )
        st.markdown(
            f"""
<div class="timeline-group">
  <div class="timeline-date {crunch_cls}">
    <div class="tday">{_esc(day_label)}</div>
    <div class="tdate">{_esc(date_label)}</div>
    {badge_html}
  </div>
  <div class="timeline-items">
    {''.join(item_rows)}
  </div>
</div>
            """,
            unsafe_allow_html=True,
        )
    st.markdown("</div>", unsafe_allow_html=True)


def render_deadline_card(deadline: Any) -> None:
    """Render a single deadline card."""
    title = str(_get(deadline, "title", "Untitled deadline") or "Untitled deadline")
    notice_name = str(_get(deadline, "notice_name", "Unknown notice") or "Unknown notice")
    due_date = _get(deadline, "due_date", None)
    due_time = _get(deadline, "due_time", None)
    venue = _get(deadline, "venue", None)
    urgency = str(_get(deadline, "urgency", "medium") or "medium")
    penalty = _get(deadline, "penalty_or_note", None)
    page = _get(deadline, "page_number", None)
    countdown, countdown_cls = _countdown_label(str(due_date) if due_date is not None else None)
    date_label = _fmt_date_label(str(due_date) if due_date is not None else None)
    time_html = f'<span class="pill pill-slate">⏰ {_esc(str(due_time))}</span>' if due_time else ""
    venue_html = f'<span class="pill pill-slate">📍 {_esc(str(venue))}</span>' if venue else ""
    page_html = (
        f'<span class="citation-chip">[{_esc(notice_name)}, Page {_esc(str(page))}]</span>'
        if page is not None else f'<span class="citation-chip">[{_esc(notice_name)}]</span>'
    )
    penalty_html = (
        f'<div class="warn-strip" style="margin-top:0.7rem;"><strong>Penalty / Note:</strong> {_esc(str(penalty))}</div>'
        if penalty else ""
    )
    st.markdown(
        f"""
<div class="bento-card">
  <div style="display:flex; justify-content:space-between; gap:0.8rem; align-items:flex-start; flex-wrap:wrap;">
    <div>
      <div class="card-title" style="margin-bottom:0.25rem;">{_esc(title)}</div>
      <div class="card-meta">SOURCE: <span class="mono">{_esc(notice_name)}</span></div>
    </div>
    <span class="pill {countdown_cls}">⏳ {_esc(countdown)}</span>
  </div>
  <div class="badge-row">
    {_urgency_pill(urgency)}
    <span class="pill pill-slate">📅 {_esc(date_label)}</span>
    {time_html}
    {venue_html}
  </div>
  <div style="margin-top:0.25rem;">{page_html}</div>
  {penalty_html}
</div>
        """,
        unsafe_allow_html=True,
    )


def render_chat_message(msg: Any) -> None:
    """Render a chat message bubble."""
    role = str(_get(msg, "role", "assistant") or "assistant").lower()
    content = str(_get(msg, "content", "") or "")
    citations = _as_list(_get(msg, "citations", []))
    confidence = _get(msg, "confidence", None)
    role_label = "YOU" if role == "user" else "ARIKKAI"
    bubble_cls = "user" if role == "user" else "assistant"
    content_html = _highlight_citations_html(content)
    conf_html = ""
    if role != "user":
        conf_html = f'<div class="confidence-row">{_confidence_badge(confidence)}<span class="pill pill-slate">Sources: {_esc(str(len(citations)))}</span></div>'
    st.markdown(
        f"""
<div class="chat-bubble {bubble_cls}">
  <div class="chat-role">{_esc(role_label)}</div>
  <div class="chat-content">{content_html}</div>
  {conf_html}
</div>
        """,
        unsafe_allow_html=True,
    )
    if role != "user" and citations:
        with st.expander(f"Verified Source Quotes ({len(citations)})", expanded=False):
            for c in citations:
                nname = _get(c, "notice_name", "Unknown notice")
                page = _get(c, "page_number", "?")
                quote = _get(c, "quote", "")
                st.markdown(
                    f"""
<div class="verbatim-quote">
  <div class="verbatim-src">[{_esc(str(nname))}, Page {_esc(str(page))}]</div>
  <div>{_esc(str(quote) if quote else "No verbatim quote provided.")}</div>
</div>
                    """,
                    unsafe_allow_html=True,
                )
