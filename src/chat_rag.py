"""Grounded chat over uploaded notice content with page citations."""

from __future__ import annotations

from src.models import ChatResponse, PageChunk


def answer_question(
    question: str,
    chunks: list[PageChunk],
    *,
    model: str,
    api_key: str,
) -> ChatResponse:
    """Answer a user question using only the provided notice chunks.

    The response must be grounded in chunks and include page-number citations.
    """
    raise NotImplementedError
