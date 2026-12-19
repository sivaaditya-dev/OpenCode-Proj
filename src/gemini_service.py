"""Gemini-powered extraction and generation services using the official google-genai SDK."""

from __future__ import annotations

import hashlib
import json
import os
import random
import re
import time
from typing import Any

from pydantic import ValidationError

try:
    from google import genai
    from google.genai import types
except Exception:  # pragma: no cover - allows tests to import module when SDK is absent
    genai = None  # type: ignore[assignment]

    class _TypesShim:
        """Minimal shim so the module imports when google-genai is not installed."""

        class GenerateContentConfig:
            def __init__(self, **kwargs: Any) -> None:
                self.kwargs = kwargs
                self.__dict__.update(kwargs)

    types = _TypesShim()  # type: ignore[assignment]

from src.config import (
    GeminiAPIError,
    GeminiConfigError,
    GeminiRateLimitError,
    get_settings,
    validate_api_key,
)
from src.models import (
    ChecklistItem,
    ConflictAlert,
    DeadlineItem,
    EligibilityMatch,
    EligibilityRule,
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
        self.api_key = (api_key or "").strip() or None
        self.model = (model or "").strip() or None
        self.fallback_model = (fallback_model or "").strip() or None
        self._client: Any = None
        self._cache: dict[tuple[str, str, str], Any] = {}
        self._telemetry = {
            "api_calls": 0,
            "cache_hits": 0,
            "fallback_triggers": 0,
            "last_active_model": "",
            "total_latency_ms": 0.0,
            "latency_samples": 0,
        }

    # ------------------------------------------------------------------
    # Configuration / client helpers
    # ------------------------------------------------------------------
    def _resolved_api_key(self) -> str:
        if self.api_key:
            return validate_api_key(self.api_key)
        settings = get_settings(require_api_key=True)
        return validate_api_key(settings.gemini_api_key)

    def _resolved_model(self) -> str:
        if self.model:
            return self.model
        # Read env directly to avoid poisoning get_settings()'s lru_cache with require_api_key=False.
        from dotenv import load_dotenv

        load_dotenv()
        return os.getenv("GEMINI_MODEL", "gemini-helium").strip() or "gemini-helium"

    def _resolved_fallback_model(self) -> str:
        if self.fallback_model:
            return self.fallback_model
        from dotenv import load_dotenv

        load_dotenv()
        return (
            os.getenv("GEMINI_FALLBACK_MODEL", "gemini-3.5-flash-lite").strip()
            or "gemini-3.5-flash-lite"
        )

    def _get_client(self) -> Any:
        if self._client is None:
            if genai is None:
                raise GeminiAPIError(
                    "google-genai SDK is not available. Install dependencies with `pip install -r requirements.txt`."
                )
            api_key = self._resolved_api_key()
            self._client = genai.Client(api_key=api_key)
        return self._client

    @staticmethod
    def _content_hash(payload: Any) -> str:
        raw = json.dumps(payload, sort_keys=True, ensure_ascii=False, default=str)
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()

    def _cache_get(self, operation: str, model: str, payload: Any) -> Any | None:
        key = (operation, model, self._content_hash(payload))
        if key in self._cache:
            self._telemetry["cache_hits"] += 1
            return self._cache[key]
        return None

    def _cache_set(self, operation: str, model: str, payload: Any, value: Any) -> None:
        key = (operation, model, self._content_hash(payload))
        self._cache[key] = value

    def get_usage_telemetry(self) -> dict[str, Any]:
        """Return lightweight runtime telemetry for diagnostics."""
        samples = int(self._telemetry["latency_samples"])
        avg_latency = 0.0
        if samples:
            avg_latency = round(float(self._telemetry["total_latency_ms"]) / samples, 2)
        return {
            "api_calls": int(self._telemetry["api_calls"]),
            "cache_hits": int(self._telemetry["cache_hits"]),
            "fallback_triggers": int(self._telemetry["fallback_triggers"]),
            "last_active_model": str(self._telemetry["last_active_model"]),
            "average_latency_ms": avg_latency,
        }

    # ------------------------------------------------------------------
    # Error / retry helpers
    # ------------------------------------------------------------------
    @staticmethod
    def _status_code(exc: Exception) -> int | None:
        for attr in ("status_code", "code", "status"):
            value = getattr(exc, attr, None)
            if isinstance(value, int):
                return value
            if isinstance(value, str) and value.isdigit():
                return int(value)
        response = getattr(exc, "response", None)
        if response is not None:
            for attr in ("status_code", "status"):
                value = getattr(response, attr, None)
                if isinstance(value, int):
                    return value
        return None

    @classmethod
    def _is_rate_limit_error(cls, exc: Exception) -> bool:
        code = cls._status_code(exc)
        if code == 429:
            return True
        name = exc.__class__.__name__.lower()
        text = str(exc).lower()
        return "ratelimit" in name or "resourceexhausted" in name or "429" in text or "quota" in text

    @classmethod
    def _is_transient_error(cls, exc: Exception) -> bool:
        code = cls._status_code(exc)
        if code in {429, 500, 502, 503, 504}:
            return True
        if cls._is_rate_limit_error(exc):
            return True
        name = exc.__class__.__name__.lower()
        text = str(exc).lower()
        transient_markers = (
            "unavailable",
            "temporar",
            "timeout",
            "deadline",
            "503",
            "500",
            "502",
            "504",
            "connection",
            "reset",
        )
        return any(marker in name or marker in text for marker in transient_markers)

    @classmethod
    def _is_auth_error(cls, exc: Exception) -> bool:
        code = cls._status_code(exc)
        if code in {401, 403}:
            return True
        text = str(exc).lower()
        return "api key" in text and ("invalid" in text or "missing" in text or "unauthorized" in text)

    def _sleep_backoff(self, attempt: int) -> None:
        # Exponential backoff with jitter: 0.5, 1.0, 2.0 (+ jitter)
        base = 0.5 * (2 ** max(0, attempt - 1))
        delay = base + random.uniform(0.0, min(0.5, base))
        time.sleep(min(delay, 5.0))

    def _generate_with_retry(
        self,
        *,
        operation: str,
        contents: str,
        config: types.GenerateContentConfig,
        cache_payload: Any,
        max_retries: int = 3,
    ) -> Any:
        client = self._get_client()
        primary = self._resolved_model()
        fallback = self._resolved_fallback_model()
        models: list[str] = [primary]
        if fallback and fallback != primary:
            models.append(fallback)

        last_error: Exception | None = None
        saw_rate_limit = False

        for model_index, model_name in enumerate(models):
            if model_index > 0:
                self._telemetry["fallback_triggers"] += 1

            cached = self._cache_get(operation, model_name, cache_payload)
            if cached is not None:
                self._telemetry["last_active_model"] = model_name
                return cached

            for attempt in range(1, max_retries + 1):
                started = time.perf_counter()
                try:
                    self._telemetry["api_calls"] += 1
                    response = client.models.generate_content(
                        model=model_name,
                        contents=contents,
                        config=config,
                    )
                    elapsed_ms = (time.perf_counter() - started) * 1000
                    self._telemetry["total_latency_ms"] += elapsed_ms
                    self._telemetry["latency_samples"] += 1
                    self._telemetry["last_active_model"] = model_name
                    self._cache_set(operation, model_name, cache_payload, response)
                    return response
                except Exception as exc:  # noqa: BLE001 - SDK raises varied exceptions
                    elapsed_ms = (time.perf_counter() - started) * 1000
                    self._telemetry["total_latency_ms"] += elapsed_ms
                    self._telemetry["latency_samples"] += 1
                    last_error = exc

                    if self._is_auth_error(exc):
                        raise GeminiConfigError(
                            f"Gemini API key is invalid or unauthorized: {exc}"
                        ) from exc

                    if self._is_rate_limit_error(exc):
                        saw_rate_limit = True
                        if attempt < max_retries:
                            self._sleep_backoff(attempt)
                            continue
                        # Exhausted retries on this model; try fallback model if available.
                        break

                    if self._is_transient_error(exc):
                        if attempt < max_retries:
                            self._sleep_backoff(attempt)
                            continue
                        break

                    raise GeminiAPIError(f"Gemini API call failed: {exc}") from exc

        if saw_rate_limit:
            raise GeminiRateLimitError(
                f"Gemini rate limit/quota exhausted after retries across configured models: {last_error}"
            )
        raise GeminiAPIError(f"Gemini API call failed after retries: {last_error}")

    @staticmethod
    def _response_text(response: Any) -> str:
        text = getattr(response, "text", None)
        if isinstance(text, str) and text.strip():
            return text
        # Defensive fallback for SDK objects that expose candidates/parts.
        try:
            candidates = getattr(response, "candidates", None) or []
            for candidate in candidates:
                content = getattr(candidate, "content", None)
                parts = getattr(content, "parts", None) or []
                pieces: list[str] = []
                for part in parts:
                    part_text = getattr(part, "text", None)
                    if isinstance(part_text, str):
                        pieces.append(part_text)
                if pieces:
                    joined = "".join(pieces).strip()
                    if joined:
                        return joined
        except Exception:
            pass
        raise GeminiAPIError("Gemini returned an empty response.")
        raise GeminiAPIError("Gemini returned an empty response.")

    # ------------------------------------------------------------------
    # Notice extraction
    # ------------------------------------------------------------------
    @staticmethod
    def _build_page_tagged_content(parsed: ParsedNotice) -> str:
        parts: list[str] = [f"NOTICE NAME: {parsed.notice_name}"]
        for page in parsed.pages:
            text = (page.text or "").strip()
            parts.append(f"--- PAGE {page.page_number} ---\n{text}\n--- END PAGE {page.page_number} ---")
        return "\n\n".join(parts)

    @staticmethod
    def _normalize_iso_date(value: str | None) -> str | None:
        if value is None:
            return None
        raw = str(value).strip()
        if not raw:
            return None
        # Already ISO date or datetime
        m = re.match(r"^(\d{4})-(\d{2})-(\d{2})(?:[T\s].*)?$", raw)
        if m:
            y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
            if 1 <= mo <= 12 and 1 <= d <= 31:
                return f"{y:04d}-{mo:02d}-{d:02d}"
        # Common dd/mm/yyyy or dd-mm-yyyy or dd.mm.yyyy
        m = re.match(r"^(\d{1,2})[\/\-.](\d{1,2})[\/\-.](\d{4})$", raw)
        if m:
            d, mo, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
            if 1 <= mo <= 12 and 1 <= d <= 31:
                return f"{y:04d}-{mo:02d}-{d:02d}"
        # If it looks like it contains a year but is not parseable, keep original? No - spec says normalize to ISO or null if malformed.
        # Try a few common textual formats via datetime.
        for fmt in ("%d %b %Y", "%d %B %Y", "%b %d %Y", "%B %d %Y", "%d %b, %Y", "%B %d, %Y", "%d-%b-%Y", "%Y/%m/%d"):
            try:
                from datetime import datetime

                dt = datetime.strptime(raw, fmt)
                return dt.strftime("%Y-%m-%d")
            except Exception:
                continue
        # If clearly not a date, return None; otherwise keep raw only if it at least looks ISO-ish.
        if re.search(r"\d{4}", raw) and re.search(r"\d{1,2}", raw):
            return None
        return None

    def _sanitize_extraction(self, extraction: NoticeExtraction, parsed: ParsedNotice) -> NoticeExtraction:
        data = extraction.model_dump()

        data["notice_id"] = parsed.notice_id
        data["notice_name"] = parsed.notice_name or data.get("notice_name") or ""

        # Normalize urgency
        allowed_urgency = {"low", "medium", "high", "critical"}
        if str(data.get("urgency", "")).lower() not in allowed_urgency:
            data["urgency"] = "medium"
        else:
            data["urgency"] = str(data["urgency"]).lower()

        # Deduplicate required documents (case-insensitive, preserve order)
        seen_docs: set[str] = set()
        clean_docs: list[str] = []
        for doc in data.get("required_documents") or []:
            doc_str = str(doc).strip()
            if not doc_str:
                continue
            key = re.sub(r"\s+", " ", doc_str).strip().lower()
            if key not in seen_docs:
                seen_docs.add(key)
                clean_docs.append(re.sub(r"\s+", " ", doc_str).strip())
        data["required_documents"] = clean_docs

        # Sanitize deadlines
        clean_deadlines: list[dict[str, Any]] = []
        for item in data.get("deadlines") or []:
            if not isinstance(item, dict):
                continue
            item["notice_id"] = parsed.notice_id
            item["notice_name"] = parsed.notice_name
            due = self._normalize_iso_date(item.get("due_date"))
            if due is None:
                # Keep original only if it's non-empty text that couldn't be normalized; spec says coerce or null safely.
                # We'll keep a safe placeholder? Better to null it would break required field; due_date is required.
                # So keep the original stripped value if present, else skip the item.
                original = str(item.get("due_date") or "").strip()
                if not original:
                    continue
                # try to extract an ISO-like date from within
                embedded = re.search(r"(\d{4}-\d{2}-\d{2})", original)
                if embedded:
                    item["due_date"] = embedded.group(1)
                else:
                    # can't normalize confidently; keep original to avoid data loss
                    item["due_date"] = original
            else:
                item["due_date"] = due

            # Normalize deadline urgency
            u = str(item.get("urgency", "medium")).lower()
            item["urgency"] = u if u in allowed_urgency else "medium"

            # Page number sanity
            pn = item.get("page_number")
            if isinstance(pn, int) and pn < 1:
                item["page_number"] = None
            if isinstance(pn, int) and parsed.page_count and pn > parsed.page_count:
                item["page_number"] = parsed.page_count

            # Clean strings
            item["title"] = str(item.get("title") or "Deadline").strip() or "Deadline"
            for k in ("due_time", "venue", "penalty_or_note"):
                if item.get(k) is not None:
                    item[k] = str(item[k]).strip() or None
            clean_deadlines.append(item)
        data["deadlines"] = clean_deadlines

        # Ensure eligibility is a dict
        elig = data.get("eligibility") or {}
        if not isinstance(elig, dict):
            elig = {}
        # Normalize residency filter
        rf = elig.get("residency_filter")
        if rf is not None:
            rf_str = str(rf).strip()
            elig["residency_filter"] = rf_str or None
        # Normalize years to ints
        years: list[int] = []
        for y in (elig.get("years") or []):
            try:
                yi = int(y)
                if 1 <= yi <= 10:
                    years.append(yi)
            except Exception:
                continue
        elig["years"] = sorted(set(years))
        # Normalize departments
        depts: list[str] = []
        seen_depts: set[str] = set()
        for d in (elig.get("departments") or []):
            ds = str(d).strip()
            if not ds:
                continue
            k = ds.lower()
            if k not in seen_depts:
                seen_depts.add(k)
                depts.append(ds)
        elig["departments"] = depts
        # min_cgpa
        cg = elig.get("min_cgpa")
        if cg is not None:
            try:
                cg = float(cg)
                if cg < 0 or cg > 10:
                    cg = None
            except Exception:
                cg = None
            elig["min_cgpa"] = cg
        # extra conditions
        extra: list[str] = []
        for c in (elig.get("extra_conditions") or []):
            cs = str(c).strip()
            if cs:
                extra.append(cs)
        elig["extra_conditions"] = extra
        elig["summary"] = str(elig.get("summary") or "").strip()
        data["eligibility"] = elig

        # Clean list-of-strings fields
        for field in ("key_points", "penalties_and_warnings", "contact_info"):
            cleaned: list[str] = []
            for v in (data.get(field) or []):
                vs = str(v).strip()
                if vs:
                    cleaned.append(vs)
            # dedupe preserving order
            seen: set[str] = set()
            deduped: list[str] = []
            for v in cleaned:
                k = v.lower()
                if k not in seen:
                    seen.add(k)
                    deduped.append(v)
            data[field] = deduped

        data["title"] = str(data.get("title") or parsed.notice_name).strip() or parsed.notice_name
        data["category"] = str(data.get("category") or "general").strip() or "general"
        data["executive_summary"] = str(data.get("executive_summary") or "").strip()

        try:
            return NoticeExtraction.model_validate(data)
        except ValidationError:
            # Last-resort safe extraction
            return NoticeExtraction(
                notice_id=parsed.notice_id,
                notice_name=parsed.notice_name,
                title=data.get("title") or parsed.notice_name,
                category=data.get("category") or "general",
                urgency=data.get("urgency") if data.get("urgency") in allowed_urgency else "medium",
                executive_summary=data.get("executive_summary") or "",
                key_points=[str(x) for x in (data.get("key_points") or []) if str(x).strip()],
                deadlines=[],
                eligibility=EligibilityRule(),
                required_documents=[str(x) for x in (data.get("required_documents") or []) if str(x).strip()],
                penalties_and_warnings=[str(x) for x in (data.get("penalties_and_warnings") or []) if str(x).strip()],
                contact_info=[str(x) for x in (data.get("contact_info") or []) if str(x).strip()],
            )

    def extract_notice_details(self, parsed_notice: ParsedNotice) -> NoticeExtraction:
        """Extract structured notice details from parsed PDF content."""
        page_content = self._build_page_tagged_content(parsed_notice)
        system_prompt = (
            "You are a Forensic Academic Auditor for an Indian college. "
            "Extract structured notice details from the page-tagged notice content. "
            "Return ONLY data that matches the provided schema.\n\n"
            "Rules:\n"
            "1) Normalize every date to strict ISO YYYY-MM-DD when a concrete date is present. "
            "If a date is relative/unclear, do not invent it; leave it null/omit where allowed.\n"
            "2) Tag every deadline with the exact 1-indexed page_number where it appears.\n"
            "3) Hunt for hidden fine-print traps on later pages: late fees, daily fines, condonation rules, "
            "attendance cutoffs, banned devices, On-Duty (OD) restrictions. Capture them in "
            "penalties_and_warnings and in deadline penalty_or_note when relevant.\n"
            "4) Atomize required_documents into clean separate items (split combined items).\n"
            "5) Extract structured eligibility (departments, years, min_cgpa, residency_filter, extra_conditions) "
            "including mutual-exclusivity traps like 'ineligible if availing another waiver/scholarship'.\n"
            "6) Assign urgency accurately: Critical for mandatory exams/heavy penalties/imminent hard cutoffs, "
            "High for important near-term actions, Medium for routine, Low for informational.\n"
            "7) Be precise and factual. Do not hallucinate missing details."
        )

        prompt = (
            f"{system_prompt}\n\n"
            f"NOTICE (page-tagged):\n{page_content}\n\n"
            "Produce the structured extraction JSON."
        )

        cache_payload = {
            "notice_name": parsed_notice.notice_name,
            "file_hash": parsed_notice.file_hash,
            "page_count": parsed_notice.page_count,
            "pages": [
                {"page_number": p.page_number, "text": p.text, "char_count": p.char_count}
                for p in parsed_notice.pages
            ],
        }

        config = types.GenerateContentConfig(
            response_mime_type="application/json",
            response_schema=NoticeExtraction,
            temperature=0.1,
        )

        response = self._generate_with_retry(
            operation="extract_notice_details",
            contents=prompt,
            config=config,
            cache_payload=cache_payload,
        )

        raw = self._response_text(response)
        try:
            parsed_json = json.loads(raw)
        except Exception as exc:
            raise GeminiAPIError(f"Gemini returned invalid JSON for extraction: {exc}") from exc

        try:
            extraction = NoticeExtraction.model_validate(parsed_json)
        except ValidationError as exc:
            # Attempt a lenient repair for common shape issues
            if isinstance(parsed_json, dict):
                parsed_json.setdefault("notice_name", parsed_notice.notice_name)
                parsed_json.setdefault("title", parsed_notice.notice_name)
                try:
                    extraction = NoticeExtraction.model_validate(parsed_json)
                except ValidationError:
                    raise GeminiAPIError(f"Gemini extraction did not match schema: {exc}") from exc
            else:
                raise GeminiAPIError(f"Gemini extraction did not match schema: {exc}") from exc

        return self._sanitize_extraction(extraction, parsed_notice)

    # ------------------------------------------------------------------
    # Eligibility (hybrid neuro-symbolic)
    # ------------------------------------------------------------------
    @staticmethod
    def _norm_text(value: str | None) -> str:
        return re.sub(r"\s+", " ", str(value or "")).strip()

    @classmethod
    def _norm_key(cls, value: str | None) -> str:
        return re.sub(r"[^a-z0-9]+", "", str(value or "").lower())

    @classmethod
    def _dept_aliases(cls, dept: str) -> set[str]:
        raw = cls._norm_text(dept)
        k = cls._norm_key(raw)
        aliases = {k} if k else set()
        if not k:
            return aliases

        # Canonical families
        if k in {"cse", "computerscience", "computerscienceandengineering", "computerscienceengineering"}:
            aliases.update({"cse", "computerscience", "computerscienceandengineering", "computerscienceengineering"})
        if k in {"it", "informationtechnology"}:
            aliases.update({"it", "informationtechnology"})
        if k in {"ece", "electronicsandcommunication", "electronicsandcommunicationengineering"}:
            aliases.update({"ece", "electronicsandcommunication", "electronicsandcommunicationengineering"})
        if k in {"eee", "electricalandelectronics", "electricalandelectronicsengineering"}:
            aliases.update({"eee", "electricalandelectronics", "electricalandelectronicsengineering"})
        if k in {"aids", "aiandds", "aidsaiandds", "artificialintelligenceanddatascience", "artificialintelligenceandds", "aiads"}:
            aliases.update({
                "aids", "aiandds", "artificialintelligenceanddatascience", "aiads", "artificialintelligenceanddatasciencedepartment",
            })
        if k in {"aiml", "aiandml", "artificialintelligenceandmachinelearning"}:
            aliases.update({"aiml", "aiandml", "artificialintelligenceandmachinelearning"})
        if k in {"mech", "mechanical", "mechanicalengineering"}:
            aliases.update({"mech", "mechanical", "mechanicalengineering"})
        if k in {"civil", "civilengineering"}:
            aliases.update({"civil", "civilengineering"})
        if k in {"all", "alldepartments", "alldept", "allbranches", "any", "everyone"}:
            aliases.update({"all", "alldepartments", "alldept", "allbranches", "any", "everyone"})
        return {a for a in aliases if a}

    @classmethod
    def _departments_match(cls, rule_departments: list[str], student_department: str) -> tuple[bool | None, str]:
        if not rule_departments:
            return None, "No department restriction specified"
        student_aliases = cls._dept_aliases(student_department)
        if not student_aliases:
            return None, "Student department not provided; cannot verify department restriction"
        rule_alias_sets = [cls._dept_aliases(d) for d in rule_departments if cls._norm_text(d)]
        # If rule explicitly means ALL
        for raw, aliases in zip(rule_departments, rule_alias_sets):
            if "all" in aliases or "everyone" in aliases or cls._norm_key(raw) in {"all", "alldepartments", "any"}:
                return True, f"Department open to all (student: {student_department})"
        for raw, aliases in zip(rule_departments, rule_alias_sets):
            if student_aliases & aliases:
                return True, f"Department matches ({student_department} matches {raw})"
        return False, f"Department '{student_department}' not in allowed departments: {', '.join(rule_departments)}"

    @staticmethod
    def _years_match(rule_years: list[int], student_year: int | None) -> tuple[bool | None, str]:
        if not rule_years:
            return None, "No year restriction specified"
        if student_year is None:
            return None, f"Student year not provided; notice applies to years {rule_years}"
        if int(student_year) in {int(y) for y in rule_years}:
            return True, f"Year {student_year} is eligible (allowed: {sorted(set(int(y) for y in rule_years))})"
        return False, f"Year {student_year} not in allowed years: {sorted(set(int(y) for y in rule_years))}"

    @staticmethod
    def _cgpa_match(min_cgpa: float | None, student_cgpa: float | None) -> tuple[bool | None, str]:
        if min_cgpa is None:
            return None, "No minimum CGPA specified"
        if student_cgpa is None:
            return None, f"Student CGPA not provided; minimum required is {min_cgpa:.2f}"
        if float(student_cgpa) + 1e-9 >= float(min_cgpa):
            return True, f"CGPA {student_cgpa:.2f} meets minimum {min_cgpa:.2f}"
        gap = float(min_cgpa) - float(student_cgpa)
        return False, f"CGPA {student_cgpa:.2f} is below required {min_cgpa:.2f} (-{gap:.2f})"

    @classmethod
    def _residency_match(cls, residency_filter: str | None, student_residency: str) -> tuple[bool | None, str]:
        rule = cls._norm_key(residency_filter)
        student = cls._norm_key(student_residency)
        if not rule:
            return None, "No residency restriction specified"
        if not student:
            # If rule exists but student didn't specify, can't be sure.
            return None, f"Student residency not provided; notice requires '{residency_filter}'"
        hosteller_tokens = {"hosteller", "hostel", "hostelite", "hostelresident"}
        day_tokens = {"dayscholar", "dayscholer", "daystudent", "nonhosteller", "nonhostel"}
        both_tokens = {"both", "all", "any", "hostelleranddayscholar", "dayscholarandhosteller"}

        def classify(token: str) -> str:
            if token in both_tokens:
                return "both"
            if token in hosteller_tokens or "hostel" in token:
                if "day" in token:
                    return "day"
                return "hostel"
            if token in day_tokens or "day" in token:
                return "day"
            return "other"

        rule_kind = classify(rule)
        student_kind = classify(student)
        if rule_kind == "both":
            return True, f"Residency rule allows both (student: {student_residency})"
        if rule_kind == "other":
            # unknown rule text - let Gemini decide, but don't hard fail
            return None, f"Residency rule '{residency_filter}' needs semantic review for '{student_residency}'"
        if student_kind == "other":
            return None, f"Student residency '{student_residency}' needs confirmation against '{residency_filter}'"
        if rule_kind == student_kind:
            label = "Hosteller" if rule_kind == "hostel" else "Day Scholar"
            return True, f"Residency matches ({label})"
        return False, f"Residency mismatch: notice is for '{residency_filter}', student is '{student_residency}'"

    def _deterministic_eligibility(self, notice: NoticeExtraction, profile: StudentProfile) -> dict[str, Any]:
        rule = notice.eligibility or EligibilityRule()
        checks: list[dict[str, Any]] = []
        hard_fail = False

        def add(name: str, result: tuple[bool | None, str], hard: bool = True) -> None:
            nonlocal hard_fail
            ok, msg = result
            checks.append({"criterion": name, "ok": ok, "message": msg, "hard": hard})
            if hard and ok is False:
                hard_fail = True

        add("department", self._departments_match(rule.departments, profile.department), hard=True)
        add("year", self._years_match(rule.years, profile.year_of_study), hard=True)
        add("cgpa", self._cgpa_match(rule.min_cgpa, profile.cgpa), hard=True)
        add("residency", self._residency_match(rule.residency_filter, profile.residency), hard=True)

        # Extra conditions are semantic; flag for review but do not hard-fail deterministically.
        extra_conditions = [c for c in (rule.extra_conditions or []) if self._norm_text(c)]
        if extra_conditions:
            checks.append({
                "criterion": "extra_conditions",
                "ok": None,
                "message": "Extra conditions require semantic review: " + "; ".join(extra_conditions[:5]),
                "hard": False,
            })

        matched = [c["message"] for c in checks if c["ok"] is True]
        missing = [c["message"] for c in checks if c["ok"] is False]
        warnings = [c["message"] for c in checks if c["ok"] is None]

        if hard_fail:
            status = "not_eligible"
        elif warnings or extra_conditions:
            status = "unknown" if not matched else "maybe"
        elif matched:
            status = "eligible"
        else:
            status = "unknown"

        reason_parts: list[str] = []
        if missing:
            reason_parts.append("Hard criteria not met: " + " | ".join(missing))
        if matched:
            reason_parts.append("Matched: " + " | ".join(matched[:3]))
        if warnings:
            reason_parts.append("Needs review: " + " | ".join(warnings[:2]))
        reason = " ".join(reason_parts).strip() or "Eligibility could not be determined from the available information."

        return {
            "status": status,
            "reason": reason,
            "matched_criteria": matched,
            "missing_or_warning_criteria": missing + warnings,
            "hard_fail": hard_fail,
            "checks": checks,
        }

    def _gemini_eligibility_audit(
        self,
        notices: list[NoticeExtraction],
        profile: StudentProfile,
        deterministic: list[dict[str, Any]],
    ) -> list[dict[str, Any]] | None:
        """Ask Gemini to refine eligibility with semantic checks. Returns raw dicts or None on failure."""
        payload = {
            "profile": profile.model_dump(mode="json"),
            "notices": [n.model_dump(mode="json") for n in notices],
            "deterministic_findings": deterministic,
        }

        system_prompt = (
            "You are an eligibility auditor for Indian college notices. "
            "You are given a student profile, notice extractions, and deterministic pre-check findings. "
            "Return a JSON array of eligibility results, one per notice, in the same order.\n\n"
            "Rules:\n"
            "1) STRICTLY RESPECT deterministic hard disqualifications (CGPA shortfall, year mismatch, department mismatch, residency mismatch). "
            "If deterministic says a hard criterion failed, status MUST be 'not_eligible' unless the notice text explicitly overrides it.\n"
            "2) Use semantic reasoning for extra_conditions (mutual-exclusivity traps like 'ineligible if availing another waiver/scholarship', "
            "condonation exceptions, document-readiness caveats).\n"
            "3) Status must be one of: eligible, not_eligible, maybe, unknown.\n"
            "4) Provide a clear reason, matched_criteria, and missing_or_warning_criteria.\n"
            "5) Do not invent student facts. If information is missing, mark as maybe/unknown with an explicit warning.\n"
            "6) Keep reasons concise and evidence-based."
        )

        prompt = system_prompt + "\n\nINPUT JSON:\n" + json.dumps(payload, ensure_ascii=False)

        # google-genai accepts a JSON schema dict for structured output.
        list_schema = {
            "type": "array",
            "items": EligibilityMatch.model_json_schema(),
        }

        config = types.GenerateContentConfig(
            response_mime_type="application/json",
            response_schema=list_schema,
            temperature=0.1,
        )

        try:
            response = self._generate_with_retry(
                operation="evaluate_student_eligibility",
                contents=prompt,
                config=config,
                cache_payload=payload,
            )
            raw = self._response_text(response)
            parsed = json.loads(raw)
            if isinstance(parsed, list):
                return parsed
            # Sometimes models wrap in an object
            if isinstance(parsed, dict):
                for key in ("results", "items", "matches", "eligibility"):
                    if isinstance(parsed.get(key), list):
                        return parsed[key]
            return None
        except GeminiRateLimitError:
            return None
        except GeminiAPIError:
            return None
        except GeminiConfigError:
            raise
        except Exception:
            return None

    def _merge_eligibility_result(
        self,
        notice: NoticeExtraction,
        det: dict[str, Any],
        llm: dict[str, Any] | None,
    ) -> EligibilityMatch:
        # Start from deterministic
        status = det["status"]
        reason = det["reason"]
        matched = list(det["matched_criteria"])
        missing = list(det["missing_or_warning_criteria"])

        if llm and isinstance(llm, dict):
            llm_status = str(llm.get("status") or "").strip().lower()
            allowed = {"eligible", "not_eligible", "maybe", "unknown"}
            llm_reason = str(llm.get("reason") or "").strip()
            llm_matched = [str(x).strip() for x in (llm.get("matched_criteria") or []) if str(x).strip()]
            llm_missing = [str(x).strip() for x in (llm.get("missing_or_warning_criteria") or []) if str(x).strip()]

            # Respect hard deterministic failures.
            if det["hard_fail"]:
                status = "not_eligible"
                # Merge in any useful semantic warnings from LLM but do not override status.
                for item in llm_missing:
                    if item not in missing:
                        missing.append(item)
                for item in llm_matched:
                    # don't promote matched if hard fail; keep as context
                    pass
                if llm_reason:
                    # Keep deterministic reason first; append semantic note if it adds value.
                    if llm_reason.lower() not in reason.lower():
                        reason = reason + " Semantic note: " + llm_reason
            else:
                if llm_status in allowed:
                    status = llm_status
                if llm_reason:
                    reason = llm_reason
                if llm_matched:
                    matched = llm_matched
                if llm_missing:
                    missing = llm_missing

        # Final safety: if deterministic hard fail, force not_eligible.
        if det["hard_fail"]:
            status = "not_eligible"

        return EligibilityMatch(
            notice_id=notice.notice_id,
            notice_name=notice.notice_name,
            status=status,  # type: ignore[arg-type]
            reason=reason,
            matched_criteria=matched,
            missing_or_warning_criteria=missing,
        )

    def evaluate_student_eligibility(
        self,
        notice: NoticeExtraction | list[NoticeExtraction],
        profile: StudentProfile,
    ) -> EligibilityMatch | list[EligibilityMatch]:
        """Evaluate whether a student profile matches a notice's eligibility rules."""
        # Support both single-notice (stub contract) and batch (spec) calls.
        if isinstance(notice, list):
            notices = notice
            return_list = True
        else:
            notices = [notice]
            return_list = False

        if not notices:
            return [] if return_list else EligibilityMatch(notice_name="", status="unknown", reason="No notice provided.")

        deterministic = [self._deterministic_eligibility(n, profile) for n in notices]

        # If all are hard fails or there are no extra conditions to reason about, we can skip LLM.
        needs_llm = any((not d["hard_fail"]) and (d["status"] in {"maybe", "unknown"}) for d in deterministic)
        # Also use LLM when there are extra conditions and no hard fail, to catch semantic traps.
        if not needs_llm:
            for n, d in zip(notices, deterministic):
                extra = (n.eligibility.extra_conditions or []) if n.eligibility else []
                if extra and not d["hard_fail"]:
                    needs_llm = True
                    break

        llm_results: list[dict[str, Any]] | None = None
        if needs_llm:
            try:
                llm_results = self._gemini_eligibility_audit(notices, profile, deterministic)
            except GeminiConfigError:
                raise
            except Exception:
                llm_results = None

        results: list[EligibilityMatch] = []
        for idx, (n, det) in enumerate(zip(notices, deterministic)):
            llm = None
            if llm_results and idx < len(llm_results) and isinstance(llm_results[idx], dict):
                llm = llm_results[idx]
            results.append(self._merge_eligibility_result(n, det, llm))

        return results if return_list else results[0]


    # ------------------------------------------------------------------
    # Checklist generation
    # ------------------------------------------------------------------
    def _deterministic_eligibility_for_notice(self, notice: NoticeExtraction, profile: StudentProfile | None) -> EligibilityMatch | None:
        if profile is None:
            return None
        det = self._deterministic_eligibility(notice, profile)
        return self._merge_eligibility_result(notice, det, None)

    def generate_action_checklist(
        self,
        notice: NoticeExtraction | list[NoticeExtraction],
        profile: StudentProfile | None = None,
    ) -> list[ChecklistItem]:
        """Generate a personalized action checklist for a notice."""
        if isinstance(notice, list):
            notices = notice
        else:
            notices = [notice]

        if not notices:
            return []

        # Eligibility-aware filtering: skip clearly not-eligible notices when profile is provided.
        eligible_notices: list[NoticeExtraction] = []
        skipped: list[str] = []
        for n in notices:
            if profile is None:
                eligible_notices.append(n)
                continue
            det = self._deterministic_eligibility(n, profile)
            if det["hard_fail"]:
                skipped.append(n.notice_name)
                continue
            eligible_notices.append(n)

        # If everything was skipped, return a single informative item.
        if not eligible_notices:
            return [
                ChecklistItem(
                    notice_name=skipped[0] if len(skipped) == 1 else "Multiple notices",
                    task="No action required: you are not eligible for the provided notice(s) based on your profile.",
                    priority="low",
                    due_date=None,
                    estimated_minutes=5,
                    required_docs=[],
                    completed=False,
                )
            ]

        # Build a compact, structured payload for Gemini.
        notice_payload = []
        for n in eligible_notices:
            notice_payload.append({
                "notice_id": n.notice_id,
                "notice_name": n.notice_name,
                "title": n.title,
                "category": n.category,
                "urgency": n.urgency,
                "deadlines": [d.model_dump(mode="json") for d in n.deadlines],
                "required_documents": n.required_documents,
                "penalties_and_warnings": n.penalties_and_warnings,
                "eligibility": n.eligibility.model_dump(mode="json"),
                "key_points": n.key_points,
            })

        cache_payload = {
            "notices": notice_payload,
            "profile": profile.model_dump(mode="json") if profile else None,
            "skipped": skipped,
        }

        system_prompt = (
            "You are an academic action-planning assistant. Create a concise, deduplicated, "
            "priority-ordered checklist tailored to the student's profile.\n\n"
            "Rules:\n"
            "1) Do NOT create tasks for notices the student is clearly ineligible for (those are already filtered out).\n"
            "2) Break complex requirements into concrete, verb-led micro-tasks (e.g., 'Collect signed bonafide certificate from admin office').\n"
            "3) Assign realistic estimated_minutes (5-90). Include due_date (ISO YYYY-MM-DD) when a relevant deadline exists.\n"
            "4) Attach exact required_docs for each task when relevant.\n"
            "5) Deduplicate shared prep tasks (e.g., photocopies/ID card) across notices when possible; mention combined purpose in the task.\n"
            "6) Sort by priority (critical, high, medium, low) then earliest due_date.\n"
            "7) Keep tasks practical and specific. No generic fluff."
        )
        prompt = system_prompt + "\n\nINPUT JSON:\n" + json.dumps(cache_payload, ensure_ascii=False)

        list_schema = {"type": "array", "items": ChecklistItem.model_json_schema()}
        config = types.GenerateContentConfig(
            response_mime_type="application/json",
            response_schema=list_schema,
            temperature=0.2,
        )

        try:
            response = self._generate_with_retry(
                operation="generate_action_checklist",
                contents=prompt,
                config=config,
                cache_payload=cache_payload,
            )
            raw = self._response_text(response)
            parsed = json.loads(raw)
            items_raw: list[Any]
            if isinstance(parsed, list):
                items_raw = parsed
            elif isinstance(parsed, dict):
                items_raw = next((v for v in parsed.values() if isinstance(v, list)), [])
            else:
                items_raw = []

            items: list[ChecklistItem] = []
            seen: set[str] = set()
            for idx, item in enumerate(items_raw):
                if not isinstance(item, dict):
                    continue
                item.setdefault("notice_name", eligible_notices[0].notice_name if len(eligible_notices) == 1 else "Multiple notices")
                # normalize priority
                pr = str(item.get("priority") or "medium").lower()
                if pr not in {"low", "medium", "high", "critical"}:
                    pr = "medium"
                item["priority"] = pr
                # normalize due date
                if item.get("due_date"):
                    norm = self._normalize_iso_date(str(item["due_date"]))
                    item["due_date"] = norm or str(item["due_date"]).strip() or None
                # estimated minutes
                em = item.get("estimated_minutes")
                if em is not None:
                    try:
                        em = int(em)
                        if em < 0:
                            em = None
                        elif em > 240:
                            em = 240
                    except Exception:
                        em = None
                    item["estimated_minutes"] = em
                # required docs clean
                docs = []
                for d in (item.get("required_docs") or []):
                    ds = str(d).strip()
                    if ds:
                        docs.append(ds)
                item["required_docs"] = docs
                task = str(item.get("task") or "").strip()
                if not task:
                    continue
                dedupe_key = (task.lower(), str(item.get("due_date") or ""), str(item.get("notice_name") or "").lower())
                if dedupe_key in seen:
                    continue
                seen.add(dedupe_key)
                try:
                    items.append(ChecklistItem.model_validate(item))
                except ValidationError:
                    continue

            if items:
                # Sort by priority then due date
                prio_order = {"critical": 0, "high": 1, "medium": 2, "low": 3}
                items.sort(key=lambda x: (prio_order.get(x.priority, 2), x.due_date or "9999-12-31", x.task.lower()))
                return items
            # fall through to deterministic fallback
        except GeminiConfigError:
            raise
        except Exception:
            # fall back to deterministic checklist
            pass

        return self._fallback_checklist(eligible_notices, profile)

    def _fallback_checklist(self, notices: list[NoticeExtraction], profile: StudentProfile | None) -> list[ChecklistItem]:
        items: list[ChecklistItem] = []
        seen: set[str] = set()
        for n in notices:
            # Add deadline-driven tasks
            for d in n.deadlines:
                task = f"Complete '{d.title}' for {n.notice_name}"
                if d.venue:
                    task += f" (venue: {d.venue})"
                key = task.lower()
                if key in seen:
                    continue
                seen.add(key)
                prio = d.urgency if d.urgency in {"low", "medium", "high", "critical"} else n.urgency
                items.append(ChecklistItem(
                    notice_id=n.notice_id,
                    notice_name=n.notice_name,
                    task=task,
                    priority=prio,  # type: ignore[arg-type]
                    due_date=d.due_date,
                    estimated_minutes=30,
                    required_docs=list(n.required_documents),
                    completed=False,
                ))
            # Add required-doc tasks
            if n.required_documents:
                task = f"Gather required documents for {n.notice_name}: {', '.join(n.required_documents[:5])}"
                key = task.lower()
                if key not in seen:
                    seen.add(key)
                    due = n.deadlines[0].due_date if n.deadlines else None
                    items.append(ChecklistItem(
                        notice_id=n.notice_id,
                        notice_name=n.notice_name,
                        task=task,
                        priority=n.urgency if n.urgency in {"low", "medium", "high", "critical"} else "medium",
                        due_date=due,
                        estimated_minutes=20,
                        required_docs=list(n.required_documents),
                        completed=False,
                    ))
            # If no deadlines/docs, add a review task
            if not n.deadlines and not n.required_documents:
                task = f"Review notice '{n.title or n.notice_name}' and note any action required"
                key = task.lower()
                if key not in seen:
                    seen.add(key)
                    items.append(ChecklistItem(
                        notice_id=n.notice_id,
                        notice_name=n.notice_name,
                        task=task,
                        priority=n.urgency if n.urgency in {"low", "medium", "high", "critical"} else "medium",
                        due_date=None,
                        estimated_minutes=10,
                        required_docs=[],
                        completed=False,
                    ))
        prio_order = {"critical": 0, "high": 1, "medium": 2, "low": 3}
        items.sort(key=lambda x: (prio_order.get(x.priority, 2), x.due_date or "9999-12-31"))
        return items

    # ------------------------------------------------------------------
    # WhatsApp digest
    # ------------------------------------------------------------------
    def generate_whatsapp_digest(
        self,
        notices: list[NoticeExtraction],
        conflicts: list[ConflictAlert] | None = None,
        *,
        checklist: list[ChecklistItem] | None = None,
        tone: str = "cr_pro",
    ) -> str:
        """Generate a short WhatsApp-friendly digest for notices."""
        notices = notices or []
        conflicts = conflicts or []
        checklist = checklist or []

        tone_norm = (tone or "cr_pro").strip().lower()
        if tone_norm not in {"cr_pro", "formal", "casual"}:
            tone_norm = "cr_pro"

        if not notices and not conflicts:
            return "*ArikkAI Notice Digest*\nNo notices available to summarize."

        # Build compact payload
        notice_payload = []
        for n in notices:
            notice_payload.append({
                "notice_name": n.notice_name,
                "title": n.title,
                "category": n.category,
                "urgency": n.urgency,
                "executive_summary": n.executive_summary,
                "deadlines": [d.model_dump(mode="json") for d in n.deadlines],
                "required_documents": n.required_documents,
                "penalties_and_warnings": n.penalties_and_warnings,
                "key_points": n.key_points[:5],
            })
        conflict_payload = [c.model_dump(mode="json") for c in conflicts]
        checklist_payload = [c.model_dump(mode="json") for c in checklist[:10]]

        cache_payload = {
            "notices": notice_payload,
            "conflicts": conflict_payload,
            "checklist": checklist_payload,
            "tone": tone_norm,
        }

        tone_instruction = {
            "cr_pro": "Tone: crisp CR/class-rep broadcast, professional but direct.",
            "formal": "Tone: formal college notice summary.",
            "casual": "Tone: friendly but clear student group message.",
        }[tone_norm]

        system_prompt = (
            "You draft a WhatsApp-ready class group message summarizing college notices. "
            "Use native WhatsApp formatting only (*bold*, _italic_, bullet points with - or •). "
            "Do NOT use Markdown headers (#), tables, or code fences.\n\n"
            f"{tone_instruction}\n\n"
            "Structure (keep it punchy, readable in under 15 seconds):\n"
            "1) *Header* with number of notices analyzed.\n"
            "2) *RED-ALERT CONFLICTS* (if any) - list clashes/contradictions first with clear action.\n"
            "3) *KEY DEADLINES* - chronological, include date/time/venue/late-fee warning when present.\n"
            "4) *DOCUMENTS TO KEEP READY* - deduplicated master list.\n"
            "5) *HIDDEN FINE PRINT* - 1-2 sneaky rules students usually miss (penalties/OD/condonation/device bans etc.).\n"
            "End with a short 'Source: ArikkAI' line. Keep total message compact."
        )
        prompt = system_prompt + "\n\nINPUT JSON:\n" + json.dumps(cache_payload, ensure_ascii=False)

        config = types.GenerateContentConfig(
            response_mime_type="text/plain",
            temperature=0.4,
        )

        try:
            response = self._generate_with_retry(
                operation="generate_whatsapp_digest",
                contents=prompt,
                config=config,
                cache_payload=cache_payload,
            )
            text = self._response_text(response).strip()
            # Sanitize: remove markdown fences if model added them
            text = re.sub(r"^```[a-zA-Z]*\s*", "", text)
            text = re.sub(r"\s*```$", "", text)
            return text.strip()
        except GeminiConfigError:
            raise
        except (GeminiRateLimitError, GeminiAPIError):
            # Graceful fallback digest so UI can still show something useful.
            return self._fallback_whatsapp_digest(notices, conflicts, checklist)

    @staticmethod
    def _fallback_whatsapp_digest(
        notices: list[NoticeExtraction],
        conflicts: list[ConflictAlert],
        checklist: list[ChecklistItem],
    ) -> str:
        lines: list[str] = [f"*ArikkAI Notice Digest* ({len(notices)} notice{'s' if len(notices) != 1 else ''})", ""]
        if conflicts:
            lines.append("*RED-ALERT CONFLICTS*")
            for c in conflicts[:5]:
                lines.append(f"- *{c.title}*: {c.description}")
            lines.append("")
        # Deadlines
        deadlines: list[tuple[str, str, str, str]] = []
        for n in notices:
            for d in n.deadlines:
                when = d.due_date + (f" {d.due_time}" if d.due_time else "")
                extra = f" @ {d.venue}" if d.venue else ""
                note = f" ({d.penalty_or_note})" if d.penalty_or_note else ""
                deadlines.append((d.due_date or "9999-12-31", n.notice_name, d.title, f"{when}{extra}{note}"))
        deadlines.sort(key=lambda x: x[0])
        if deadlines:
            lines.append("*KEY DEADLINES*")
            for _, nname, title, detail in deadlines[:8]:
                lines.append(f"- {title} ({nname}): {detail}")
            lines.append("")
        # Docs
        docs: list[str] = []
        seen: set[str] = set()
        for n in notices:
            for doc in n.required_documents:
                k = doc.lower().strip()
                if k and k not in seen:
                    seen.add(k)
                    docs.append(doc)
        if docs:
            lines.append("*DOCUMENTS TO KEEP READY*")
            for doc in docs[:10]:
                lines.append(f"- {doc}")
            lines.append("")
        # Fine print
        warnings: list[str] = []
        for n in notices:
            for w in n.penalties_and_warnings[:2]:
                warnings.append(w)
        if warnings:
            lines.append("*HIDDEN FINE PRINT*")
            for w in warnings[:3]:
                lines.append(f"- {w}")
            lines.append("")
        lines.append("_Source: ArikkAI_")
        return "\n".join(lines).strip()

    # ------------------------------------------------------------------
    # Health check
    # ------------------------------------------------------------------
    def health_check(self) -> dict[str, str]:
        """Verify Gemini configuration/connectivity and return status details."""
        started = time.perf_counter()
        try:
            api_key = self._resolved_api_key()
        except GeminiConfigError as exc:
            return {"ok": "false", "message": str(exc), "model": self._resolved_model(), "latency_ms": "0"}

        model = self._resolved_model()
        try:
            client = self._get_client()
            config = types.GenerateContentConfig(
                temperature=0.0,
                max_output_tokens=8,
            )
            self._telemetry["api_calls"] += 1
            resp = client.models.generate_content(
                model=model,
                contents="Reply with exactly: OK",
                config=config,
            )
            latency_ms = int((time.perf_counter() - started) * 1000)
            self._telemetry["total_latency_ms"] += latency_ms
            self._telemetry["latency_samples"] += 1
            self._telemetry["last_active_model"] = model
            text = (getattr(resp, "text", None) or "").strip()
            if not text:
                # Still consider it connected if we got a response object
                text = "OK"
            return {
                "ok": "true",
                "message": f"Connected to {model} ({latency_ms}ms)",
                "model": model,
                "latency_ms": str(latency_ms),
            }
        except Exception as exc:  # noqa: BLE001
            latency_ms = int((time.perf_counter() - started) * 1000)
            if self._is_auth_error(exc):
                return {
                    "ok": "false",
                    "message": f"Invalid or unauthorized GEMINI_API_KEY: {exc}",
                    "model": model,
                    "latency_ms": str(latency_ms),
                }
            if self._is_rate_limit_error(exc):
                return {
                    "ok": "false",
                    "message": f"Gemini rate limit/quota issue: {exc}",
                    "model": model,
                    "latency_ms": str(latency_ms),
                }
            return {
                "ok": "false",
                "message": f"Gemini connectivity check failed: {exc}",
                "model": model,
                "latency_ms": str(latency_ms),
            }
