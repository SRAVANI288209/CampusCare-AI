# CampusCare Technical Documentation

## Application composition

`backend/main.py` creates one FastAPI application with two separate route
groups:

- `backend/student_routes.py` serves `/` and `/student`, registration/login,
  behaviour reports, and follow-up APIs.
- `backend/routes.py` serves the independent SOP workspace at `/sop` and
  health/config/source/run/review APIs.

Student assets are mounted at `/static`; the compatible SOP frontend
reconstruction uses `/sop-static`. Admin and college account-management
routers are not mounted. Their legacy modules and database tables are retained
and are not dropped or reset.

## Student workflow

`backend/student_guidance.py` adapts existing deterministic safety rules in
`backend/platform_safety.py`. This does not diagnose a mental-health
condition, identify an illness, or claim to be an approved student-facing SOP.
Immediate danger requires immediate human or emergency assistance, not waiting
for application processing.

`backend/platform_store.py` owns student registration, authentication, report
storage, and follow-up. Passwords use PBKDF2-HMAC-SHA256 with random salts.
Login creates a random bearer token; only its SHA-256 digest is stored, and
sessions expire after 12 hours. Report descriptions, summaries, guidance, and
follow-up responses are encrypted in SQLite with AES-256-GCM and
field-specific authenticated context. Report reads and follow-up writes are
restricted to the authenticated student who owns the report.

For each report, the store persists a due date exactly 10 days after creation.
The status remains Pending until that due date and the student's review is
saved, then becomes Completed. A separate `student_follow_ups` row has a
unique foreign key to its original `student_reports` row; a report cannot
have duplicate reviews. The endpoint rejects early reviews and verifies the
authenticated owner. Completion records an update; it does not mean recovery
or resolution.

Schema migration 11 creates the follow-up table and moves any existing
encrypted response from the legacy report column. It verifies the new
ciphertext before clearing the old column. The migration is additive and uses
the existing encryption key; it does not reset tables or regenerate keys.

## SOP generation and human review

`backend/routes.py` delegates run operations to `backend/run_manager.py`.
`RunManager` validates requests, writes status, invokes
`campuscare/service.py`, lists persisted outputs, and serves allowlisted
artifacts. The API does not require an admin or student account. It is
intended only for a server bound to `127.0.0.1`; reviewer role and note are
metadata, not authenticated identity.

The CLI in `campuscare/cli.py` and the web run manager share the service layer
and LangGraph pipeline. Seven agents generate and check the 12 SOP chapters.
The workflow retains Pydantic output validation, source/evidence checks, the
100-point rubric, five safety gates, and a revision loop of at most three
cycles. Chapter 11 is **College Student Awareness and Preparedness**.
Operational roles remain in procedure content.

The Mock provider is deterministic, fixture-based, offline, and needs no API
credentials. It is not a real LLM. The optional OpenAI provider uses structured
Pydantic output and requires a configured key and network. A passing run is
`ready_for_review`, not approved. Human approval is blocked until every cited
source is known, verified by a person, and all other gates pass.

Run output is stored as JSON and documents under `outputs/<run_id>/`. The
exporter creates SOP PDF, Markdown, JSON, evaluation, validation, citation,
audit, and status files, plus a failure report when applicable. Audit entries
record run steps and payload hashes, not full prompts. Human review decisions
are persisted in run status.

## Sources and verification

`data/sources.yaml` stores source identity, date, provision, page, URL, and
verification state. Keep every unchecked source `verified_by_human: false`
and `verified_on: null`; never invent missing publication metadata. Draft or
unverified sources may support recommendations only, not mandatory legal or
official duties. `docs/SOURCE_CHECKLIST.md` records manual checks still
required. No software check is a substitute for checking the authoritative
publication itself.

## Keys and existing database

On Windows, the database defaults to
`%LOCALAPPDATA%\\CampusCare\\campuscare.sqlite3`; `CAMPUSCARE_DB_PATH` may
override it. Startup migrations are additive and do not reset or drop the
database.

If `CAMPUSCARE_FIELD_ENCRYPTION_KEY` is absent, `backend/field_crypto.py`
checks known encrypted fields read-only before generating and persisting a
first key. If ciphertext exists, startup stops without replacing a key.
Restore the matching key for existing data. Do not rotate or replace a key
without a reviewed migration and tested recovery procedure.

## Run and verify

Start locally:

```powershell
.\.venv\Scripts\python.exe -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
```

Run the full suite and frontend syntax checks:

```powershell
.\.venv\Scripts\python.exe -m pytest -q
node --check frontend\app.js
node --check frontend\student-assets\student.js
```

Use the [Developer Manual](DEVELOPER_MANUAL.md) for provider, agent, CLI, test,
and export details. Use the [Operator Manual](OPERATOR_MANUAL.md) for both
workflows.
