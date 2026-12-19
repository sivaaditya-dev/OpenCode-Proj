# ☢️ ArikkAI — AI College Notice Intelligence & Conflict Radar

> **Doomsday-dark command center for college circular chaos.**  
> ArikkAI turns messy college notice PDFs into structured intelligence: deadlines, eligibility, required documents, conflict alerts, and grounded chat with page-number citations.

![Python](https://img.shields.io/badge/Python-3.10%2B-1f7a4a?style=for-the-badge&logo=python&logoColor=white)
![Streamlit](https://img.shields.io/badge/Streamlit-Dark_UI-39FF88?style=for-the-badge&logo=streamlit&logoColor=0b1410)
![Gemini](https://img.shields.io/badge/Google-Gemini_API-0B1410?style=for-the-badge&logo=google&logoColor=39FF88)
![SQLite](https://img.shields.io/badge/SQLite-Local_Persistence-163b2a?style=for-the-badge&logo=sqlite&logoColor=white)
![Tests](https://img.shields.io/badge/Tests-pytest-39FF88?style=for-the-badge&logo=pytest&logoColor=0b1410)

---

## What ArikkAI Does

College notices are scattered, inconsistent, and easy to miss. ArikkAI gives students a single command center to:

- **Upload & analyze notice PDFs** (single or multiple)
- **Extract structured intelligence** (title, category, urgency, summary, key points)
- **Track deadlines** with countdowns and a **Crunch Day timeline**
- **Match eligibility** against a student profile (Eligible / Partially Eligible / Not Eligible / Check Manually)
- **Detect conflicts** across circulars (date/time/rule clashes) with a **Conflict Radar**
- **Generate action checklists** (priority, estimated effort, required docs)
- **Ask grounded questions** with **page-number citations** and source quotes
- **Compare two notices** (Added / Changed / Removed)
- **Export** deadlines to `.ics` and an executive brief to `.md`
- **Generate a WhatsApp-ready digest** for class groups

---

## Feature Snapshot

| Module | What you get |
|---|---|
| **Command Center** | KPI bento strip, notice cards, filters, master document packing list |
| **Deadline & Conflict Radar** | Chronological crunch timeline, conflict cards, AI semantic audit toggle, notice diff |
| **Smart Checklist** | Progress tracking, priority filters, SQLite-backed completion, manual task add |
| **Ask ArikkAI** | Grounded RAG chat, `[Notice, Page X]` citations, confidence badge, follow-up prompts |
| **Control Dock (Sidebar)** | Model selector, health check, student profile, upload/analyze pipeline, exports |

---

## System Architecture

```mermaid
flowchart LR
    U[Student / User] --> UI[Streamlit UI<br/>app.py + src/ui/*]
    UI --> CFG[src/config.py<br/>env + settings + errors]
    UI --> PDF[src/pdf_parser.py<br/>PDF -> PageChunk / ParsedNotice]
    UI --> GEM[src/gemini_service.py<br/>google-genai SDK]
    UI --> RAG[src/chat_rag.py<br/>retrieve + grounded answer]
    UI --> CON[src/conflict_detector.py<br/>rules + semantic audit]
    UI --> DB[src/database.py<br/>SQLite persistence]
    UI --> EXP[src/exporters.py<br/>.ics + .md]

    PDF --> DB
    GEM --> DB
    RAG --> GEM
    CON --> GEM
    DB --> UI
    EXP --> UI

    subgraph Contracts
      M[src/models.py<br/>Pydantic v2 models]
    end

    PDF --- M
    GEM --- M
    RAG --- M
    CON --- M
    DB --- M
    EXP --- M
```

---

## Modular Repo Layout (4-Member Team)

```text
OpenCode-Proj/
├── app.py                          # Streamlit entrypoint (UI owner)
├── .streamlit/
│   └── config.toml                 # Dark doomsday theme config
├── src/
│   ├── config.py                   # Shared config/env/errors (shared base)
│   ├── models.py                   # Shared Pydantic contracts (shared base)
│   ├── pdf_parser.py               # PDF parsing (data-storage owner)
│   ├── database.py                 # SQLite persistence (data-storage owner)
│   ├── exporters.py                # ICS/Markdown exports (data-storage owner)
│   ├── gemini_service.py           # Gemini extraction/generation (ai-extraction owner)
│   ├── chat_rag.py                 # Grounded Q&A + citations (chat-conflicts owner)
│   ├── conflict_detector.py        # Conflict detection + diff (chat-conflicts owner)
│   └── ui/
│       ├── __init__.py
│       ├── styles.py               # Global CSS/JS (dashboard-ui owner)
│       ├── components.py           # Reusable UI components (dashboard-ui owner)
│       └── pages.py                # Tab/page wiring (dashboard-ui owner)
├── tests/
│   └── test_ui_smoke.py            # UI smoke tests
├── sample_notices/                 # Demo PDFs (when available)
├── .env.example
├── requirements.txt
└── README.md
```

---

## Setup & Run (Local)

### 1) Create and activate a virtual environment

**Windows (PowerShell):**
```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
```

**macOS / Linux:**
```bash
python -m venv .venv
source .venv/bin/activate
```

### 2) Install dependencies
```bash
pip install -r requirements.txt
```

### 3) Configure environment

Create a `.env` file (or copy from `.env.example`) and set:

```env
GEMINI_API_KEY=your_api_key_here
GEMINI_MODEL=gemini-helium
GEMINI_FALLBACK_MODEL=gemini-3.5-flash-lite
ARIKKAI_DB_PATH=arikkai.db
```

> **Security note:** Never commit `.env`. The app reads secrets from environment variables only.

### 4) Run tests
```bash
pytest -v
```

### 5) Launch ArikkAI
```bash
streamlit run app.py
```

---

## 60-Second Live Demo Script (Hackathon)

Use this flow for a fast, high-impact demo:

1. **Launch the app** (`streamlit run app.py`) and show the **Doomsday Command Center** UI.
2. In the sidebar, click **"📂 Load Sample College Notices"** (or upload PDFs manually).
3. Watch the **Analyze pipeline** status steps run (parse → extract → conflicts → checklist → save).
4. On **Command Center**, point out:
   - KPI strip (notices, deadlines, conflicts, checklist progress)
   - Notice cards with urgency/eligibility pills
   - **Master Document Packing List**
   - Generate a **WhatsApp Class Group Digest**
5. Open **Deadlines & Conflict Radar**:
   - Show the **Crunch Timeline**
   - Highlight a **Conflict Radar** card
   - Run **Forensic Notice Diff Comparator** on two notices
6. Open **Smart Checklist**:
   - Tick an item (SQLite-backed)
   - Add a manual task
7. Open **Ask ArikkAI**:
   - Click a starter prompt
   - Show **page-number citations** and **Verified Source Quotes**
   - Click a suggested follow-up button

**Tip:** If backend modules are still stubs on your branch, the UI still boots cleanly and shows friendly status banners (by design).

---

## Troubleshooting

| Problem | Likely cause | Fix |
|---|---|---|
| `GEMINI_API_KEY is not set` warning/banner | Missing `.env` key | Add `GEMINI_API_KEY` to `.env` and restart the app |
| `Gemini rate limit` / API error | Quota/rate limit or network/API issue | Wait and retry, switch model in sidebar, confirm key validity |
| PDF parse error | Corrupt/scanned/empty PDF | Re-export a text PDF; try another file; check parser module status |
| `Backend ... not wired yet (stub)` | Feature branch uses shared stubs | Merge/rebase with implemented backend branches (`feat/data-storage`, `feat/ai-extraction`, `feat/chat-conflicts`) |
| App boots but no data appears | DB not initialized / stubs / no analysis run | Check DB path, run analysis, verify backend modules are implemented |
| `streamlit` command not found | Venv not activated / deps not installed | Activate `.venv` and run `pip install -r requirements.txt` |

---

## Notes for Judges / Reviewers

- **Real AI only** in product features (Gemini via official `google-genai` SDK).
- **No secrets in code** (env-driven config).
- **UI is resilient**: expected backend/config errors are surfaced as user-friendly messages instead of crashing.
- **Modular ownership** by branch to avoid merge conflicts in team collaboration.

---

## License
Hackathon/educational project (add a license if you plan to distribute).
