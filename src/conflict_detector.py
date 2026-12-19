"""Detection and comparison of conflicting information across notices."""

from __future__ import annotations

import json
import re
import time
from difflib import SequenceMatcher
from itertools import combinations
from typing import TYPE_CHECKING, Any

from src.config import GeminiAPIError, GeminiRateLimitError, get_settings, validate_api_key
from src.models import ConflictAlert, NoticeDiff, NoticeExtraction, PageChunk

if TYPE_CHECKING:
    from src.gemini_service import GeminiService


# ---------------------------------------------------------------------------
# Shared helpers
# ---------------------------------------------------------------------------

_DATE_RE = re.compile(
    r"\b(?:\d{4}[-/.]\d{1,2}[-/.]\d{1,2}|\d{1,2}[-/.]\d{1,2}[-/.]\d{2,4}|"
    r"(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\.?\s+\d{1,2}(?:st|nd|rd|th)?(?:[, ]+\d{2,4})?|\d{1,2}(?:st|nd|rd|th)?\s+(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\.?(?:[, ]+\d{2,4})?)\b",
    re.IGNORECASE,
)
_TIME_RE = re.compile(r"\b(?:[01]?\d|2[0-3])[:.][0-5]\d(?:\s*(?:am|pm))?|\b\d{1,2}\s*(?:am|pm)\b", re.IGNORECASE)
_AMOUNT_RE = re.compile(r"(?:rs\.?|inr|₹)\s*\d[\d,]*(?:\.\d+)?|\b\d[\d,]*(?:\.\d+)?\s*(?:rs\.?|inr|rupees)\b", re.IGNORECASE)
_ROOM_RE = re.compile(r"\b(?:room|hall|lab|auditorium|block|venue)\s*[A-Za-z0-9\-]+\b", re.IGNORECASE)

_REVISION_WORDS = {"revised", "revision", "corrigendum", "addendum", "update", "updated", "amended", "amendment", "rescheduled", "postponed", "cancelled", "canceled"}


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").strip())


def _norm_key(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (text or "").lower()).strip()


def _tokens(text: str) -> set[str]:
    stop = {"the", "a", "an", "of", "for", "to", "and", "or", "in", "on", "at", "is", "are", "be", "by", "with"}
    return {t for t in re.findall(r"[a-z0-9]+", (text or "").lower()) if len(t) > 1 and t not in stop}


def _similarity(a: str, b: str) -> float:
    ak, bk = _norm_key(a), _norm_key(b)
    if not ak or not bk:
        return 0.0
    seq = SequenceMatcher(None, ak, bk).ratio()
    ta, tb = _tokens(a), _tokens(b)
    jacc = (len(ta & tb) / len(ta | tb)) if (ta or tb) else 0.0
    return max(seq, jacc)


def _extract_dates(text: str) -> list[str]:
    return [_norm(m.group(0)) for m in _DATE_RE.finditer(text or "")]


def _extract_times(text: str) -> list[str]:
    return [_norm(m.group(0)).lower() for m in _TIME_RE.finditer(text or "")]


def _extract_amounts(text: str) -> list[str]:
    out = []
    for m in _AMOUNT_RE.finditer(text or ""):
        raw = m.group(0).lower().replace(",", "").replace(" ", "")
        raw = raw.replace("rupees", "rs").replace("inr", "rs").replace("₹", "rs")
        raw = raw.replace("rs.", "rs")
        out.append(raw)
    return out


def _extract_venues(text: str) -> list[str]:
    return [_norm(m.group(0)).lower() for m in _ROOM_RE.finditer(text or "")]


def _is_revision_notice(notice: NoticeExtraction) -> bool:
    hay = f"{notice.notice_name} {notice.title} {notice.executive_summary}".lower()
    return any(w in hay for w in _REVISION_WORDS)


def _notice_label(notice: NoticeExtraction) -> str:
    return notice.title.strip() or notice.notice_name


def _page_for_notice(notice: NoticeExtraction, fallback: int | None = None) -> int | None:
    for d in notice.deadlines:
        if d.page_number:
            return d.page_number
    return fallback


def _deadline_signature(d_title: str) -> str:
    # normalize common deadline labels
    t = _norm_key(d_title)
    replacements = {
        "last date": "deadline",
        "due date": "deadline",
        "submission date": "deadline",
        "registration": "register",
        "examination": "exam",
    }
    for k, v in replacements.items():
        t = t.replace(k, v)
    return _norm(t)


def _severity_rank(sev: str) -> int:
    return {"low": 1, "medium": 2, "high": 3, "critical": 4}.get(sev, 2)


def _max_severity(a: str, b: str) -> str:
    return a if _severity_rank(a) >= _severity_rank(b) else b

# ---------------------------------------------------------------------------
# Layer 1: Deterministic deadline/date/venue conflict radar
# ---------------------------------------------------------------------------


def _collect_notice_dates(notice: NoticeExtraction) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for d in notice.deadlines:
        items.append(
            {
                "title": d.title or "Deadline",
                "date": _norm(d.due_date),
                "time": _norm(d.due_time or "").lower() or None,
                "venue": _norm(d.venue or "").lower() or None,
                "page": d.page_number,
                "penalty": _norm(d.penalty_or_note or ""),
                "raw": d,
            }
        )
    # Also mine executive summary/key points for dates when no structured deadlines exist.
    if not items:
        text_blob = "\n".join([notice.executive_summary, *notice.key_points, *notice.penalties_and_warnings])
        for dt in _extract_dates(text_blob)[:3]:
            items.append({"title": notice.title or "Notice date", "date": dt, "time": None, "venue": None, "page": None, "penalty": "", "raw": None})
    return items


def _deadline_conflicts(a: NoticeExtraction, b: NoticeExtraction) -> list[ConflictAlert]:
    alerts: list[ConflictAlert] = []
    a_items = _collect_notice_dates(a)
    b_items = _collect_notice_dates(b)
    for ai in a_items:
        for bi in b_items:
            sim = _similarity(ai["title"], bi["title"])
            same_topic = sim >= 0.45 or _deadline_signature(ai["title"]) == _deadline_signature(bi["title"])
            if not same_topic:
                # also consider generic "deadline" vs "deadline" within same category/title overlap
                if _similarity(_notice_label(a), _notice_label(b)) < 0.55:
                    continue
                # only compare if both look like generic deadlines
                if not ({"deadline", "last", "submit", "registration", "exam", "fee"} & _tokens(ai["title"]) & _tokens(bi["title"])):
                    continue

            # Date mismatch
            if ai["date"] and bi["date"] and _norm_key(ai["date"]) != _norm_key(bi["date"]):
                severity = "high"
                # Escalate when one notice looks like revision/addendum
                if _is_revision_notice(a) or _is_revision_notice(b):
                    severity = "critical"
                alerts.append(
                    ConflictAlert(
                        severity=severity,
                        conflict_type="date_mismatch",
                        title=f"Date conflict: {ai['title']}",
                        description=(
                            f"'{_notice_label(a)}' states '{ai['title']}' as {ai['date']}"
                            + (f" {ai['time']}" if ai.get("time") else "")
                            + f", but '{_notice_label(b)}' states '{bi['title']}' as {bi['date']}"
                            + (f" {bi['time']}" if bi.get("time") else "")
                            + ". Students could miss the real deadline if they follow the wrong notice."
                        ),
                        notice_a=a.notice_name,
                        page_a=ai.get("page"),
                        notice_b=b.notice_name,
                        page_b=bi.get("page"),
                        conflicting_date=bi["date"] or ai["date"],
                        recommended_action=(
                            "Treat the latest revised/addendum notice as authoritative and confirm with the issuing office; "
                            "update calendar/reminders to the correct date."
                        ),
                    )
                )
                # Don't continue; also check time/venue/penalty differences for richer reporting.

            # Same date but time mismatch
            if ai["date"] and bi["date"] and _norm_key(ai["date"]) == _norm_key(bi["date"]):
                if ai.get("time") and bi.get("time") and _norm_key(ai["time"]) != _norm_key(bi["time"]):
                    alerts.append(
                        ConflictAlert(
                            severity="high",
                            conflict_type="time_mismatch",
                            title=f"Time conflict: {ai['title']}",
                            description=(
                                f"'{_notice_label(a)}' lists {ai['title']} on {ai['date']} at {ai['time']}, "
                                f"but '{_notice_label(b)}' lists it at {bi['time']} on the same date."
                            ),
                            notice_a=a.notice_name,
                            page_a=ai.get("page"),
                            notice_b=b.notice_name,
                            page_b=bi.get("page"),
                            conflicting_date=ai["date"],
                            recommended_action="Verify the correct reporting time with the department and follow the latest notice.",
                        )
                    )
                # Same date/time but venue mismatch
                if ai.get("venue") and bi.get("venue") and _norm_key(ai["venue"]) != _norm_key(bi["venue"]):
                    if _similarity(ai["venue"], bi["venue"]) < 0.9:
                        alerts.append(
                            ConflictAlert(
                                severity="high",
                                conflict_type="venue_mismatch",
                                title=f"Venue conflict: {ai['title']}",
                                description=(
                                    f"'{_notice_label(a)}' gives venue '{ai['venue']}' for {ai['title']} ({ai['date']}), "
                                    f"but '{_notice_label(b)}' gives '{bi['venue']}'."
                                ),
                                notice_a=a.notice_name,
                                page_a=ai.get("page"),
                                notice_b=b.notice_name,
                                page_b=bi.get("page"),
                                conflicting_date=ai["date"],
                                recommended_action="Confirm the correct venue from the latest official notice before attending.",
                            )
                        )

            # Penalty/amount mismatch on similar deadline
            if ai.get("penalty") and bi.get("penalty") and same_topic:
                a_amt = _extract_amounts(ai["penalty"])
                b_amt = _extract_amounts(bi["penalty"])
                if a_amt and b_amt and set(a_amt) != set(b_amt):
                    alerts.append(
                        ConflictAlert(
                            severity="medium",
                            conflict_type="penalty_mismatch",
                            title=f"Penalty/fee mismatch: {ai['title']}",
                            description=(
                                f"'{_notice_label(a)}' mentions penalty/fee '{ai['penalty']}', while "
                                f"'{_notice_label(b)}' mentions '{bi['penalty']}' for a similar deadline."
                            ),
                            notice_a=a.notice_name,
                            page_a=ai.get("page"),
                            notice_b=b.notice_name,
                            page_b=bi.get("page"),
                            conflicting_date=ai.get("date") or bi.get("date"),
                            recommended_action="Check the latest notice/addendum for the correct fee/penalty amount before paying.",
                        )
                    )
    return alerts

# ---------------------------------------------------------------------------
# Layer 2: Rule / eligibility / document contradiction radar (deterministic)
# ---------------------------------------------------------------------------


def _eligibility_conflicts(a: NoticeExtraction, b: NoticeExtraction) -> list[ConflictAlert]:
    alerts: list[ConflictAlert] = []
    # Only compare if notices appear related.
    if _similarity(_notice_label(a), _notice_label(b)) < 0.35 and not (_is_revision_notice(a) or _is_revision_notice(b)):
        # still compare when categories strongly match
        if _norm_key(a.category) != _norm_key(b.category) or not a.category:
            return alerts

    ea, eb = a.eligibility, b.eligibility
    # CGPA mismatch
    if ea.min_cgpa is not None and eb.min_cgpa is not None and abs(ea.min_cgpa - eb.min_cgpa) > 1e-9:
        alerts.append(
            ConflictAlert(
                severity="high",
                conflict_type="eligibility_mismatch",
                title="Minimum CGPA requirement conflicts",
                description=(
                    f"'{_notice_label(a)}' requires minimum CGPA {ea.min_cgpa}, but "
                    f"'{_notice_label(b)}' requires minimum CGPA {eb.min_cgpa}."
                ),
                notice_a=a.notice_name,
                page_a=_page_for_notice(a),
                notice_b=b.notice_name,
                page_b=_page_for_notice(b),
                conflicting_date=None,
                recommended_action="Use the latest official eligibility criteria and confirm with the coordinator before applying.",
            )
        )

    # Year restriction mismatch
    years_a = sorted(set(ea.years or []))
    years_b = sorted(set(eb.years or []))
    if years_a and years_b and years_a != years_b:
        alerts.append(
            ConflictAlert(
                severity="medium",
                conflict_type="eligibility_mismatch",
                title="Eligible year-of-study rules differ",
                description=(
                    f"'{_notice_label(a)}' applies to years {years_a}, but '{_notice_label(b)}' applies to years {years_b}."
                ),
                notice_a=a.notice_name,
                page_a=_page_for_notice(a),
                notice_b=b.notice_name,
                page_b=_page_for_notice(b),
                conflicting_date=None,
                recommended_action="Check which notice is the latest for your batch/year before acting.",
            )
        )

    # Department scope mismatch (only flag when both specify and overlap in topic)
    deps_a = { _norm_key(d) for d in (ea.departments or []) if _norm_key(d) }
    deps_b = { _norm_key(d) for d in (eb.departments or []) if _norm_key(d) }
    if deps_a and deps_b and deps_a != deps_b and _similarity(_notice_label(a), _notice_label(b)) >= 0.45:
        alerts.append(
            ConflictAlert(
                severity="medium",
                conflict_type="eligibility_mismatch",
                title="Department eligibility differs across notices",
                description=(
                    f"'{_notice_label(a)}' targets departments {sorted(ea.departments)}, while "
                    f"'{_notice_label(b)}' targets {sorted(eb.departments)}."
                ),
                notice_a=a.notice_name,
                page_a=_page_for_notice(a),
                notice_b=b.notice_name,
                page_b=_page_for_notice(b),
                conflicting_date=None,
                recommended_action="Verify department applicability from the latest notice or department office.",
            )
        )
    return alerts


def _amount_rule_conflicts(a: NoticeExtraction, b: NoticeExtraction) -> list[ConflictAlert]:
    """Detect conflicting fee/amount mentions in summaries/key points/penalties for related notices."""
    alerts: list[ConflictAlert] = []
    if _similarity(_notice_label(a), _notice_label(b)) < 0.4 and _norm_key(a.category) != _norm_key(b.category):
        return alerts

    def collect_amounts(notice: NoticeExtraction) -> list[tuple[str, str]]:
        pairs: list[tuple[str, str]] = []
        for text in [notice.executive_summary, *notice.key_points, *notice.penalties_and_warnings]:
            for amt in _extract_amounts(text):
                pairs.append((amt, _norm(text)))
        # dedupe by amount+context
        seen = set()
        uniq = []
        for amt, ctx in pairs:
            k = (amt, ctx[:80].lower())
            if k in seen:
                continue
            seen.add(k)
            uniq.append((amt, ctx))
        return uniq

    amts_a = collect_amounts(a)
    amts_b = collect_amounts(b)
    if not amts_a or not amts_b:
        return alerts

    # If related notices mention different amounts in contexts with overlapping keywords, flag.
    for amt_a, ctx_a in amts_a:
        for amt_b, ctx_b in amts_b:
            if amt_a == amt_b:
                continue
            ctx_sim = _similarity(ctx_a, ctx_b)
            shared = _tokens(ctx_a) & _tokens(ctx_b)
            money_topic = bool(shared & {"fee", "fine", "penalty", "late", "payment", "dues", "amount", "rs", "inr"})
            if ctx_sim >= 0.35 or (money_topic and len(shared) >= 2):
                alerts.append(
                    ConflictAlert(
                        severity="high" if money_topic else "medium",
                        conflict_type="amount_mismatch",
                        title="Fee/amount conflict across notices",
                        description=(
                            f"'{_notice_label(a)}' mentions {amt_a} ('{ctx_a[:140]}'), but "
                            f"'{_notice_label(b)}' mentions {amt_b} ('{ctx_b[:140]}')."
                        ),
                        notice_a=a.notice_name,
                        page_a=_page_for_notice(a),
                        notice_b=b.notice_name,
                        page_b=_page_for_notice(b),
                        conflicting_date=None,
                        recommended_action="Confirm the correct amount from the latest official notice before paying.",
                    )
                )
                return alerts
    return alerts

# ---------------------------------------------------------------------------
# Layer 3: Revision/supersession radar
# ---------------------------------------------------------------------------


def _revision_conflicts(a: NoticeExtraction, b: NoticeExtraction) -> list[ConflictAlert]:
    alerts: list[ConflictAlert] = []
    a_rev = _is_revision_notice(a)
    b_rev = _is_revision_notice(b)
    if not (a_rev or b_rev):
        return alerts
    # If one is a revision and they look related, flag a supersession/conflict risk.
    sim = _similarity(_notice_label(a), _notice_label(b))
    cat_match = _norm_key(a.category) and _norm_key(a.category) == _norm_key(b.category)
    if sim < 0.35 and not cat_match:
        return alerts

    newer, older = (a, b) if a_rev and not b_rev else ((b, a) if b_rev and not a_rev else (a, b))
    # Find concrete changed dates if present
    dates_new = []
    for d in newer.deadlines:
        if d.due_date:
            dates_new.append(_norm(d.due_date))
    dates_old = []
    for d in older.deadlines:
        if d.due_date:
            dates_old.append(_norm(d.due_date))
    changed_date = None
    for dn in dates_new:
        if dn and all(_norm_key(dn) != _norm_key(do) for do in dates_old):
            changed_date = dn
            break

    alerts.append(
        ConflictAlert(
            severity="critical" if changed_date else "high",
            conflict_type="superseded_notice",
            title="Revised/addendum notice may supersede an earlier notice",
            description=(
                f"'{_notice_label(newer)}' appears to revise or update '{_notice_label(older)}'. "
                + (
                    f"It introduces a different key date ({changed_date}), which may override the older notice."
                    if changed_date
                    else "Students should treat the revised notice as the latest source of truth."
                )
            ),
            notice_a=newer.notice_name,
            page_a=_page_for_notice(newer),
            notice_b=older.notice_name,
            page_b=_page_for_notice(older),
            conflicting_date=changed_date,
            recommended_action="Follow the revised/addendum notice and ignore superseded instructions from the older notice after confirmation.",
        )
    )
    return alerts


def _dedupe_alerts(alerts: list[ConflictAlert]) -> list[ConflictAlert]:
    out: list[ConflictAlert] = []
    seen: set[tuple[str, str, str, str, str]] = set()
    for alert in alerts:
        key = (
            alert.conflict_type.strip().lower(),
            "||".join(sorted([alert.notice_a.strip().lower(), alert.notice_b.strip().lower()])),
            _norm_key(alert.title),
            _norm_key(alert.conflicting_date or ""),
            _norm_key(alert.description)[:120],
        )
        if key in seen:
            continue
        seen.add(key)
        out.append(alert)
    # Sort by severity then type
    out.sort(key=lambda a: (-_severity_rank(a.severity), a.conflict_type, a.title))
    return out


def detect_deterministic_conflicts(
    notices: list[NoticeExtraction],
    pages: list[PageChunk] | None = None,
) -> list[ConflictAlert]:
    """Detect obvious conflicts using deterministic rules (dates/times/venues/etc.)."""
    _ = pages  # pages reserved for future evidence mapping / compatibility
    alerts: list[ConflictAlert] = []
    if not notices or len(notices) < 2:
        return []

    for a, b in combinations(notices, 2):
        alerts.extend(_deadline_conflicts(a, b))
        alerts.extend(_eligibility_conflicts(a, b))
        alerts.extend(_amount_rule_conflicts(a, b))
        alerts.extend(_revision_conflicts(a, b))

    return _dedupe_alerts(alerts)

# ---------------------------------------------------------------------------
# Gemini-assisted semantic conflict layer
# ---------------------------------------------------------------------------


def _get_model_config(gemini: "GeminiService | None") -> tuple[str, str, str]:
    api_key = getattr(gemini, "api_key", None) if gemini is not None else None
    model = getattr(gemini, "model", None) if gemini is not None else None
    fallback = getattr(gemini, "fallback_model", None) if gemini is not None else None

    settings = None
    if not api_key or not model or not fallback:
        try:
            settings = get_settings(require_api_key=not bool(api_key))
        except Exception:
            settings = None

    resolved_key = (api_key or (settings.gemini_api_key if settings else "") or "").strip()
    resolved_model = (model or (settings.gemini_model if settings else "") or "gemini-2.0-flash").strip()
    resolved_fallback = (
        fallback
        or (settings.gemini_fallback_model if settings else "")
        or "gemini-2.0-flash-lite"
    ).strip()
    resolved_key = validate_api_key(resolved_key)
    return resolved_key, resolved_model, resolved_fallback


def _is_rate_limit_error(exc: Exception) -> bool:
    msg = str(exc).lower()
    code = getattr(exc, "code", None) or getattr(exc, "status_code", None)
    return code == 429 or "429" in msg or "rate" in msg and "limit" in msg or "resource_exhausted" in msg


def _is_transient_error(exc: Exception) -> bool:
    msg = str(exc).lower()
    code = getattr(exc, "code", None) or getattr(exc, "status_code", None)
    return code in {429, 500, 502, 503, 504} or any(t in msg for t in ["429", "500", "502", "503", "504", "unavailable", "timeout", "temporarily"])


def _call_gemini_json(
    *,
    gemini: "GeminiService | None",
    system_instruction: str,
    user_content: str,
    response_schema: Any = None,
) -> Any:
    try:
        from google import genai  # type: ignore
        from google.genai import types  # type: ignore
    except Exception as e:  # pragma: no cover
        raise GeminiAPIError("google-genai SDK is not available. Install dependencies from requirements.txt.") from e

    api_key, model, fallback_model = _get_model_config(gemini)
    client = genai.Client(api_key=api_key)
    last_error: Exception | None = None
    models_to_try = [model] + ([fallback_model] if fallback_model and fallback_model != model else [])

    for model_name in models_to_try:
        for attempt in range(3):
            try:
                config_kwargs: dict[str, Any] = {
                    "system_instruction": system_instruction,
                    "response_mime_type": "application/json",
                    "temperature": 0.1,
                }
                if response_schema is not None:
                    config_kwargs["response_schema"] = response_schema
                response = client.models.generate_content(
                    model=model_name,
                    contents=user_content,
                    config=types.GenerateContentConfig(**config_kwargs),
                )
                parsed = getattr(response, "parsed", None)
                if parsed is not None:
                    if isinstance(parsed, dict):
                        return parsed
                    if isinstance(parsed, list):
                        return parsed
                    if hasattr(parsed, "model_dump"):
                        return parsed.model_dump()
                text = getattr(response, "text", None) or str(response)
                return json.loads(text)
            except Exception as exc:  # noqa: BLE001
                last_error = exc
                if _is_transient_error(exc) and attempt < 2:
                    time.sleep((1.5 if _is_rate_limit_error(exc) else 0.8) * (2 ** attempt))
                    continue
                break

    if last_error and _is_rate_limit_error(last_error):
        raise GeminiRateLimitError(f"Gemini rate limit/quota exceeded: {last_error}") from last_error
    raise GeminiAPIError(f"Gemini request failed: {last_error}") from last_error


def _compact_notice(notice: NoticeExtraction) -> dict[str, Any]:
    return {
        "notice_name": notice.notice_name,
        "title": notice.title,
        "category": notice.category,
        "executive_summary": notice.executive_summary,
        "key_points": notice.key_points[:12],
        "deadlines": [
            {
                "title": d.title,
                "due_date": d.due_date,
                "due_time": d.due_time,
                "venue": d.venue,
                "penalty_or_note": d.penalty_or_note,
                "page_number": d.page_number,
            }
            for d in notice.deadlines[:20]
        ],
        "eligibility": notice.eligibility.model_dump(),
        "required_documents": notice.required_documents[:20],
        "penalties_and_warnings": notice.penalties_and_warnings[:20],
        "contact_info": notice.contact_info[:10],
    }


def _pages_context(pages: list[PageChunk] | None, limit_chars: int = 6000) -> str:
    if not pages:
        return "(no page text provided)"
    blocks: list[str] = []
    total = 0
    for p in pages:
        block = f"[{p.notice_name} | page {p.page_number}]\n{_norm(p.text)[:1200]}"
        if total + len(block) > limit_chars:
            break
        blocks.append(block)
        total += len(block)
    return "\n\n".join(blocks) if blocks else "(no page text provided)"


def _semantic_conflicts_with_gemini(
    notices: list[NoticeExtraction],
    pages: list[PageChunk] | None,
    gemini: "GeminiService | None",
) -> list[ConflictAlert]:
    if gemini is None or len(notices) < 2:
        return []

    system = """You are ArikkAI Conflict Radar, a forensic auditor for college notices.
Find real conflicts/contradictions across notices. Only report conflicts supported by the provided data.
Return JSON with key "conflicts" as a list of objects with keys:
conflict_type, title, description, notice_a, page_a, notice_b, page_b, conflicting_date, recommended_action, severity.
severity must be one of: low, medium, high, critical.
Use page numbers when evidence exists; otherwise null. Do not invent notices or facts."""

    payload = {
        "notices": [_compact_notice(n) for n in notices],
        "page_evidence": _pages_context(pages),
        "task": (
            "Detect semantic conflicts: superseded instructions, conflicting eligibility rules, fee/penalty contradictions, "
            "venue/time/date contradictions, document requirement contradictions, and ambiguous instructions that could harm students. "
            "Do not repeat obvious duplicates. Return empty list if none."
        ),
    }

    raw = _call_gemini_json(
        gemini=gemini,
        system_instruction=system,
        user_content=json.dumps(payload, ensure_ascii=False),
    )

    items = []
    if isinstance(raw, dict):
        items = raw.get("conflicts", []) or []
    elif isinstance(raw, list):
        items = raw
    alerts: list[ConflictAlert] = []
    valid_names = {n.notice_name for n in notices}
    for item in items:
        if not isinstance(item, dict):
            continue
        notice_a = str(item.get("notice_a") or "").strip()
        notice_b = str(item.get("notice_b") or "").strip()
        # Keep only conflicts that reference known notices (or allow empty but skip if both empty)
        if notice_a and notice_a not in valid_names:
            # try loose match
            match = next((n.notice_name for n in notices if _norm_key(n.notice_name) == _norm_key(notice_a) or _norm_key(_notice_label(n)) == _norm_key(notice_a)), None)
            notice_a = match or notice_a
        if notice_b and notice_b not in valid_names:
            match = next((n.notice_name for n in notices if _norm_key(n.notice_name) == _norm_key(notice_b) or _norm_key(_notice_label(n)) == _norm_key(notice_b)), None)
            notice_b = match or notice_b
        if not notice_a or not notice_b or notice_a == notice_b:
            continue
        sev = str(item.get("severity") or "medium").lower().strip()
        if sev not in {"low", "medium", "high", "critical"}:
            sev = "medium"
        ctype = str(item.get("conflict_type") or "semantic_conflict").strip() or "semantic_conflict"
        title = _norm(str(item.get("title") or "Potential conflict detected"))
        desc = _norm(str(item.get("description") or "Conflicting information was detected across notices."))
        if not desc:
            continue
        page_a = item.get("page_a")
        page_b = item.get("page_b")
        try:
            page_a = int(page_a) if page_a is not None else None
        except Exception:
            page_a = None
        try:
            page_b = int(page_b) if page_b is not None else None
        except Exception:
            page_b = None
        alerts.append(
            ConflictAlert(
                severity=sev,  # type: ignore[arg-type]
                conflict_type=ctype,
                title=title[:140],
                description=desc,
                notice_a=notice_a,
                page_a=page_a,
                notice_b=notice_b,
                page_b=page_b,
                conflicting_date=_norm(str(item.get("conflicting_date") or "")) or None,
                recommended_action=_norm(str(item.get("recommended_action") or "Verify with the issuing office and follow the latest notice.")),
            )
        )
    return _dedupe_alerts(alerts)

def detect_all_conflicts(
    notices: list[NoticeExtraction],
    pages: list[PageChunk] | None = None,
    gemini: GeminiService | None = None,
) -> list[ConflictAlert]:
    """Detect conflicts using deterministic checks and optional Gemini-assisted analysis."""
    alerts = detect_deterministic_conflicts(notices, pages)
    if gemini is None or len(notices) < 2:
        return alerts

    semantic = _semantic_conflicts_with_gemini(notices, pages, gemini)
    return _dedupe_alerts([*alerts, *semantic])


# ---------------------------------------------------------------------------
# Forensic Notice Diff Comparator
# ---------------------------------------------------------------------------


def _collect_notice_points(notice: NoticeExtraction) -> list[str]:
    points: list[str] = []
    if notice.executive_summary:
        points.append(f"Summary: {_norm(notice.executive_summary)}")
    for kp in notice.key_points:
        points.append(f"Point: {_norm(kp)}")
    for d in notice.deadlines:
        bits = [d.title, d.due_date]
        if d.due_time:
            bits.append(d.due_time)
        if d.venue:
            bits.append(f"@ {d.venue}")
        if d.penalty_or_note:
            bits.append(f"({d.penalty_or_note})")
        points.append("Deadline: " + " | ".join(_norm(b) for b in bits if _norm(b)))
    if notice.eligibility:
        elig = notice.eligibility
        if elig.summary:
            points.append(f"Eligibility: {_norm(elig.summary)}")
        if elig.min_cgpa is not None:
            points.append(f"Eligibility: min CGPA {elig.min_cgpa}")
        if elig.departments:
            points.append("Eligibility: departments " + ", ".join(sorted(elig.departments)))
        if elig.years:
            points.append("Eligibility: years " + ", ".join(str(y) for y in sorted(elig.years)))
        for cond in elig.extra_conditions:
            points.append(f"Eligibility condition: {_norm(cond)}")
    for doc in notice.required_documents:
        points.append(f"Required doc: {_norm(doc)}")
    for p in notice.penalties_and_warnings:
        points.append(f"Penalty/warning: {_norm(p)}")
    for c in notice.contact_info:
        points.append(f"Contact: {_norm(c)}")
    # dedupe while preserving order
    seen = set()
    out = []
    for p in points:
        k = _norm_key(p)
        if not k or k in seen:
            continue
        seen.add(k)
        out.append(p)
    return out


def _best_match(item: str, candidates: list[str]) -> tuple[str | None, float]:
    best = None
    best_score = 0.0
    for c in candidates:
        score = _similarity(item, c)
        if score > best_score:
            best_score = score
            best = c
    return best, best_score


def _deterministic_diff(notice_a: NoticeExtraction, notice_b: NoticeExtraction) -> NoticeDiff:
    a_points = _collect_notice_points(notice_a)
    b_points = _collect_notice_points(notice_b)

    added: list[str] = []
    changed: list[str] = []
    removed: list[str] = []
    matched_b: set[int] = set()

    for a in a_points:
        match, score = _best_match(a, b_points)
        if match is None or score < 0.45:
            removed.append(f"Only in {notice_a.notice_name}: {a}")
            continue
        b_idx = b_points.index(match)
        matched_b.add(b_idx)
        if score >= 0.93:
            continue  # essentially same
        # Changed: similar topic but different detail
        changed.append(f"Changed: '{a}' -> '{match}'")

    for i, b in enumerate(b_points):
        if i in matched_b:
            continue
        # check if it was near-match already handled
        match, score = _best_match(b, a_points)
        if match is not None and score >= 0.45:
            # likely already captured as changed/removed; avoid duplicate noise
            if score < 0.93 and not any(match in c and b in c for c in changed):
                changed.append(f"Changed: '{match}' -> '{b}'")
            continue
        added.append(f"Only in {notice_b.notice_name}: {b}")

    # Explicit date/rule/amount change highlights
    a_dates = {(d.title, d.due_date, d.due_time or "", d.venue or "") for d in notice_a.deadlines}
    b_dates = {(d.title, d.due_date, d.due_time or "", d.venue or "") for d in notice_b.deadlines}
    for d in notice_a.deadlines:
        for e in notice_b.deadlines:
            if _similarity(d.title, e.title) >= 0.45:
                if _norm_key(d.due_date) != _norm_key(e.due_date):
                    changed.append(
                        f"Date changed for '{d.title}': {notice_a.notice_name}={d.due_date} | {notice_b.notice_name}={e.due_date}"
                    )
                if _norm_key(d.due_time or "") != _norm_key(e.due_time or "") and (d.due_time or e.due_time):
                    changed.append(
                        f"Time changed for '{d.title}': {notice_a.notice_name}={d.due_time or '—'} | {notice_b.notice_name}={e.due_time or '—'}"
                    )
                if _norm_key(d.venue or "") != _norm_key(e.venue or "") and (d.venue or e.venue):
                    changed.append(
                        f"Venue changed for '{d.title}': {notice_a.notice_name}={d.venue or '—'} | {notice_b.notice_name}={e.venue or '—'}"
                    )

    # Deduplicate while preserving order
    def _uniq(items: list[str]) -> list[str]:
        seen: set[str] = set()
        out: list[str] = []
        for it in items:
            k = _norm_key(it)
            if not k or k in seen:
                continue
            seen.add(k)
            out.append(it)
        return out

    added = _uniq(added)
    changed = _uniq(changed)
    removed = _uniq(removed)

    summary_parts = []
    if changed:
        summary_parts.append(f"{len(changed)} changed item(s)")
    if added:
        summary_parts.append(f"{len(added)} new item(s) in {notice_b.notice_name}")
    if removed:
        summary_parts.append(f"{len(removed)} item(s) only in {notice_a.notice_name}")
    if not summary_parts:
        summary_parts.append("No material differences detected between the two notices.")

    # Add forensic note when revision signals exist
    if _is_revision_notice(notice_b) and not _is_revision_notice(notice_a):
        summary_parts.insert(0, f"{notice_b.notice_name} appears to be a revision/addendum of {notice_a.notice_name}.")

    return NoticeDiff(
        notice_a=notice_a.notice_name,
        notice_b=notice_b.notice_name,
        summary=" ".join(summary_parts),
        added_or_new=added,
        changed_dates_or_rules=changed,
        removed_or_superseded=removed,
    )

def _merge_diff(base: NoticeDiff, refined: NoticeDiff) -> NoticeDiff:
    def _uniq(items: list[str]) -> list[str]:
        seen: set[str] = set()
        out: list[str] = []
        for it in items:
            k = _norm_key(it)
            if not k or k in seen:
                continue
            seen.add(k)
            out.append(_norm(it))
        return out

    summary = _norm(refined.summary) or base.summary
    added = _uniq([*refined.added_or_new, *base.added_or_new])
    changed = _uniq([*refined.changed_dates_or_rules, *base.changed_dates_or_rules])
    removed = _uniq([*refined.removed_or_superseded, *base.removed_or_superseded])
    return NoticeDiff(
        notice_a=base.notice_a,
        notice_b=base.notice_b,
        summary=summary,
        added_or_new=added,
        changed_dates_or_rules=changed,
        removed_or_superseded=removed,
    )


def _gemini_refine_diff(
    notice_a: NoticeExtraction,
    notice_b: NoticeExtraction,
    base: NoticeDiff,
    gemini: "GeminiService",
) -> NoticeDiff:
    system = """You are ArikkAI, a forensic notice-diff auditor.
Compare two college notices and produce a precise, student-safe diff.
Only use the provided notice data. Do not invent facts.
Return JSON matching the schema with keys: notice_a, notice_b, summary, added_or_new, changed_dates_or_rules, removed_or_superseded.
Focus on deadlines, fees/penalties, eligibility rules, required documents, venues/times, and superseding instructions."""

    payload = {
        "notice_a": _compact_notice(notice_a),
        "notice_b": _compact_notice(notice_b),
        "deterministic_baseline_diff": base.model_dump(),
        "task": (
            "Refine this diff for clarity and completeness. Keep it factual and specific. "
            "Highlight any superseding/revised instruction explicitly in summary and changed_dates_or_rules."
        ),
    }
    raw = _call_gemini_json(
        gemini=gemini,
        system_instruction=system,
        user_content=json.dumps(payload, ensure_ascii=False),
        response_schema=NoticeDiff,
    )
    if isinstance(raw, NoticeDiff):
        refined = raw
    elif isinstance(raw, dict):
        # Ensure required names present
        raw.setdefault("notice_a", notice_a.notice_name)
        raw.setdefault("notice_b", notice_b.notice_name)
        # Coerce list fields
        for k in ["added_or_new", "changed_dates_or_rules", "removed_or_superseded"]:
            v = raw.get(k, [])
            if isinstance(v, str):
                raw[k] = [v]
            elif isinstance(v, list):
                raw[k] = [str(x) for x in v if str(x).strip()]
            else:
                raw[k] = []
        raw.setdefault("summary", "")
        refined = NoticeDiff(**raw)
    else:
        refined = base
    # Force correct notice names
    return refined.model_copy(update={"notice_a": notice_a.notice_name, "notice_b": notice_b.notice_name})


def compare_two_notices(
    notice_a: NoticeExtraction,
    notice_b: NoticeExtraction,
    gemini: GeminiService | None = None,
) -> NoticeDiff:
    """Compare two notices and summarize additions, changes, and removals."""
    base = _deterministic_diff(notice_a, notice_b)
    if gemini is None:
        return base
    try:
        refined = _gemini_refine_diff(notice_a, notice_b, base, gemini)
        return _merge_diff(base, refined)
    except (GeminiAPIError, GeminiRateLimitError):
        # Fall back to deterministic diff so the feature still works offline/when quota is hit.
        # (Callers that need to surface the Gemini error can use detect_all_conflicts/gemini paths directly.)
        return base
    except Exception:
        return base


