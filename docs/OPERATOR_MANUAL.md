# CampusCare Operator Manual

## Application boundaries

CampusCare offers two separate local workflows. The student portal supports
registration, sign-in, a behaviour description, non-diagnostic safety
guidance, and a 10-day follow-up. The separate SOP workspace generates a
12-chapter draft and supports human review. Responsible personnel such as a
counsellor, medical officer, or hostel warden are procedure roles, not login
accounts.

The application is not a clinical service or emergency dispatch system. It
does not diagnose, contact emergency services, or assume a person has
recovered. If anyone is in immediate danger, seek immediate human or emergency
assistance now; do not wait for this tool.

## Start the application

From the project directory:

```powershell
.\.venv\Scripts\python.exe -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
```

- Student workflow: `http://127.0.0.1:8000/` (also `/student`)
- SOP workspace: `http://127.0.0.1:8000/sop`
- API documentation: `http://127.0.0.1:8000/docs`

Keep the server on loopback. The SOP workspace has no authenticated reviewer
account and its web routes are not suitable for exposure to a shared or public
network. The reviewer role is recorded as review metadata only.

## Student workflow

1. Register with a name, email, and password, then sign in.
2. Describe only the behaviour you observed in your own words.
3. Submit the report to see a brief summary and existing deterministic safety
   guidance.
4. If there is immediate danger, seek human or emergency help without waiting
   for report generation.
5. Before the due date, the report shows its Pending status and review due
   date. After the due date, choose the review option and answer how your
   friend or the other student is doing now.

The due date is exactly 10 days after report creation. Until an update is
submitted, status remains **Pending**. Saving an update changes it to
**Completed**, but does not indicate recovery or resolution. The review is
saved separately under the original report; it does not create another report
or reset the original date. Reports are visible only to their owner.

Passwords are stored as PBKDF2-HMAC-SHA256 hashes. The browser holds the bearer
token in memory; sessions expire after 12 hours. Report descriptions,
summaries, guidance, and follow-up responses are encrypted in SQLite.

## SOP generation and review

1. Open `/sop`. The editor loads `configs/college.yaml` as a synthetic JSON
   starting point; do not enter real student, patient, or personal data.
2. Choose deterministic Mock for offline generation, or OpenAI when credentials
   and network access have been intentionally configured.
3. For Mock, choose `pass_first_time`, `needs_one_fix`, or `never_safe`.
4. Submit the JSON configuration. Follow run progress and inspect the score,
   validation, source status, and all 12 chapters.
5. Download available PDF, Markdown, JSON, evaluation, validation, citation,
   audit, and status files.
6. A human reviewer may record a role, decision, and note. Approval is blocked
   while safety gates fail or cited sources remain unverified. A passing score
   means ready for human review, never automatic approval.

The recreated SOP web page is a compatible reconstruction, not an exact
recovery of the missing original `frontend/index.html`, `app.js`, and
`style.css`.

The CLI remains independently available:

```powershell
.\.venv\Scripts\python.exe -m campuscare --help
.\.venv\Scripts\python.exe -m campuscare generate --provider mock
```

See the [Developer Manual](DEVELOPER_MANUAL.md) for all CLI commands.

## Sources and safety

The source registry and `docs/SOURCE_CHECKLIST.md` identify sources still
awaiting human verification. Do not treat unverified or draft entries as
authoritative legal duties or use unverified phone values. The workflow never
marks a source human-verified automatically.

## Database and encryption key

On Windows, the database defaults to
`%LOCALAPPDATA%\CampusCare\campuscare.sqlite3`. Startup does not reset or drop
the database. If the encryption key is missing while encrypted data exists,
startup stops rather than replacing the key. Restore the matching key before
restarting. Keep the key and database backed up separately.

## Tests

From the project root:

```powershell
.\.venv\Scripts\python.exe -m pytest -q
node --check frontend\app.js
node --check frontend\student-assets\student.js
```
