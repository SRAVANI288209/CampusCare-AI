# CampusCare AI

CampusCare has two separate workflows in the existing project:

- **Student workflow** at `/`: student registration and login, a behaviour
  description form, non-diagnostic safety guidance, encrypted report storage,
  and a follow-up review due exactly 10 days after each report.
- **SOP workspace** at `/sop`: an independent 12-chapter SOP generation and
  human-review workflow. It uses the seven-agent LangGraph pipeline and shares
  its service layer with the CLI.

The student page remains simple and does not link to account-management or
college-management screens. The SOP workspace has no staff login account; its
web endpoints are intended for local use only. Run the server on loopback and
do not expose it to a shared or public network. A reviewer role is recorded as
review metadata, not authenticated as an application account.

The SOP web page is a compatible reconstruction because exact copies of the
former `frontend/index.html`, `frontend/app.js`, and `frontend/style.css` were
not available in the checked recovery sources. It is not represented as the
original frontend.

## Requirements and setup

- Python 3.11 or newer
- Windows PowerShell examples below

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

Dependencies remain pinned in `requirements.txt`: FastAPI/Uvicorn, LangGraph,
Pydantic, Typer, PyYAML, ReportLab, OpenAI, python-dotenv, pytest, httpx, and
cryptography. The deterministic Mock provider needs no API key or network.

## Run the web application

```powershell
.\.venv\Scripts\python.exe -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
```

- Student workflow: `http://127.0.0.1:8000/` (also `/student`)
- SOP workspace: `http://127.0.0.1:8000/sop`
- API documentation: `http://127.0.0.1:8000/docs`

The student API includes registration, student-only login/logout, report
creation/listing, and follow-up submission. The separate SOP API includes
health/config/source retrieval, run creation/listing/status/results, allowlisted
artifact downloads, and human review. Platform/college account-management
routes remain unmounted.

Student passwords use PBKDF2-HMAC-SHA256. Sessions expire after 12 hours and
only token digests are stored. Behaviour descriptions, summaries, guidance,
and follow-up responses are encrypted in SQLite with AES-256-GCM. Follow-up
reviews are stored in a separate one-to-one table linked to their original
report. The review endpoint rejects submissions before the due date. Report
access and follow-up submission are restricted to the owning student.

Immediate danger requires immediate human or emergency assistance; do not wait
for this application. Student guidance does not diagnose, and the project
currently has no approved student-facing SOP. SOP runs are drafts and do not
become approved automatically.

## Database and encryption key

On Windows, the database defaults to
`%LOCALAPPDATA%\CampusCare\campuscare.sqlite3`; `CAMPUSCARE_DB_PATH` may select
another location. Existing tables and records are retained; startup does not
reset or drop the database.

If `CAMPUSCARE_FIELD_ENCRYPTION_KEY` is missing, startup first checks the
selected database read-only for existing encrypted fields. It creates and
stores a local key in `.env` only if no encrypted data is present. If encrypted
data exists, startup stops and asks for the matching key; it never replaces a
key in that case. Keep `.env` private and backed up separately from the
database. Losing the matching key makes encrypted report fields unrecoverable.
For production, use an approved secret store and tested database/key backups.

## SOP generation and review

The SOP pipeline preserves all seven agents, the 12 chapters, source/evidence
checks, Pydantic validation, the 100-point rubric, safety gates, and revision
loop. It supports the OpenAI provider and deterministic Mock scenarios:
`pass_first_time`, `needs_one_fix`, and `never_safe`. Human approval remains
blocked until all cited sources are verified by a person.

Generate using Mock from the CLI:

```powershell
.\.venv\Scripts\python.exe -m campuscare --help
.\.venv\Scripts\python.exe -m campuscare generate --provider mock
```

Runs write PDF, Markdown, JSON, evaluation, validation, citation, audit, and
status files under `outputs/<run_id>/`. See the Operator and Developer Manuals
for web and CLI workflows.

## Tests and syntax checks

```powershell
.\.venv\Scripts\python.exe -m pytest -q
node --check frontend\app.js
node --check frontend\student-assets\student.js
```

Tests use isolated temporary databases and synthetic data; Mock mode does not
require OpenAI credentials or external network access.

## Documentation

- [Operator Manual](docs/OPERATOR_MANUAL.md)
- [Developer Manual](docs/DEVELOPER_MANUAL.md)
- [Technical documentation](docs/technical_documentation.md)
- [Design decisions](docs/DESIGN_DECISIONS.md)
- [Source checklist](docs/SOURCE_CHECKLIST.md)
- [AI disclosure](AI_DISCLOSURE.md)
