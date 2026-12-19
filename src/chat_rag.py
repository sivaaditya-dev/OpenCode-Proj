"""Grounded chat over uploaded notice content with page citations."""

from __future__ import annotations

import json
import math
import re
import time
from collections import Counter, defaultdict
from typing import TYPE_CHECKING, Any

from src.config import (
    GeminiAPIError,
    GeminiRateLimitError,
    get_settings,
    validate_api_key,
)
from src.models import ChatMessage, ChatResponse, Citation, PageChunk

if TYPE_CHECKING:
    from src.gemini_service import GeminiService


# ---------------------------------------------------------------------------
# Tokenization / normalization
# ---------------------------------------------------------------------------

_TOKEN_RE = re.compile(
    r"\d{1,4}[-/.]\d{1,2}[-/.]\d{1,4}"  # dates like 2027-01-18 / 18/01/2027
    r"|\d+(?:\.\d+)?%"  # percentages like 75%
    r"|\d+(?:\.\d+)?"  # numbers / currency amounts / room numbers
    r"|[a-zA-Z][a-zA-Z0-9_+\-]*"  # words (keep hyphenated like end-sem)
)

_STOPWORDS = {
    "a", "an", "the", "is", "are", "was", "were", "be", "been", "being",
    "to", "of", "and", "or", "for", "in", "on", "at", "by", "with", "from",
    "as", "it", "its", "this", "that", "these", "those", "i", "you", "we",
    "they", "he", "she", "them", "their", "our", "your", "my", "me", "us",
    "do", "does", "did", "will", "would", "can", "could", "should", "may",
    "might", "have", "has", "had", "what", "when", "where", "who", "whom",
    "which", "how", "why", "about", "into", "if", "then", "than", "so",
    "up", "out", "not", "no", "but", "all", "any", "there", "here", "please",
    "tell", "give", "show", "me", "know", "need",
}

# College circular synonym groups (bidirectional expansion).
_SYNONYM_GROUPS: list[set[str]] = [
    {"exam", "examination", "exams", "endsem", "end-sem", "midsem", "mid-sem", "timetable", "schedule", "hall", "ticket", "admit", "card", "practical", "theory", "viva"},
    {"fine", "penalty", "late", "fee", "fees", "condonation", "rs", "inr", "rupee", "rupees", "amount", "payment", "pay", "dues", "charge", "charges"},
    {"od", "onduty", "on-duty", "attendance", "leave", "absent", "absence", "permission"},
    {"doc", "docs", "document", "documents", "certificate", "certificates", "affidavit", "marksheet", "mark-sheet", "marksheets", "bonafide", "id", "proof", "photocopy", "copy"},
    {"hostel", "mess", "warden", "room", "hosteller", "hostelers", "accommodation", "boarding", "allotment"},
    {"scholarship", "stipend", "concession", "fee-waiver", "waiver", "financial", "aid"},
    {"register", "registration", "apply", "application", "form", "enroll", "enrolment", "enrollment"},
    {"deadline", "due", "last", "submit", "submission", "before", "closing", "close"},
    {"venue", "location", "place", "hall", "room", "block", "auditorium", "lab", "laboratory"},
    {"eligibility", "eligible", "criteria", "requirement", "requirements", "qualify", "qualification"},
]

# Build lookup: token -> set of synonyms (excluding itself)
_SYNONYM_LOOKUP: dict[str, set[str]] = {}
for _group in _SYNONYM_GROUPS:
    _lower = {g.lower() for g in _group}
    for _term in _lower:
        _SYNONYM_LOOKUP.setdefault(_term, set()).update(_lower - {_term})

_BROAD_QUERY_RE = re.compile(
    r"\b(all|any|every|list|conflict|conflicts|clash|clashes|deadline|deadlines|"
    r"penalt(?:y|ies)|fine|fees?|dates?|summar(?:y|ize|ise)|overview|everything|"
    r"what(?:'s| is) (?:new|upcoming|important))\b",
    re.IGNORECASE,
)

_FOLLOWUP_RE = re.compile(
    r"\b(it|that|those|this|them|same|above|previous|earlier|mentioned|"
    r"what about|how about|and for|also)\b",
    re.IGNORECASE,
)


def _normalize(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "")).strip()


def _tokenize(text: str) -> list[str]:
    """Tokenize while preserving dates, amounts, percentages, and room numbers."""
    if not text:
        return []
    tokens: list[str] = []
    for m in _TOKEN_RE.finditer(text.lower()):
        tok = m.group(0)
        # normalize numeric-like tokens lightly
        if tok.endswith("%"):
            tokens.append(tok)
        else:
            tokens.append(tok)
    return tokens


def _content_tokens(text: str) -> list[str]:
    return [t for t in _tokenize(text) if t not in _STOPWORDS and len(t) > 1]


def _expand_query_tokens(tokens: list[str]) -> list[str]:
    """Expand query tokens with college-domain synonyms."""
    expanded: list[str] = list(tokens)
    seen = set(tokens)
    for tok in tokens:
        for syn in _SYNONYM_LOOKUP.get(tok, ()):  # type: ignore[arg-type]
            # add synonym tokens (may be multi-word-ish like "end-sem" tokenized)
            for s_tok in _tokenize(syn):
                if s_tok and s_tok not in seen:
                    seen.add(s_tok)
                    expanded.append(s_tok)
    return expanded


def _sentence_split(text: str) -> list[str]:
    parts = re.split(r"(?<=[.!?])\s+|\n+", text or "")
    return [_normalize(p) for p in parts if _normalize(p)]

# ---------------------------------------------------------------------------
# BM25 retriever
# ---------------------------------------------------------------------------


class _BM25Index:
    """Dependency-free Okapi BM25 index over page chunks."""

    def __init__(self, pages: list[PageChunk], *, k1: float = 1.5, b: float = 0.75) -> None:
        self.pages = pages
        self.k1 = k1
        self.b = b
        self.doc_tokens: list[list[str]] = []
        self.doc_tf: list[Counter[str]] = []
        self.doc_lens: list[int] = []
        self.df: dict[str, int] = defaultdict(int)
        self.avgdl: float = 0.0
        self._build()

    def _build(self) -> None:
        for page in self.pages:
            text = f"{page.notice_name}\n{page.text}"
            toks = _content_tokens(text)
            self.doc_tokens.append(toks)
            tf = Counter(toks)
            self.doc_tf.append(tf)
            dl = len(toks)
            self.doc_lens.append(dl)
            for term in tf:
                self.df[term] += 1
        n = len(self.pages)
        self.avgdl = (sum(self.doc_lens) / n) if n else 0.0
        self.n_docs = n

    def idf(self, term: str) -> float:
        df = self.df.get(term, 0)
        # Okapi IDF with +1 smoothing to keep non-negative
        return math.log(1.0 + (self.n_docs - df + 0.5) / (df + 0.5))

    def score(self, query_tokens: list[str]) -> list[float]:
        scores = [0.0] * self.n_docs
        if not query_tokens or self.n_docs == 0:
            return scores
        q_tf = Counter(query_tokens)
        for term, q_weight in q_tf.items():
            idf = self.idf(term)
            if idf == 0.0:
                continue
            for i in range(self.n_docs):
                tf = self.doc_tf[i].get(term, 0)
                if not tf:
                    continue
                dl = self.doc_lens[i]
                denom = tf + self.k1 * (1.0 - self.b + self.b * (dl / (self.avgdl or 1.0)))
                scores[i] += idf * ((tf * (self.k1 + 1.0)) / denom) * (1.0 + 0.1 * (q_weight - 1))
        return scores


def _bigram_phrases(tokens: list[str]) -> list[tuple[str, str]]:
    return [(tokens[i], tokens[i + 1]) for i in range(len(tokens) - 1)]


def _phrase_boost(page: PageChunk, query: str, query_tokens: list[str]) -> float:
    """Boost for exact phrase/bigram proximity and filename matches."""
    boost = 0.0
    hay = f"{page.notice_name}\n{page.text}".lower()
    q_norm = _normalize(query.lower())
    # Exact phrase boost (for meaningful multi-word queries)
    if len(q_norm) >= 4 and q_norm in hay:
        boost += 3.0

    # Bigram proximity boost
    bigrams = _bigram_phrases([t for t in query_tokens if t not in _STOPWORDS])
    if bigrams:
        hits = 0
        for a, b in bigrams:
            # look for "a ... b" within a small window in text
            pattern = re.escape(a) + r"[\s\W]{0,40}" + re.escape(b)
            if re.search(pattern, hay):
                hits += 1
        if bigrams:
            boost += 1.5 * (hits / len(bigrams))

    # Notice filename match boost
    name_tokens = set(_content_tokens(page.notice_name))
    q_content = {t for t in query_tokens if t not in _STOPWORDS}
    if name_tokens and q_content:
        overlap = len(name_tokens & q_content)
        if overlap:
            boost += 0.75 * overlap
    return boost


def _is_broad_query(question: str) -> bool:
    return bool(_BROAD_QUERY_RE.search(question or ""))


def _diversity_select(
    pages: list[PageChunk],
    scores: list[float],
    *,
    top_k: int,
    question: str,
) -> list[PageChunk]:
    """Select top chunks with cross-notice diversity for broad queries."""
    ranked = sorted(range(len(pages)), key=lambda i: scores[i], reverse=True)
    # Keep only candidates with positive score; if none, fall back to first pages.
    positive = [i for i in ranked if scores[i] > 0]
    candidates = positive if positive else ranked

    if not _is_broad_query(question) or len(pages) <= 1:
        return [pages[i] for i in candidates[:top_k]]

    # Group by notice
    by_notice: dict[str, list[int]] = defaultdict(list)
    for i in candidates:
        by_notice[pages[i].notice_name].append(i)

    # Round-robin across notices, preserving per-notice score order.
    selected: list[int] = []
    notice_order = sorted(
        by_notice.keys(),
        key=lambda n: max(scores[i] for i in by_notice[n]),
        reverse=True,
    )
    # For very broad "all deadlines/conflicts/summary" queries, ensure at least one
    # chunk from every notice that has any positive-scoring candidate when possible.
    notice_queues = {n: list(by_notice[n]) for n in notice_order}
    while len(selected) < min(top_k, len(candidates)):
        progressed = False
        for n in notice_order:
            q = notice_queues[n]
            if not q:
                continue
            selected.append(q.pop(0))
            progressed = True
            if len(selected) >= min(top_k, len(candidates)):
                break
        if not progressed:
            break

    # If top_k is larger than number of notices, fill remaining by global score.
    if len(selected) < min(top_k, len(candidates)):
        selected_set = set(selected)
        for i in candidates:
            if i in selected_set:
                continue
            selected.append(i)
            if len(selected) >= min(top_k, len(candidates)):
                break

    # Stable final ordering: keep selected set but show by score desc for relevance,
    # while preserving diversity guarantee (already satisfied by inclusion).
    selected = selected[:top_k]
    selected.sort(key=lambda i: scores[i], reverse=True)
    return [pages[i] for i in selected]

# ---------------------------------------------------------------------------
# Conversational follow-up query rewriter
# ---------------------------------------------------------------------------


def _extract_key_terms(text: str, *, limit: int = 12) -> list[str]:
    """Extract salient terms/entities from text for follow-up rewriting."""
    terms: list[str] = []
    seen: set[str] = set()
    # Keep dates/numbers/percentages and capitalized-ish tokens from original text.
    for raw in re.findall(r"\d{1,4}[-/.]\d{1,2}[-/.]\d{1,4}|\d+(?:\.\d+)?%?|\b[A-Za-z][A-Za-z0-9_\-]{2,}\b", text or ""):
        tok = raw.lower()
        if tok in _STOPWORDS or len(tok) < 2:
            continue
        # Prefer numbers/dates and meaningful words; skip very generic words.
        if tok in seen:
            continue
        seen.add(tok)
        terms.append(raw)
        if len(terms) >= limit:
            break
    return terms


def _rewrite_followup_query(question: str, chat_history: list[ChatMessage] | None) -> str:
    """Enrich follow-up questions with context from the last 2 chat turns."""
    q = _normalize(question)
    if not q:
        return q
    if not chat_history or not _FOLLOWUP_RE.search(q):
        return q

    # Last 2 turns = up to 4 messages (user/assistant/user/assistant), but be safe.
    recent = chat_history[-4:]
    context_bits: list[str] = []
    for msg in recent:
        if not msg.content:
            continue
        # Prioritize user questions and assistant answers.
        terms = _extract_key_terms(msg.content, limit=10)
        for t in terms:
            if t.lower() not in q.lower() and t.lower() not in {c.lower() for c in context_bits}:
                context_bits.append(t)
        if len(context_bits) >= 14:
            break

    # Also pull notice names / cited page refs from assistant messages for grounding continuity.
    for msg in reversed(recent):
        for cit in getattr(msg, "citations", []) or []:
            label = f"{cit.notice_name} page {cit.page_number}"
            if cit.notice_name and cit.notice_name.lower() not in q.lower() and label not in context_bits:
                context_bits.append(cit.notice_name)
        if len(context_bits) >= 16:
            break

    if not context_bits:
        return q
    # Append context as retrieval hints (keeps original question first for intent).
    return q + "\n\nContext from previous turns: " + ", ".join(context_bits[:16])


# ---------------------------------------------------------------------------
# Public retrieval API
# ---------------------------------------------------------------------------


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
    if not pages or top_k <= 0:
        return []

    q = _normalize(question)
    if not q:
        # No query: return first pages across notices (stable, diverse).
        return _diversity_select(pages, [1.0] * len(pages), top_k=top_k, question="all notices overview")

    base_tokens = _content_tokens(q)
    expanded_tokens = _expand_query_tokens(base_tokens)
    # If tokenization yields nothing (e.g. punctuation only), fall back to raw chars.
    if not expanded_tokens:
        expanded_tokens = _content_tokens(q.lower())

    index = _BM25Index(pages, k1=1.5, b=0.75)
    scores = index.score(expanded_tokens)

    # Apply domain boosts.
    for i, page in enumerate(pages):
        scores[i] += _phrase_boost(page, q, base_tokens or expanded_tokens)
        # Small boost for direct numeric/date token matches (critical for deadlines/fees/rooms).
        raw_q_tokens = set(_tokenize(q))
        raw_page_tokens = set(_tokenize(f"{page.notice_name}\n{page.text}"))
        special_q = {t for t in raw_q_tokens if any(ch.isdigit() for ch in t) or "%" in t}
        if special_q:
            overlap = len(special_q & raw_page_tokens)
            if overlap:
                scores[i] += 2.0 * overlap

    # If everything scored zero (e.g. unseen terms), do a lightweight literal fallback.
    if all(s <= 0 for s in scores):
        q_lower = q.lower()
        for i, page in enumerate(pages):
            hay = f"{page.notice_name}\n{page.text}".lower()
            if q_lower in hay:
                scores[i] += 2.0
            for tok in base_tokens:
                if tok in hay:
                    scores[i] += 0.2

    return _diversity_select(pages, scores, top_k=top_k, question=q)

# ---------------------------------------------------------------------------
# Gemini call helpers
# ---------------------------------------------------------------------------


def _get_model_config(gemini: "GeminiService | None") -> tuple[str, str, str]:
    """Resolve (api_key, model, fallback_model) from service or settings."""
    api_key = getattr(gemini, "api_key", None) if gemini is not None else None
    model = getattr(gemini, "model", None) if gemini is not None else None
    fallback = getattr(gemini, "fallback_model", None) if gemini is not None else None

    settings = None
    if not api_key or not model or not fallback:
        try:
            settings = get_settings(require_api_key=not bool(api_key))
        except Exception:
            settings = None

    resolved_key = (api_key or (settings.gemini_api_key if settings else "") or "").strip()
    resolved_model = (model or (settings.gemini_model if settings else "") or "gemini-2.0-flash").strip()
    resolved_fallback = (
        fallback
        or (settings.gemini_fallback_model if settings else "")
        or "gemini-2.0-flash-lite"
    ).strip()
    resolved_key = validate_api_key(resolved_key)
    return resolved_key, resolved_model, resolved_fallback


def _is_rate_limit_error(exc: Exception) -> bool:
    name = exc.__class__.__name__.lower()
    msg = str(exc).lower()
    code = getattr(exc, "code", None) or getattr(exc, "status_code", None)
    return (
        code == 429
        or "429" in msg
        or "rate" in msg and "limit" in msg
        or "resource_exhausted" in msg
        or "too many requests" in msg
        or "ratelimit" in name
    )


def _is_transient_error(exc: Exception) -> bool:
    msg = str(exc).lower()
    code = getattr(exc, "code", None) or getattr(exc, "status_code", None)
    return (
        code in {429, 500, 502, 503, 504}
        or any(tok in msg for tok in ["429", "500", "502", "503", "504", "unavailable", "temporarily", "timeout", "deadline"])
        or _is_rate_limit_error(exc)
    )


def _call_gemini_json(
    *,
    gemini: "GeminiService | None",
    system_instruction: str,
    user_content: str,
    response_schema: Any,
) -> Any:
    """Call Gemini and return parsed JSON response using google-genai SDK."""
    try:
        from google import genai  # type: ignore
        from google.genai import types  # type: ignore
    except Exception as e:  # pragma: no cover - environment issue
        raise GeminiAPIError(
            "google-genai SDK is not available. Install dependencies from requirements.txt."
        ) from e

    api_key, model, fallback_model = _get_model_config(gemini)
    client = genai.Client(api_key=api_key)

    last_error: Exception | None = None
    models_to_try = [model]
    if fallback_model and fallback_model != model:
        models_to_try.append(fallback_model)

    for model_name in models_to_try:
        # Up to 3 attempts per model with exponential backoff for transient errors.
        for attempt in range(3):
            try:
                response = client.models.generate_content(
                    model=model_name,
                    contents=user_content,
                    config=types.GenerateContentConfig(
                        system_instruction=system_instruction,
                        response_mime_type="application/json",
                        response_schema=response_schema,
                        temperature=0.2,
                    ),
                )
                parsed = getattr(response, "parsed", None)
                if parsed is not None:
                    if isinstance(parsed, ChatResponse):
                        return parsed
                    if isinstance(parsed, dict):
                        return parsed
                    # pydantic-like object
                    if hasattr(parsed, "model_dump"):
                        return parsed.model_dump()
                text = getattr(response, "text", None)
                if not text:
                    # Some SDK responses expose candidates; be defensive.
                    text = str(response)
                return json.loads(text)
            except Exception as exc:  # noqa: BLE001 - we normalize to app errors
                last_error = exc
                if _is_rate_limit_error(exc) and attempt < 2:
                    time.sleep(1.5 * (2 ** attempt))
                    continue
                if _is_transient_error(exc) and attempt < 2:
                    time.sleep(0.8 * (2 ** attempt))
                    continue
                # Non-transient or retries exhausted for this model: try fallback model.
                break

    if last_error and _is_rate_limit_error(last_error):
        raise GeminiRateLimitError(f"Gemini rate limit/quota exceeded: {last_error}") from last_error
    raise GeminiAPIError(f"Gemini request failed: {last_error}") from last_error


def _format_pages_for_prompt(pages: list[PageChunk]) -> str:
    blocks: list[str] = []
    for i, p in enumerate(pages, start=1):
        header = f"[Source {i}] Notice: {p.notice_name} | Page: {p.page_number}"
        text = _normalize(p.text)
        # Keep prompt bounded but useful.
        if len(text) > 4000:
            text = text[:4000] + "\n...[truncated]"
        blocks.append(f"{header}\n{text}")
    return "\n\n".join(blocks)


def _format_history(chat_history: list[ChatMessage] | None) -> str:
    if not chat_history:
        return "(none)"
    lines: list[str] = []
    for msg in chat_history[-6:]:
        role = "Student" if msg.role == "user" else "Assistant"
        content = _normalize(msg.content)
        if len(content) > 800:
            content = content[:800] + "..."
        lines.append(f"{role}: {content}")
    return "\n".join(lines)

# ---------------------------------------------------------------------------
# Citation verification
# ---------------------------------------------------------------------------


def _norm_for_match(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").lower()).strip()


def _quote_overlap_score(quote: str, sentence: str) -> float:
    q_tokens = [t for t in _content_tokens(quote) if len(t) > 1]
    s_tokens = [t for t in _content_tokens(sentence) if len(t) > 1]
    if not q_tokens or not s_tokens:
        return 0.0
    q_set = set(q_tokens)
    s_set = set(s_tokens)
    overlap = len(q_set & s_set)
    # balance precision/recall
    return (2 * overlap) / (len(q_set) + len(s_set))


def _best_matching_sentence(quote: str, page_text: str) -> str | None:
    sentences = _sentence_split(page_text)
    if not sentences:
        # fall back to lines/chunks
        sentences = [ _normalize(x) for x in re.split(r"[\n\r]+", page_text or "") if _normalize(x) ]
    if not sentences:
        return None
    best = None
    best_score = 0.0
    q_norm = _norm_for_match(quote)
    for sent in sentences:
        s_norm = _norm_for_match(sent)
        if not s_norm:
            continue
        if q_norm and (q_norm in s_norm or s_norm in q_norm):
            score = 0.95
        else:
            score = _quote_overlap_score(quote, sent)
        if score > best_score:
            best_score = score
            best = sent
    # Require a minimum overlap to avoid snapping to unrelated sentences.
    if best is None or best_score < 0.22:
        return None
    return best


def _looks_factual(text: str) -> bool:
    # Heuristic: contains dates, times, amounts, percentages, room numbers, or "page".
    return bool(
        re.search(
            r"\b\d{1,4}[-/.]\d{1,2}[-/.]\d{1,4}\b|\b\d{1,2}:\d{2}\b|\b\d+(?:\.\d+)?%?\b|\brs\.?\b|\binr\b",
            (text or ""),
            re.IGNORECASE,
        )
    )


def verify_and_ground_citations(response: ChatResponse, source_pages: list[PageChunk]) -> ChatResponse:
    """Verify citations against source pages and snap paraphrased quotes to real text.

    - Drops citations pointing to non-existent (notice_name, page_number) sources.
    - Keeps exact/normalized matches.
    - For paraphrased quotes, snaps to the highest-overlap real sentence from that page.
    - Downgrades confidence when factual claims have zero verified citations.
    """
    source_index: dict[tuple[str, int], PageChunk] = {
        (p.notice_name.strip().lower(), p.page_number): p for p in source_pages
    }

    verified: list[Citation] = []
    seen: set[tuple[str, int, str]] = set()
    dropped_or_snapped = False

    for cit in response.citations or []:
        key = (cit.notice_name.strip().lower(), int(cit.page_number))
        page = source_index.get(key)
        if page is None:
            dropped_or_snapped = True
            continue

        page_text = page.text or ""
        quote = _normalize(cit.quote)
        page_norm = _norm_for_match(page_text)

        final_quote = quote
        if quote:
            q_norm = _norm_for_match(quote)
            if q_norm and q_norm in page_norm:
                # Verbatim/normalized match; keep as-is (trimmed).
                final_quote = quote
            else:
                snapped = _best_matching_sentence(quote, page_text)
                if snapped:
                    final_quote = snapped
                    dropped_or_snapped = True
                else:
                    # If we can't ground the quote, keep a short real snippet from the page
                    # only when the page exists; otherwise drop. Prefer dropping to avoid hallucination.
                    # Try a very loose containment by key numbers/dates from quote.
                    nums = re.findall(r"\d{1,4}[-/.]\d{1,2}[-/.]\d{1,4}|\d+(?:\.\d+)?%?", quote)
                    if nums and any(_norm_for_match(n) in page_norm for n in nums):
                        # keep original but mark as snapped/downgrade trigger
                        final_quote = quote
                    else:
                        dropped_or_snapped = True
                        continue
        else:
            # No quote provided: pick the most relevant sentence from the page.
            snapped = _best_matching_sentence(response.answer, page_text)
            if snapped:
                final_quote = snapped
            else:
                # As a safe fallback, use first non-empty sentence/line.
                sents = _sentence_split(page_text)
                final_quote = sents[0] if sents else _normalize(page_text)[:200]

        dedupe_key = (key[0], key[1], _norm_for_match(final_quote))
        if dedupe_key in seen:
            continue
        seen.add(dedupe_key)
        verified.append(Citation(notice_name=page.notice_name, page_number=page.page_number, quote=final_quote))

    # If the model returned no citations at all (not hallucinated ones) but the answer is factual
    # and we have sources, attempt to attach the single best supporting citation.
    if not verified and not (response.citations or []) and source_pages and _looks_factual(response.answer):
        best_page = source_pages[0]
        best_sent = _best_matching_sentence(response.answer, best_page.text) or (
            _sentence_split(best_page.text)[0] if _sentence_split(best_page.text) else _normalize(best_page.text)[:200]
        )
        if best_sent:
            verified.append(Citation(notice_name=best_page.notice_name, page_number=best_page.page_number, quote=best_sent))
            dropped_or_snapped = True

    confidence = float(response.confidence or 0.0)
    # Downgrade confidence when claims look factual but no verified citations survive.
    if _looks_factual(response.answer) and not verified and source_pages:
        confidence = min(confidence, 0.35)
    # Downgrade "High" to "Medium" when we had to drop/snap citations.
    if dropped_or_snapped and confidence >= 0.75:
        confidence = 0.55
    # Clamp
    confidence = max(0.0, min(1.0, confidence))

    # If answer indicates not found, keep confidence low.
    ans_lower = (response.answer or "").lower()
    if "not found" in ans_lower or "does not contain" in ans_lower or "do not contain" in ans_lower:
        confidence = min(confidence, 0.35)

    return response.model_copy(update={"citations": verified, "confidence": confidence})

# ---------------------------------------------------------------------------
# Main grounded Q&A API
# ---------------------------------------------------------------------------


_SYSTEM_INSTRUCTION = """You are ArikkAI, a forensic, anti-hallucination college-notice assistant.

NON-NEGOTIABLE RULES:
1) Answer ONLY from the provided source pages. Never invent dates, fees, venues, rules, names, or policies.
2) Every factual claim must include an inline citation in this exact format: [NoticeName, Page X].
   Place the citation immediately after the claim it supports.
3) Proactively surface hidden fine print, late fees, penalties, and conflicting addendums when present in the sources.
   If an addendum modifies or supersedes an earlier notice, explicitly point out BOTH the original and the addendum.
4) Populate `citations` with exact objects: {"notice_name": "...", "page_number": X, "quote": "..."}.
   The quote must be a short VERBATIM excerpt copied from the cited page text.
5) If the uploaded notices do NOT contain the answer, set confidence to 0.0, clearly state which notices were checked,
   and refuse to guess. Do not use outside knowledge.
6) Generate exactly 3 super-specific, clickable follow_up_questions tailored to the actual notices/content found.
   Make them concrete (mention notice names/dates/topics), not generic.
7) Keep the answer student-friendly, structured, and precise. Use bullet points when helpful.
8) confidence must be a number from 0.0 to 1.0 (0.0 = not found, 0.4 = weak/partial, 0.7 = medium, 0.9 = high).

Return JSON matching the provided schema.
"""


def _build_user_prompt(question: str, retrieved: list[PageChunk], chat_history: list[ChatMessage] | None) -> str:
    notices = sorted({p.notice_name for p in retrieved})
    source_block = _format_pages_for_prompt(retrieved)
    history_block = _format_history(chat_history)
    return (
        f"STUDENT QUESTION:\n{question.strip()}\n\n"
        f"NOTICES AVAILABLE IN RETRIEVED SOURCES: {', '.join(notices) if notices else '(none)'}\n\n"
        f"CHAT HISTORY (last 6 messages):\n{history_block}\n\n"
        f"RETRIEVED SOURCE PAGES (use ONLY these):\n{source_block}\n\n"
        "TASK:\n"
        "- Answer the question using only the retrieved source pages.\n"
        "- Include inline citations like [NoticeName, Page X] after factual claims.\n"
        "- Include verbatim quotes in the citations array.\n"
        "- If answer is missing, say so clearly, list notices checked, and set confidence to 0.0.\n"
        "- Return exactly 3 specific follow-up questions."
    )


def _empty_pages_response() -> ChatResponse:
    return ChatResponse(
        answer=(
            "I couldn't find an answer because no notices have been uploaded yet. "
            "Please upload your college notice PDFs first, then ask your question again — "
            "I'll answer with page-number citations grounded in those notices."
        ),
        citations=[],
        confidence=0.0,
        follow_up_questions=[
            "How do I upload notice PDFs to ArikkAI?",
            "Which notice should I upload first for deadline tracking?",
            "Can you summarize a notice once I upload it?",
        ],
        notices_checked=[],
    )


def _no_evidence_response(question: str, pages: list[PageChunk]) -> ChatResponse:
    checked = sorted({p.notice_name for p in pages})
    checked_text = ", ".join(checked) if checked else "no notices"
    q = (question or "your question").strip()
    follow_ups: list[str] = []
    if checked:
        follow_ups.append(f"Which deadlines are listed in {checked[0]}?")
        if len(checked) > 1:
            follow_ups.append(f"Are there any conflicts between {checked[0]} and {checked[1]}?")
        else:
            follow_ups.append(f"What penalties or required documents are mentioned in {checked[0]}?")
        follow_ups.append("What are the most important upcoming dates across all uploaded notices?")
    while len(follow_ups) < 3:
        follow_ups.append("What key deadlines are in the uploaded notices?")
    return ChatResponse(
        answer=(
            f"I couldn't find information to answer \"{q}\" in the uploaded notices. "
            f"Notices checked: {checked_text}. I won't guess — please upload the relevant notice "
            f"or ask about a detail that appears in these documents."
        ),
        citations=[],
        confidence=0.0,
        follow_up_questions=follow_ups[:3],
        notices_checked=checked,
    )


def _coerce_chat_response(raw: Any, *, retrieved: list[PageChunk]) -> ChatResponse:
    if isinstance(raw, ChatResponse):
        resp = raw
    elif isinstance(raw, dict):
        # Be forgiving about minor schema drift from model output.
        data = dict(raw)
        # Normalize citations
        citations = []
        for c in data.get("citations", []) or []:
            if isinstance(c, Citation):
                citations.append(c)
            elif isinstance(c, dict):
                try:
                    citations.append(Citation(**c))
                except Exception:
                    continue
        data["citations"] = citations
        # Ensure follow_up_questions is a list[str]
        fu = data.get("follow_up_questions", [])
        if isinstance(fu, str):
            fu = [fu]
        data["follow_up_questions"] = [str(x) for x in (fu or []) if str(x).strip()]
        # Ensure notices_checked
        nc = data.get("notices_checked", [])
        if isinstance(nc, str):
            nc = [nc]
        data["notices_checked"] = [str(x) for x in (nc or []) if str(x).strip()]
        # Confidence coercion
        conf = data.get("confidence", 0.0)
        if isinstance(conf, str):
            mapping = {"not found": 0.0, "none": 0.0, "low": 0.35, "medium": 0.6, "high": 0.9}
            conf = mapping.get(conf.strip().lower(), 0.0)
        try:
            data["confidence"] = float(conf)
        except Exception:
            data["confidence"] = 0.0
        if not data.get("answer"):
            data["answer"] = "I could not generate a grounded answer from the provided notices."
        try:
            resp = ChatResponse(**data)
        except Exception:
            # Last-resort salvage
            resp = ChatResponse(
                answer=str(data.get("answer") or "I could not generate a grounded answer from the provided notices."),
                citations=citations,
                confidence=max(0.0, min(1.0, float(data.get("confidence", 0.0)))),
                follow_up_questions=data.get("follow_up_questions", [])[:3],
                notices_checked=data.get("notices_checked", []),
            )
    else:
        resp = ChatResponse(
            answer=str(raw),
            citations=[],
            confidence=0.0,
            follow_up_questions=[],
            notices_checked=sorted({p.notice_name for p in retrieved}),
        )

    # Ensure notices_checked is populated
    if not resp.notices_checked:
        resp = resp.model_copy(update={"notices_checked": sorted({p.notice_name for p in retrieved})})

    # Ensure exactly up to 3 sensible follow-ups
    follow_ups = [q.strip() for q in (resp.follow_up_questions or []) if q and q.strip()]
    if len(follow_ups) < 3:
        checked = resp.notices_checked or sorted({p.notice_name for p in retrieved})
        defaults: list[str] = []
        if checked:
            defaults.append(f"What deadlines or penalties are mentioned in {checked[0]}?")
            if len(checked) > 1:
                defaults.append(f"Do {checked[0]} and {checked[1]} conflict on dates or rules?")
            defaults.append(f"What required documents are listed in {checked[-1]}?")
        defaults.append("What are the most urgent actions across all uploaded notices?")
        for d in defaults:
            if d not in follow_ups:
                follow_ups.append(d)
            if len(follow_ups) >= 3:
                break
    resp = resp.model_copy(update={"follow_up_questions": follow_ups[:3]})
    return resp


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
    if not pages:
        return _empty_pages_response()

    question = _normalize(question)
    if not question:
        return ChatResponse(
            answer="Please ask a specific question about the uploaded notices.",
            citations=[],
            confidence=0.0,
            follow_up_questions=[
                "What are the upcoming deadlines in the uploaded notices?",
                "Are there any penalties or late fees mentioned?",
                "Which documents are required for the latest notice?",
            ],
            notices_checked=sorted({p.notice_name for p in pages}),
        )

    retrieval_query = _rewrite_followup_query(question, chat_history)
    retrieved = retrieve_relevant_chunks(retrieval_query, pages, top_k=top_k)
    if not retrieved:
        return _no_evidence_response(question, pages)

    prompt = _build_user_prompt(question, retrieved, chat_history)

    raw = _call_gemini_json(
        gemini=gemini,
        system_instruction=_SYSTEM_INSTRUCTION,
        user_content=prompt,
        response_schema=ChatResponse,
    )
    response = _coerce_chat_response(raw, retrieved=retrieved)

    # Programmatic citation verification (signature feature) on every answer.
    response = verify_and_ground_citations(response, retrieved)

    # Final safety: if verifier stripped everything and answer still claims facts, mark as not found.
    if _looks_factual(response.answer) and not response.citations:
        # Keep the answer but force low confidence and explicit caution.
        caution = (
            "\n\nNote: I couldn't verify page-level citations for every claim above, so please double-check "
            "the cited notice pages directly."
        )
        answer = response.answer
        if "double-check" not in answer.lower():
            answer = answer.rstrip() + caution
        response = response.model_copy(update={"answer": answer, "confidence": min(response.confidence, 0.35)})

    # Ensure notices_checked includes retrieved notices.
    checked = sorted({*response.notices_checked, *(p.notice_name for p in retrieved)})
    response = response.model_copy(update={"notices_checked": checked})

    return response


