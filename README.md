# ArikkAI

ArikkAI is a GenAI web app that helps students process college notice PDFs. Upload multiple notices, extract key details (deadlines, eligibility, required documents), generate personalized action checklists, chat with answers grounded in the uploaded documents (with page-number citations), and spot conflicting dates across notices in a dark Streamlit dashboard.

## Tech stack

- Python
- Streamlit (UI)
- Google Gemini API (AI features)
- SQLite (local persistence)

## Project status

This repository is in initial setup. The app code, sample notices, tests, and dependency/config files are being added.

## Setup (local)

1. Create and activate a Python virtual environment.
2. Install dependencies (once `requirements.txt` is present):
   ```bash
   pip install -r requirements.txt
   ```
3. Create a `.env` file in the project root (do not commit it):
   ```env
   GEMINI_API_KEY=your_api_key_here
   ```
   Keep a `.env.example` in the repo for required variables.

## Run

Once the Streamlit entrypoint is added (expected: `app.py`):

```bash
streamlit run app.py
```

## Tests

Run automated tests with:

```bash
python -m pytest
```

(Use the project’s documented test command if it differs.)

## Repo notes

- AI features must use real Gemini API calls (no mock AI responses in product code).
- Store secrets in `.env`; never hardcode or commit API keys.
- See `AGENTS.md` for coding/implementation rules for this repo.
