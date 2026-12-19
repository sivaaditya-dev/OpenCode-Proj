"""Application configuration loaded from environment/.env."""

from __future__ import annotations

import os
from dataclasses import dataclass
from functools import lru_cache

from dotenv import load_dotenv


class ArikkAIError(Exception):
    """Base exception for ArikkAI application errors."""


class GeminiConfigError(ArikkAIError, ValueError):
    """Raised when Gemini configuration is missing or invalid."""


class GeminiRateLimitError(ArikkAIError):
    """Raised when Gemini rate limits are exceeded."""


class GeminiAPIError(ArikkAIError):
    """Raised when a Gemini API call fails."""


class PDFParseError(ArikkAIError, ValueError):
    """Raised when a PDF cannot be parsed or has no usable text."""


class ConfigError(GeminiConfigError):
    """Backward-compatible alias for configuration errors."""


@dataclass(frozen=True)
class Settings:
    """Runtime settings for the ArikkAI app."""

    gemini_api_key: str
    gemini_model: str = "gemini-helium"
    gemini_fallback_model: str = "gemini-3.5-flash-lite"
    arikkai_db_path: str = "arikkai.db"


def validate_api_key(api_key: str | None = None) -> str:
    """Validate and return a Gemini API key.

    Args:
        api_key: Explicit API key. When omitted, reads GEMINI_API_KEY from the environment.

    Returns:
        The validated API key.

    Raises:
        GeminiConfigError: If the API key is missing.
    """
    key = (api_key if api_key is not None else os.getenv("GEMINI_API_KEY", "")).strip()
    if not key:
        raise GeminiConfigError(
            "GEMINI_API_KEY is not set. Add it to your .env file (see .env.example)."
        )
    return key


@lru_cache(maxsize=1)
def get_settings(*, require_api_key: bool = True) -> Settings:
    """Load and cache settings from the environment (and local .env if present).

    Args:
        require_api_key: When True, require GEMINI_API_KEY to be set.

    Returns:
        Validated application settings.

    Raises:
        GeminiConfigError: If GEMINI_API_KEY is missing when require_api_key is True.
    """
    load_dotenv()

    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if require_api_key:
        api_key = validate_api_key(api_key)

    gemini_model = os.getenv("GEMINI_MODEL", "gemini-helium").strip() or "gemini-helium"
    fallback_model = (
        os.getenv("GEMINI_FALLBACK_MODEL", "gemini-3.5-flash-lite").strip()
        or "gemini-3.5-flash-lite"
    )
    db_path = os.getenv("ARIKKAI_DB_PATH", "arikkai.db").strip() or "arikkai.db"

    return Settings(
        gemini_api_key=api_key,
        gemini_model=gemini_model,
        gemini_fallback_model=fallback_model,
        arikkai_db_path=db_path,
    )


def load_settings(*, require_api_key: bool = True) -> Settings:
    """Backward-compatible wrapper around get_settings()."""
    return get_settings(require_api_key=require_api_key)
