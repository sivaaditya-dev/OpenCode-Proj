"""PDF parsing utilities for extracting page-level notice text."""

from __future__ import annotations

from src.models import PageChunk


def extract_page_chunks(pdf_path: str, source_name: str | None = None) -> list[PageChunk]:
    """Extract text from a PDF as page-level chunks.

    Args:
        pdf_path: Path to the PDF file.
        source_name: Display name for the notice; defaults to the PDF filename.

    Returns:
        PageChunk entries in page order. Empty pages may be skipped.

    Raises:
        FileNotFoundError: If the PDF path does not exist.
        ValueError: If the file is not a readable PDF or contains no extractable text.
    """
    raise NotImplementedError
