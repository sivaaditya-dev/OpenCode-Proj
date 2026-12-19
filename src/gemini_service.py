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
