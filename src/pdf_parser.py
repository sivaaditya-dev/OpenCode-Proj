"""Forensic-grade PDF parsing utilities for college notice ingestion."""

from __future__ import annotations

import hashlib
import re
from io import BytesIO
from pathlib import Path
from typing import Any

from pypdf import PdfReader
from pypdf.errors import PdfReadError

from src.config import PDFParseError
from src.models import PageChunk, ParsedNotice

_NULL_BYTE_RE = re.compile(r"\x00+")
_MULTI_SPACE_RE = re.compile(r"[ \t]+")
_MULTI_NL_RE = re.compile(r"\n{3,}")
_BROKEN_WRAP_RE = re.compile(r"(?<![\.\:\;\!\?])\n(?=[a-z0-9\(\[])")


def _clean_notice_id(name: str) -> str:
    stem = Path(name).stem.lower().strip()
    cleaned = re.sub(r"[^a-z0-9]+", "-", stem).strip("-")
    return cleaned or "notice"


def _normalize_text(text: str) -> str:
    """Normalize extracted PDF text while preserving table/bullet readability."""
    if not text:
        return ""
    text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\x0c", "\n")
    text = _NULL_BYTE_RE.sub("", text)
    # Join broken line wraps but keep bullet/numbered/table-like lines intact.
    lines = [ln.rstrip() for ln in text.split("\n")]
    merged: list[str] = []
    buffer = ""
    bullet_re = re.compile(r"^\s*(?:[-*•●▪◦]|(?:\(?\d{1,3}[\).])|(?:[A-Za-z][\).]))\s+")
    tableish_re = re.compile(r"(?:\s{2,}|\t|\||:)\S")
    for raw in lines:
        line = raw.strip()
        if not line:
            if buffer:
                merged.append(buffer.strip())
                buffer = ""
            if merged and merged[-1] != "":
                merged.append("")
            continue
        if bullet_re.match(raw) or tableish_re.search(raw) or line.endswith(":"):
            if buffer:
                merged.append(buffer.strip())
                buffer = ""
            merged.append(_MULTI_SPACE_RE.sub(" ", raw).strip())
            continue
        if not buffer:
            buffer = line
        else:
            # Preserve hard breaks after sentence punctuation; otherwise unwrap.
            if buffer.endswith((".", "!", "?", ";")):
                merged.append(buffer.strip())
                buffer = line
            else:
                buffer = f"{buffer} {line}"
    if buffer:
        merged.append(buffer.strip())

    out = "\n".join(merged)
    out = _BROKEN_WRAP_RE.sub(" ", out)
    out = re.sub(r"[ \t]+\n", "\n", out)
    out = re.sub(r"\n[ \t]+", "\n", out)
    out = _MULTI_NL_RE.sub("\n\n", out)
    # Collapse repeated spaces inside lines but keep intentional column gaps a bit.
    out = "\n".join(
        (re.sub(r"[ \t]{3,}", "  ", ln).rstrip() if ln.strip() else "")
        for ln in out.split("\n")
    )
    return out.strip()


def _line_key(line: str) -> str:
    # Ignore page numbers in repeated footer/header detection.
    s = line.strip().lower()
    s = re.sub(r"page\s*\d+\s*(of|/)\s*\d+", "page <n>", s)
    s = re.sub(r"\b\d+\s*(of|/)\s*\d+\b", "<n>", s)
    s = re.sub(r"\bpage\s*\d+\b", "page <n>", s)
    s = re.sub(r"\s+", " ", s).strip(" -|:_")
    return s


def _detect_repeated_edge_lines(page_texts: list[str], *, edge: str, max_lines: int = 3) -> set[str]:
    """Detect repeated header/footer lines across multi-page documents."""
    if len(page_texts) < 2:
        return set()
    counts: dict[str, int] = {}
    totals = len(page_texts)
    for text in page_texts:
        lines = [ln.strip() for ln in text.split("\n") if ln.strip()]
        if not lines:
            continue
        sample = lines[:max_lines] if edge == "header" else lines[-max_lines:]
        seen: set[str] = set()
        for ln in sample:
            key = _line_key(ln)
            if len(key) < 4:
                continue
            seen.add(key)
        for key in seen:
            counts[key] = counts.get(key, 0) + 1
    threshold = max(2, totals - 1) if totals > 2 else 2
    return {k for k, v in counts.items() if v >= threshold}


def _strip_repeated_edges(text: str, header_keys: set[str], footer_keys: set[str]) -> str:
    if not text or (not header_keys and not footer_keys):
        return text
    lines = text.split("\n")
    # Remove leading header noise.
    start = 0
    removed_header = 0
    while start < len(lines) and removed_header < 4:
        if not lines[start].strip():
            start += 1
            continue
        if _line_key(lines[start]) in header_keys:
            start += 1
            removed_header += 1
            continue
        break
    # Remove trailing footer noise.
    end = len(lines)
    removed_footer = 0
    while end > start and removed_footer < 4:
        idx = end - 1
        if not lines[idx].strip():
            end -= 1
            continue
        if _line_key(lines[idx]) in footer_keys:
            end -= 1
            removed_footer += 1
            continue
        break
    return "\n".join(lines[start:end]).strip()


def _extract_page_text(page: Any) -> tuple[str, bool]:
    """Return (text, used_layout_mode)."""
    # Prefer layout-aware extraction for tables/timetables.
    try:
        text = page.extract_text(extraction_mode="layout") or ""
        if text.strip():
            return text, True
    except TypeError:
        # Older pypdf without extraction_mode.
        pass
    except Exception:
        # Fall back to standard extraction.
        pass
    try:
        text = page.extract_text() or ""
    except Exception as exc:
        # Per-page extraction failure should not kill whole document.
        return "", False
    return text, False


def _word_count(text: str) -> int:
    return len(re.findall(r"\S+", text))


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
    if not pdf_bytes:
        raise PDFParseError(f"'{notice_name}' is empty. Please upload a valid PDF notice.")

    name = notice_name.strip() or "notice.pdf"
    file_hash = hashlib.sha256(pdf_bytes).hexdigest()
    notice_id_clean = _clean_notice_id(name)

    try:
        reader = PdfReader(BytesIO(pdf_bytes))
    except PdfReadError as exc:
        raise PDFParseError(f"'{name}' is not a readable PDF: {exc}") from exc
    except Exception as exc:
        raise PDFParseError(f"'{name}' could not be opened as a PDF: {exc}") from exc

    if getattr(reader, "is_encrypted", False):
        try:
            decrypted = reader.decrypt("")
        except Exception as exc:
            raise PDFParseError(
                f"'{name}' is password-protected/encrypted. Please upload an unlocked PDF."
            ) from exc
        if not decrypted:
            raise PDFParseError(
                f"'{name}' is password-protected/encrypted. Please upload an unlocked PDF."
            )

    try:
        total_pages = len(reader.pages)
    except Exception as exc:
        raise PDFParseError(f"'{name}' appears corrupted and could not be read.") from exc

    if total_pages == 0:
        raise PDFParseError(f"'{name}' has no pages.")

    raw_pages: list[str] = []
    for i, page in enumerate(reader.pages, start=1):
        raw_text, _ = _extract_page_text(page)
        raw_pages.append(_normalize_text(raw_text))

    header_keys = _detect_repeated_edge_lines(raw_pages, edge="header") if len(raw_pages) >= 2 else set()
    footer_keys = _detect_repeated_edge_lines(raw_pages, edge="footer") if len(raw_pages) >= 2 else set()

    pages: list[PageChunk] = []
    low_text_flags: list[int] = []
    for idx, text in enumerate(raw_pages, start=1):
        cleaned = text
        # Preserve page 1's full official header; strip repeated noise from subsequent pages.
        if idx > 1:
            cleaned = _strip_repeated_edges(cleaned, header_keys, footer_keys).strip()
            if not cleaned:
                # If over-stripping happened, keep original cleaned text.
                cleaned = text
        cleaned = _normalize_text(cleaned)

        # Never fail whole PDF because one page is scanned/blank.
        if len(cleaned.strip()) < 15:
            low_text_flags.append(idx)
            if not cleaned.strip():
                cleaned = "[No extractable text on this page. It may be scanned/image-only.]"

        pages.append(
            PageChunk(
                notice_id=None,
                notice_name=name,
                page_number=idx,
                text=cleaned,
                char_count=len(cleaned),
            )
        )

    usable = [p for p in pages if not p.text.startswith("[No extractable text")]
    total_text = "\n".join(p.text for p in usable).strip()
    if not total_text:
        raise PDFParseError(
            f"'{name}' has no extractable text (it may be scanned/image-only or blank). "
            "Please upload a text-based PDF notice."
        )

    # Keep low-text pages but ensure page numbers are exact and all readable pages remain.
    parsed = ParsedNotice(
        notice_id=None,
        notice_name=name,
        file_hash=file_hash,
        page_count=total_pages,
        word_count=_word_count(total_text),
        pages=pages,
    )
    # Attach deterministic clean id in notice_name-safe metadata via object attribute is not possible;
    # callers can use file_hash/notice_name. We expose clean id through helper return.
    # Store clean id in a deterministic place: use notice_name as-is; DB can use hash/id.
    # Also include clean id in fast signals.
    return parsed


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
    path = Path(file_path)
    if not path.exists():
        raise FileNotFoundError(f"PDF file not found: {path}")
    data = path.read_bytes()
    return parse_pdf_bytes(data, notice_name=notice_name or path.name)


def parse_multiple_pdfs(files: list[tuple[str, bytes]]) -> tuple[list[ParsedNotice], list[str]]:
    """Parse multiple uploaded PDFs, isolating per-file failures.

    Args:
        files: Sequence of (notice_name, pdf_bytes) items.

    Returns:
        Tuple of (parsed_notices, error_messages). Corrupted files are reported in
        error_messages without stopping other files.

    Raises:
        PDFParseError: Not raised for per-file failures; errors are collected.
    """
    parsed: list[ParsedNotice] = []
    errors: list[str] = []
    for notice_name, pdf_bytes in files:
        try:
            parsed.append(parse_pdf_bytes(pdf_bytes, notice_name))
        except PDFParseError as exc:
            errors.append(str(exc))
        except FileNotFoundError as exc:
            errors.append(str(exc))
        except Exception as exc:  # noqa: BLE001 - isolate batch failures
            name = notice_name or "unknown.pdf"
            errors.append(f"'{name}' could not be parsed: {exc}")
    return parsed, errors


def extract_fast_signals(parsed: ParsedNotice) -> dict[str, list[str] | str]:
    """Extract quick regex-based signals from a parsed notice (zero AI cost)."""
    text = "\n".join(p.text for p in parsed.pages)

    ref_patterns = [
        r"(?im)\b(?:ref(?:erence)?\s*(?:no\.?|number)?|circular\s*no\.?|notice\s*no\.?)\s*[:\-]\s*([A-Z0-9][A-Z0-9./\-]{3,})",
        r"(?im)\b(?:ref(?:erence)?\s*no\.?)\s*([A-Z0-9][A-Z0-9./\-]{3,})",
    ]
    refs: list[str] = []
    for pat in ref_patterns:
        for m in re.finditer(pat, text):
            value = m.group(1).strip().rstrip(".,;")
            if value and value not in refs:
                refs.append(value)

    money = []
    for m in re.finditer(r"(?i)(?:rs\.?|inr|₹)\s*[0-9][0-9,]*(?:\.\d+)?(?:\s*/-)?|\b[0-9][0-9,]*(?:\.\d+)?\s*(?:rupees)\b", text):
        val = re.sub(r"\s+", " ", m.group(0)).strip()
        if val not in money:
            money.append(val)

    percentages = []
    for m in re.finditer(r"\b\d{1,3}(?:\.\d+)?\s*%|\b(?:cgpa|gpa)\s*(?:of\s*)?\d(?:\.\d+)?\b", text, flags=re.IGNORECASE):
        val = m.group(0).strip()
        if val.lower() not in {p.lower() for p in percentages}:
            percentages.append(val)

    urls = list(dict.fromkeys(re.findall(r"https?://[^\s)>\]]+", text)))
    emails = list(dict.fromkeys(re.findall(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b", text)))

    callouts = []
    for line in text.split("\n"):
        stripped = line.strip()
        if re.search(r"(?i)\b(?:note|n\.?b\.?|mandatory|penalty|late fee|warning|important)\b\s*[:\-]?", stripped):
            cleaned = re.sub(r"\s+", " ", stripped).strip(" -:")
            if cleaned and cleaned not in callouts:
                callouts.append(cleaned[:240])

    return {
        "notice_id": _clean_notice_id(parsed.notice_name),
        "file_hash": parsed.file_hash,
        "reference_numbers": refs[:20],
        "amounts": money[:30],
        "percentages_or_cgpa": percentages[:30],
        "urls": urls[:20],
        "emails": emails[:20],
        "fine_print_callouts": callouts[:30],
    }
