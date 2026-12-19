"""PDF parsing utilities for extracting page-level notice text."""

from __future__ import annotations

from pathlib import Path

from src.models import ParsedNotice


def parse_pdf_bytes(pdf_bytes: bytes, notice_name: str) -> ParsedNotice:
    """Parse PDF bytes into a ParsedNotice with page chunks.

    Args:
        pdf_bytes: Raw PDF file bytes.
        notice_name: Display name for the notice (e.g., uploaded filename).

    Returns:
        Parsed notice containing metadata and extracted page chunks.

    Raises:
        PDFParseError: If the bytes are not a readable PDF or contain no extractable text.
    """
    raise NotImplementedError


def parse_pdf_file(file_path: str | Path, notice_name: str | None = None) -> ParsedNotice:
    """Parse a PDF file from disk into a ParsedNotice.

    Args:
        file_path: Path to the PDF file.
        notice_name: Optional display name; defaults to the file's name.

    Returns:
        Parsed notice containing metadata and extracted page chunks.

    Raises:
        FileNotFoundError: If the PDF path does not exist.
        PDFParseError: If the file is not a readable PDF or contains no extractable text.
    """
    raise NotImplementedError


def parse_multiple_pdfs(files: list[tuple[str, bytes]]) -> list[ParsedNotice]:
    """Parse multiple uploaded PDFs.

    Args:
        files: Sequence of (notice_name, pdf_bytes) items.

    Returns:
        Parsed notices in input order.

    Raises:
        PDFParseError: If any PDF cannot be parsed.
    """
    raise NotImplementedError
