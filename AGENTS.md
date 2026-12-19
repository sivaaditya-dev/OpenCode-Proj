# AGENTS.md

## Project
- **ArikkAI**: GenAI web app for college notice PDFs (upload/summarize notices, extract deadlines/eligibility/required docs, generate action checklists, chat grounded in uploaded docs with page-number citations, detect conflicting dates, dark dashboard).
- Repo is currently minimal (`README.md` only); create structure as needed but keep it simple and testable.

## Tech stack (required)
- **Python** + **Streamlit** (UI/entrypoint).
- **Google Gemini API** for all AI features (summaries, extraction, chat, conflict detection). No mock/stub AI responses in app code.
- **SQLite** for local persistence.
- **PDF** input from uploaded college notices; support multiple PDFs.

## Coding rules
- **Secrets**: load API keys from `.env` (e.g. `GEMINI_API_KEY`); use `python-dotenv` or equivalent. Never hardcode keys and never commit `.env` (keep a `.env.example` if adding env vars).
- **Error handling**: handle missing API key, Gemini/API failures, bad/empty PDFs, and DB errors with clear user-facing messages; do not crash the Streamlit app on expected failures.
- **Architecture**: keep Streamlit UI thin; put Gemini, PDF parsing/extraction, DB, and business logic in separate Python modules so they can be unit-tested without the UI.
- **Grounding/citations**: chat/answers must be grounded in uploaded document content and include page-number citations when available.
- **Data**: store only what the app needs in SQLite; avoid committing generated DB files/artifacts.
- **Tests**: add automated tests for core logic (parsing/extraction, checklist/conflict logic, DB operations). External Gemini calls may be mocked in tests; product behavior must use real Gemini.
- **Deliverables expected in repo**: working app, sample notices, `README.md` with local run instructions, `requirements.txt`, and automated tests.

## When adding commands/config
- Prefer documented, runnable commands in `README.md` (install, run, test). If you add lint/typecheck tooling, record the exact commands here.
- Default run target is a Streamlit app (e.g. `streamlit run <app>.py`) once the entrypoint exists; confirm the actual filename before documenting it as canonical.
