# AGENTS.md

## Project
- **ArikkAI**: Streamlit GenAI app for college notice PDFs (upload/summarize notices, extract deadlines/eligibility/required docs, generate action checklists, chat grounded in uploaded docs with page-number citations, detect conflicting dates, dark dashboard).
- `main` holds the shared base; feature work happens on the designated branch.

## Tech stack
- **Python** + **Streamlit** UI.
- **Gemini API** via the official **`google-genai` Python SDK** only. **Never use the deprecated `google-generativeai` library.**
- **SQLite** for local persistence.
- **pypdf** for PDF text extraction, **pydantic** for models, **python-dotenv** for env loading, **fpdf2** for sample notice generation, **pytest** for tests.

## Repo layout / entrypoints
- `src/config.py` - loads `.env` (`GEMINI_API_KEY`, `GEMINI_MODEL`) and validates required config.
- `src/models.py` - shared Pydantic contracts (source of truth for data shapes).
- `src/pdf_parser.py` - PDF -> `PageChunk` extraction.
- `src/database.py` - SQLite connection/schema/persistence.
- `src/gemini_service.py` - Gemini extraction/checklist generation.
- `src/chat_rag.py` - grounded Q&A with citations.
- `src/conflict_detector.py` - cross-notice conflict detection.
- Streamlit entrypoint will be `app.py` (when added).

## Branch ownership (do not cross-edit)
- `feat/data-storage`: owns `src/pdf_parser.py`, `src/database.py`, and their tests/fixtures.
- `feat/ai-extraction`: owns `src/gemini_service.py` and its tests.
- `feat/chat-conflicts`: owns `src/chat_rag.py`, `src/conflict_detector.py`, and their tests.
- `feat/dashboard-ui`: owns Streamlit UI files (`app.py`, UI components/assets) and UI wiring.
- **Nobody edits `src/models.py` or another branch owner's files on a feature branch.** If a contract/config change is needed, coordinate and land it on `main` first, then rebase/merge.
- Treat `src/config.py`, `.env.example`, `requirements.txt`, `opencode.json`, and `AGENTS.md` as shared base files; avoid casual edits on feature branches.

## Coding rules
- **Secrets**: keep keys in `.env` (`GEMINI_API_KEY`, optional `GEMINI_MODEL=gemini-2.5-flash`); never hardcode or commit `.env`.
- **Real AI only**: product features must call Gemini through `google-genai`; no mock/stub AI responses in app code. Tests may mock external Gemini calls.
- **Grounding**: chat answers must use uploaded notice content only and include page-number citations.
- **Error handling**: handle missing API key, Gemini/API failures, bad/empty PDFs, and DB errors with clear user-facing messages; do not crash the Streamlit app on expected failures.
- **Architecture**: keep UI thin; put parsing/DB/Gemini/chat/conflict logic in `src/` modules for testability.
- **Data**: do not commit `.env`, `.venv/`, `__pycache__/`, `*.db`, or `.pytest_cache/`.

## Commands
- Install deps (after venv activation): `pip install -r requirements.txt`
- Run app (once `app.py` exists): `streamlit run app.py`
- Run tests: `python -m pytest`
