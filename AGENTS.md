# AGENTS.md

## Project
- **ArikkAI**: Streamlit GenAI app for college notice PDFs (upload/summarize notices, extract deadlines/eligibility/required docs, generate action checklists, chat grounded in uploaded docs with page-number citations, detect conflicting dates, dark dashboard).
- `main` holds the shared base; feature work happens on designated branches.

## Tech stack
- **Python** + **Streamlit** UI.
- **Gemini API** via the official **`google-genai` SDK** only. Use `from google import genai`. **Never use the deprecated `google-generativeai` library.**
- **SQLite** for local persistence (`ARIKKAI_DB_PATH`, default `arikkai.db`).
- **pypdf** (PDF parsing), **pydantic v2** (models), **python-dotenv** (env), **fpdf2** (sample notices), **pytest** (tests).

## Repo layout / contracts
- `src/config.py` - env loading/validation (`get_settings()`, `validate_api_key()`), shared exceptions.
- `src/models.py` - shared Pydantic v2 contracts (source of truth; do not drift).
- `src/pdf_parser.py` - PDF bytes/file parsing -> `ParsedNotice`/`PageChunk`.
- `src/database.py` - `DatabaseManager` SQLite persistence.
- `src/exporters.py` - ICS/Markdown exports.
- `src/gemini_service.py` - `GeminiService` (Gemini calls).
- `src/chat_rag.py` - retrieval + grounded Q&A with citations.
- `src/conflict_detector.py` - deterministic/Gemini-assisted conflicts and notice diff.
- Planned UI entrypoint: `app.py` (Streamlit).

## Branch ownership (no cross-edits)
- `feat/data-storage`: owns `src/pdf_parser.py`, `src/database.py`, `src/exporters.py`, and related tests/fixtures.
- `feat/ai-extraction`: owns `src/gemini_service.py` and related tests.
- `feat/chat-conflicts`: owns `src/chat_rag.py`, `src/conflict_detector.py`, and related tests.
- `feat/dashboard-ui`: owns Streamlit UI files (`app.py`, UI components/assets), `.streamlit/config.toml`, and UI wiring/tests.
- **Nobody edits `src/models.py` or `src/config.py` on feature branches.** **Nobody edits another branch owner's files on a feature branch.**
- Shared base files (`.env.example`, `requirements.txt`, `opencode.json`, `AGENTS.md`) change only by coordinated merge to `main`, then rebase/merge into feature branches.

## Coding rules
- **Secrets**: `.env` only (`GEMINI_API_KEY`, `GEMINI_MODEL=gemini-helium`, `GEMINI_FALLBACK_MODEL=gemini-3.5-flash-lite`, `ARIKKAI_DB_PATH=arikkai.db`); never hardcode/commit `.env`.
- **Real AI only**: product features must call Gemini through `google-genai`; no mock/stub AI responses in app code. Tests may mock external Gemini calls.
- **Grounding**: chat answers must use uploaded notice content only and include page-number citations.
- **Error handling**: handle missing API key, Gemini/API failures/rate limits, bad/empty PDFs, and DB errors with clear user-facing messages; do not crash Streamlit on expected failures.
- **Architecture**: keep UI thin; business logic stays in `src/` modules for testability.
- **Data**: do not commit `.env`, `.venv/`, `__pycache__/`, `*.db`, or `.pytest_cache/`.

## Commands
- Install deps (after venv activation): `pip install -r requirements.txt`
- Run app (once `app.py` exists): `streamlit run app.py`
- Run tests: `python -m pytest`
- Quick syntax check: `python -m py_compile src/*.py`
