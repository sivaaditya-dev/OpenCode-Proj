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
