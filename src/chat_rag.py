"""Grounded chat over uploaded notice content with page citations."""

from __future__ import annotations

from typing import TYPE_CHECKING

from src.models import ChatMessage, ChatResponse, PageChunk

if TYPE_CHECKING:
    from src.gemini_service import GeminiService


def retrieve_relevant_chunks(
    question: str,
    pages: list[PageChunk],
    *,
    top_k: int = 6,
) -> list[PageChunk]:
    """Select the most relevant page chunks for a question.

    Args:
        question: User question.
        pages: Available notice page chunks.
        top_k: Maximum number of chunks to return.

    Returns:
        Relevant chunks ordered by relevance.
    """
    raise NotImplementedError


def answer_grounded_question(
    question: str,
    pages: list[PageChunk],
    gemini: GeminiService,
    *,
    chat_history: list[ChatMessage] | None = None,
    top_k: int = 6,
) -> ChatResponse:
    """Answer a question using only provided notice chunks.

    The answer must be grounded in the supplied chunks and include page-number
    citations. If evidence is insufficient, the response should say so clearly.

    Args:
        question: User question.
        pages: Available notice page chunks.
        gemini: Gemini service used for answer generation.
        chat_history: Optional prior chat messages for context.
        top_k: Maximum number of chunks to retrieve.

    Returns:
        Grounded chat response with citations/confidence/follow-ups.
    """
    raise NotImplementedError
