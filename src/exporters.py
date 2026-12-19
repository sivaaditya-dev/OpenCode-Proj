"""Export helpers for deadlines and notice briefs."""

from __future__ import annotations

import csv
import hashlib
import io
import re
from datetime import datetime, timedelta, timezone
from typing import Iterable

from src.models import ChecklistItem, ConflictAlert, DeadlineItem, NoticeExtraction

_PRIORITY_MAP = {"critical": 1, "high": 3, "medium": 5, "low": 9}


def _escape_ics_text(value: str) -> str:
    return (
        (value or "")
        .replace("\\", "\\\\")
        .replace(";", "\\;")
        .replace(",", "\\,")
        .replace("\r\n", "\n")
        .replace("\n", "\\n")
    )


def _fold_ics_line(line: str, limit: int = 75) -> str:
    """Fold long ICS lines per RFC 5545 (octet-ish simple folding)."""
    if len(line) <= limit:
        return line
    parts: list[str] = []
    remaining = line
    while len(remaining) > limit:
        parts.append(remaining[:limit])
        remaining = " " + remaining[limit:]
        limit = 74  # continuation lines include leading space
    parts.append(remaining)
    return "\r\n".join(parts)


def _parse_due_datetime(due_date: str, due_time: str | None) -> tuple[datetime | None, bool]:
    """Return (datetime, is_all_day)."""
    date_str = (due_date or "").strip()
    time_str = (due_time or "").strip()
    if not date_str:
        return None, False
    date_formats = ["%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y", "%Y/%m/%d", "%d %b %Y", "%d %B %Y"]
    dt_date = None
    for fmt in date_formats:
        try:
            dt_date = datetime.strptime(date_str, fmt)
            break
        except ValueError:
            continue
    if dt_date is None:
        # Try ISO-ish prefix
        try:
            dt_date = datetime.fromisoformat(date_str.replace("Z", "+00:00")).replace(tzinfo=None)
        except Exception:
            return None, False

    if not time_str:
        return dt_date, True

    time_formats = ["%H:%M", "%I:%M %p", "%I:%M%p", "%H.%M", "%I.%M %p"]
    for fmt in time_formats:
        try:
            t = datetime.strptime(time_str.upper().replace(".", ":"), fmt)
            return dt_date.replace(hour=t.hour, minute=t.minute, second=0), False
        except ValueError:
            continue
    # Try extracting a time token
    m = re.search(r"(\d{1,2})[:.](\d{2})\s*(AM|PM)?", time_str, re.IGNORECASE)
    if m:
        hour = int(m.group(1))
        minute = int(m.group(2))
        ampm = (m.group(3) or "").upper()
        if ampm == "PM" and hour != 12:
            hour += 12
        if ampm == "AM" and hour == 12:
            hour = 0
        if 0 <= hour <= 23 and 0 <= minute <= 59:
            return dt_date.replace(hour=hour, minute=minute, second=0), False
    return dt_date, True


def _dtstamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def _format_dt_local(dt: datetime) -> str:
    return dt.strftime("%Y%m%dT%H%M%S")


def _format_date(d: datetime) -> str:
    return d.strftime("%Y%m%d")


def _uid_for_deadline(deadline: DeadlineItem) -> str:
    raw = "|".join(
        [
            str(deadline.notice_id or ""),
            deadline.notice_name,
            deadline.title,
            deadline.due_date,
            deadline.due_time or "",
            str(deadline.page_number or ""),
        ]
    )
    digest = hashlib.sha1(raw.encode("utf-8")).hexdigest()[:16]
    return f"arikkai-{digest}@arikkai.local"


def _alarms_for_urgency(urgency: str) -> list[timedelta]:
    u = (urgency or "medium").lower()
    if u == "critical":
        return [timedelta(days=7), timedelta(hours=24), timedelta(hours=2)]
    if u == "high":
        return [timedelta(days=3), timedelta(hours=24)]
    return [timedelta(hours=24)]


def _alarm_lines(trigger: timedelta) -> list[str]:
    total_seconds = int(trigger.total_seconds())
    days = total_seconds // 86400
    hours = (total_seconds % 86400) // 3600
    # Use day-based trigger when clean, else hour-based.
    if hours == 0 and days > 0:
        trig = f"-P{days}D"
    else:
        total_hours = total_seconds // 3600
        trig = f"-PT{total_hours}H"
    return [
        "BEGIN:VALARM",
        f"TRIGGER:{trig}",
        "ACTION:DISPLAY",
        "DESCRIPTION:ArikkAI deadline reminder",
        "END:VALARM",
    ]


def export_deadlines_to_ics(
    deadlines: list[DeadlineItem],
    *,
    calendar_name: str = "ArikkAI Deadlines",
) -> str:
    """Export deadlines as an iCalendar (.ics) string.

    Args:
        deadlines: Deadline items to include.
        calendar_name: Calendar display name.

    Returns:
        ICS file content as a string.
    """
    now = _dtstamp()
    lines: list[str] = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//ArikkAI//Deadline Export//EN",
        "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH",
        _fold_ics_line(f"X-WR-CALNAME:{_escape_ics_text(calendar_name)}"),
    ]

    for dl in deadlines:
        dt, all_day = _parse_due_datetime(dl.due_date, dl.due_time)
        if dt is None:
            # Skip invalid dates rather than producing broken ICS.
            continue
        uid = _uid_for_deadline(dl)
        summary = dl.title or "Notice deadline"
        priority = _PRIORITY_MAP.get((dl.urgency or "medium").lower(), 5)
        desc_parts = [
            f"Notice: {dl.notice_name}",
            f"Urgency: {(dl.urgency or 'medium').upper()}",
        ]
        if dl.page_number:
            desc_parts.append(f"Source page: {dl.page_number}")
        if dl.penalty_or_note:
            desc_parts.append(f"Penalty/Note: {dl.penalty_or_note}")
        if dl.venue:
            desc_parts.append(f"Venue: {dl.venue}")
        description = "\n".join(desc_parts)

        lines.extend(["BEGIN:VEVENT", f"UID:{uid}", f"DTSTAMP:{now}"])
        if all_day:
            lines.append(f"DTSTART;VALUE=DATE:{_format_date(dt)}")
            lines.append(f"DTEND;VALUE=DATE:{_format_date(dt + timedelta(days=1))}")
        else:
            lines.append(f"DTSTART:{_format_dt_local(dt)}")
            # Default 1-hour duration when only a start time is known.
            lines.append(f"DTEND:{_format_dt_local(dt + timedelta(hours=1))}")
        lines.append(_fold_ics_line(f"SUMMARY:{_escape_ics_text(summary)}"))
        lines.append(_fold_ics_line(f"DESCRIPTION:{_escape_ics_text(description)}"))
        if dl.venue:
            lines.append(_fold_ics_line(f"LOCATION:{_escape_ics_text(dl.venue)}"))
        lines.append(f"PRIORITY:{priority}")
        lines.append("STATUS:CONFIRMED")
        for alarm in _alarms_for_urgency(dl.urgency):
            lines.extend(_alarm_lines(alarm))
        lines.append("END:VEVENT")

    lines.append("END:VCALENDAR")
    return "\r\n".join(lines) + "\r\n"


def export_deadlines_to_csv(deadlines: list[DeadlineItem]) -> str:
    """Export deadlines as CSV for spreadsheet import."""
    output = io.StringIO()
    fieldnames = [
        "notice_name",
        "title",
        "due_date",
        "due_time",
        "venue",
        "urgency",
        "penalty_or_note",
        "page_number",
    ]
    writer = csv.DictWriter(output, fieldnames=fieldnames, lineterminator="\n")
    writer.writeheader()
    for dl in deadlines:
        writer.writerow(
            {
                "notice_name": dl.notice_name,
                "title": dl.title,
                "due_date": dl.due_date,
                "due_time": dl.due_time or "",
                "venue": dl.venue or "",
                "urgency": dl.urgency,
                "penalty_or_note": dl.penalty_or_note or "",
                "page_number": dl.page_number or "",
            }
        )
    return output.getvalue()


def _dedupe_docs(notices: Iterable[NoticeExtraction]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for notice in notices:
        for doc in notice.required_documents:
            key = " ".join(doc.lower().split())
            if not key or key in seen:
                continue
            seen.add(key)
            out.append(doc.strip())
    return out


def export_brief_markdown(
    notices: list[NoticeExtraction],
    *,
    conflicts: list[ConflictAlert] | None = None,
    checklist: list[ChecklistItem] | None = None,
) -> str:
    """Export a human-readable Markdown brief for notices.

    Args:
        notices: Extracted notices to summarize.
        conflicts: Optional detected conflicts to include.
        checklist: Optional action checklist items to include.

    Returns:
        Markdown content as a string.
    """
    conflicts = conflicts or []
    checklist = checklist or []
    deadlines: list[DeadlineItem] = []
    for n in notices:
        deadlines.extend(n.deadlines)

    def _dt_key(d: DeadlineItem) -> str:
        dt, _ = _parse_due_datetime(d.due_date, d.due_time)
        return dt.isoformat() if dt else f"9999-12-31T00:00:00::{d.due_date}"

    deadlines_sorted = sorted(deadlines, key=_dt_key)
    critical_conflicts = [c for c in conflicts if c.severity.lower() == "critical"]
    master_docs = _dedupe_docs(notices)

    lines: list[str] = []
    lines.append("# ArikkAI Executive Notice Brief")
    lines.append("")
    lines.append(f"_Generated: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}_")
    lines.append("")
    lines.append("## KPI Overview")
    lines.append("")
    lines.append(f"- Notices analyzed: **{len(notices)}**")
    lines.append(f"- Deadlines tracked: **{len(deadlines_sorted)}**")
    lines.append(f"- Conflicts detected: **{len(conflicts)}** (critical: **{len(critical_conflicts)}**)")
    done = sum(1 for i in checklist if i.completed)
    lines.append(f"- Checklist progress: **{done}/{len(checklist)}** completed")
    lines.append("")

    lines.append("## Red-Flag Conflict Matrix")
    lines.append("")
    if conflicts:
        lines.append("| Severity | Type | Notice A | Notice B | Date/Detail | Recommended Action |")
        lines.append("|---|---|---|---|---|---|")
        for c in conflicts:
            detail = c.conflicting_date or c.description
            lines.append(
                "| {sev} | {typ} | {a} | {b} | {detail} | {action} |".format(
                    sev=c.severity.upper(),
                    typ=c.conflict_type.replace("|", "/"),
                    a=(c.notice_a or "-").replace("|", "/"),
                    b=(c.notice_b or "-").replace("|", "/"),
                    detail=(detail or "-").replace("|", "/").replace("\n", " "),
                    action=(c.recommended_action or "-").replace("|", "/").replace("\n", " "),
                )
            )
    else:
        lines.append("No conflicts detected.")
    lines.append("")

    lines.append("## Deadlines Table")
    lines.append("")
    if deadlines_sorted:
        lines.append("| Due Date | Time | Urgency | Notice | Deadline | Venue | Penalty/Note |")
        lines.append("|---|---|---|---|---|---|---|")
        for d in deadlines_sorted:
            lines.append(
                "| {date} | {time} | {urg} | {notice} | {title} | {venue} | {pen} |".format(
                    date=d.due_date,
                    time=d.due_time or "-",
                    urg=d.urgency.upper(),
                    notice=(d.notice_name or "-").replace("|", "/"),
                    title=(d.title or "-").replace("|", "/"),
                    venue=(d.venue or "-").replace("|", "/"),
                    pen=(d.penalty_or_note or "-").replace("|", "/").replace("\n", " "),
                )
            )
    else:
        lines.append("No deadlines extracted.")
    lines.append("")

    lines.append("## Master Document Packing List")
    lines.append("")
    if master_docs:
        for doc in master_docs:
            lines.append(f"- [ ] {doc}")
    else:
        lines.append("- [ ] No required documents listed across uploaded notices.")
    lines.append("")

    lines.append("## Notice-by-Notice Summaries")
    lines.append("")
    if notices:
        for n in notices:
            lines.append(f"### {n.notice_name}")
            meta = f"**Category:** {n.category}  |  **Urgency:** {n.urgency.upper()}"
            if n.title:
                meta += f"  |  **Title:** {n.title}"
            lines.append(meta)
            lines.append("")
            if n.executive_summary:
                lines.append(n.executive_summary)
                lines.append("")
            if n.key_points:
                lines.append("**Key points:**")
                for kp in n.key_points:
                    lines.append(f"- {kp}")
                lines.append("")
            if n.penalties_and_warnings:
                lines.append("**Penalties / warnings:**")
                for p in n.penalties_and_warnings:
                    lines.append(f"- ⚠️ {p}")
                lines.append("")
            if n.required_documents:
                lines.append("**Required documents:** " + ", ".join(n.required_documents))
                lines.append("")
    else:
        lines.append("No notices available.")
    lines.append("")

    lines.append("## Action Checklist")
    lines.append("")
    if checklist:
        for item in checklist:
            mark = "x" if item.completed else " "
            due = f" (due {item.due_date})" if item.due_date else ""
            src = f" — _{item.notice_name}_" if item.notice_name else ""
            lines.append(f"- [{mark}] **{item.priority.upper()}**: {item.task}{due}{src}")
    else:
        lines.append("- [ ] No checklist items yet.")

    lines.append("")
    return "\n".join(lines)
