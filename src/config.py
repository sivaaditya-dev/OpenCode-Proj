"""Application configuration loaded from environment/.env."""

from __future__ import annotations

import os
from dataclasses import dataclass

from dotenv import load_dotenv


class ConfigError(ValueError):
    """Raised when required configuration is missing or invalid."""


@dataclass(frozen=True)
class Settings:
    """Runtime settings for the ArikkAI app."""

    gemini_api_key: str
    gemini_model: str = "gemini-2.5-flash"


def load_settings(*, require_api_key: bool = True) -> Settings:
    """Load settings from the environment (and local .env if present).

    Args:
        require_api_key: When True, require GEMINI_API_KEY to be set.

    Returns:
        Validated application settings.

    Raises:
        ConfigError: If GEMINI_API_KEY is missing when require_api_key is True.
    """
    load_dotenv()

    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    model = os.getenv("GEMINI_MODEL", "gemini-2.5-flash").strip() or "gemini-2.5-flash"

    if require_api_key and not api_key:
        raise ConfigError(
            "GEMINI_API_KEY is not set. Add it to your .env file (see .env.example)."
        )

    return Settings(gemini_api_key=api_key, gemini_model=model)
