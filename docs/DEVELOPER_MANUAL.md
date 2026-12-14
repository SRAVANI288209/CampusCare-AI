# CampusCare AI Developer Manual

## 1. Scope and implementation status

The web application has two separate workflows: student registration,
sign-in, non-diagnostic guidance, encrypted report storage, and 10-day
follow-up; and an independent SOP workspace at `/sop` with generation,
artifacts, and human review. The student portal remains at `/` and is not
redesigned around administration or SOP operations. Admin and college account
management routes remain unmounted.
The project has a FastAPI backend, plain HTML/CSS/JavaScript student frontend,
Typer CLI, LangGraph workflow, Pydantic models, YAML configuration/source
data, JSON run storage, and PDF/Markdown/JSON exporters.

The supported providers are **Mock** and **OpenAI** only. The Mock provider
is deterministic fixture behavior, makes no network calls, and is not a real
LLM. OpenAI generation requires a valid `OPENAI_API_KEY` and network access.
The application does not provide legal or clinical certification.

## 2. Folder structure

```text
backend/                 FastAPI student routes, SOP routes, and persistence
campuscare/
  agents/                Seven agent adapters
  prompts/               Agent instructions
  providers/             Provider protocol, factory, Mock, OpenAI
  service.py             Shared pipeline/service operations
  workflow.py            LangGraph state machine and routing
  models.py              Pydantic domain and report models
  config.py              YAML configuration loading/validation
  evidence.py            Source registry and lookups
  validators.py          Deterministic SOP validation
  rubric.py              Score, gates, and human-approval checks
  exporter.py            PDF, Markdown, JSON, and run artifacts
configs/                 Default synthetic college configuration
data/
  mock_sop.yaml          Deterministic Mock responses and scenarios
  sources.yaml           Source IDs, metadata, status, and verification flags
  synthetic_cases.yaml   Synthetic scenario cases
docs/                    Technical documentation and manuals
frontend/                SOP workspace reconstruction and student UI assets
  student.html           Student registration and safety-guidance UI
  student-assets/        Student CSS and JavaScript
  index.html             Separate SOP workspace reconstruction (not recovered original)
  app.js, style.css      SOP workspace assets
outputs/<run_id>/        Persisted run status and generated artifacts
%LOCALAPPDATA%/CampusCare/ SQLite platform records on Windows
sample_output/           Example outputs from Mock scenarios
tests/                   Pytest suite
ai_interaction_log/      Work-log documentation
requirements.txt         Pinned Python dependencies
pytest.ini               Pytest configuration
```

The paths in the code and commands below assume the project root is the
current working directory.

## 3. Python environment and dependencies

The project requires Python 3.11 or newer. The current workspace uses Python
3.12.10 and pytest 9.2.0. Run the exact test command in section 11 for the
current result; previously reported test counts are not a substitute for a
fresh run. Windows PowerShell setup:

The assessment's 15 numbered test categories are represented in the suite:

| # | Requirement exercised | Test |
|---:|---|---|
| 1 | Repeatable Mock output | [`test_workflow.py`](../tests/test_workflow.py) — `test_mock_run_gives_identical_sop_marks_and_sources_twice` |
| 2 | Expected outcomes for all three Mock scenarios | [`test_workflow.py`](../tests/test_workflow.py) — `test_all_three_mock_scenarios_and_revision_limits` |
| 3 | Unknown source IDs blocked | [`test_validators.py`](../tests/test_validators.py) — `test_fake_source_id_is_blocked` |
| 4 | Critical safety failure blocks a high score | [`test_rubric.py`](../tests/test_rubric.py) — `test_95_marks_with_critical_problem_is_still_blocked` |
| 5 | Pass threshold behavior at 84 and 85 | [`test_rubric.py`](../tests/test_rubric.py) — `test_scores_84_and_85_give_different_decisions` |
| 6 | Rubric totals exactly 100 | [`test_rubric.py`](../tests/test_rubric.py) — `test_rubric_marks_add_to_100` |
| 7 | Unverified source phones withheld; unauthorized phones blocked | [`test_validators.py`](../tests/test_validators.py) — `test_unverified_src005_phone_is_not_resolved_or_allowed`, `test_unverified_src005_literal_phone_is_blocked` |
| 8 | Draft and active-but-unverified sources cannot establish a duty | [`test_validators.py`](../tests/test_validators.py) — `test_draft_source_cannot_support_legal_duty_but_allows_recommendation`; `test_unverified_source_cannot_establish_legal_duty` |
| 9 | Missing required configuration is reported | [`test_config.py`](../tests/test_config.py) — `test_missing_config_field_names_the_field` |
| 10 | Missing OpenAI key has a clear error; configured structured output, timeout, retry, and temperature behavior | [`test_mock_provider.py`](../tests/test_mock_provider.py) — `test_missing_openai_key_gives_clear_message`, `test_openai_provider_uses_structured_output_and_scoped_payload`, `test_openai_provider_retries_failures_three_total_attempts` |
| 11 | Revision ceiling enforced at three cycles | [`test_workflow.py`](../tests/test_workflow.py) — `test_all_three_mock_scenarios_and_revision_limits` |
| 12 | Separate student and SOP web workflows are exposed; account-management routes are not | [`test_api.py`](../tests/test_api.py) — `test_student_and_sop_workspaces_are_separate` |
| 13 | Missing encryption key never replaces a key needed by existing ciphertext | [`test_api.py`](../tests/test_api.py) — `test_missing_key_is_not_replaced_when_database_contains_ciphertext` |
| 14 | Required artifacts generated and PDF contains all chapters | [`test_export.py`](../tests/test_export.py) — `test_export_all_outputs_and_pdf_contains_all_12_chapters` |
| 15 | Synthetic cases map to SOP steps | [`test_workflow.py`](../tests/test_workflow.py) — `test_synthetic_cases_map_to_sop_steps` |

Additional tests cover missing or empty chapters, all five blocking safety
gates, validation blockers, verified-source phone resolution, preservation of
synthetic college contacts, and withholding unverified numbers from Markdown,
JSON, and PDF exports.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

The pinned dependencies include FastAPI/Uvicorn, LangGraph, Pydantic v2,
Typer, PyYAML, ReportLab, OpenAI, python-dotenv, pytest, and httpx. Mock
generation does not require OpenAI credentials or external network access.

For OpenAI, copy `.env.example` to `.env` and set `OPENAI_API_KEY` to a valid
key. `OPENAI_MODEL` is optional and defaults to `gpt-4o-mini`. Keep `.env`
private. The provider also reads these settings from the process environment.
`has_openai_key` is a presence check; it does not prove that a key is valid.

## 4. Architecture and data flow

The CLI in `campuscare/cli.py` calls the shared service layer in
`campuscare/service.py`. The service loads and validates college configuration,
loads the read-only source registry, constructs the selected provider, and
calls the LangGraph workflow in `campuscare/workflow.py`.

The student UI mounts `backend/student_routes.py` and serves its assets. The
separate `/sop` workspace and API are provided by `backend/routes.py`;
`backend/run_manager.py` delegates SOP work to `campuscare/service.py`. The
SOP workspace has no authenticated reviewer account and is intended only for
loopback use. `backend/student_guidance.py` adapts existing deterministic
rules in `backend/platform_safety.py`. `backend/platform_store.py` provides
PBKDF2 authentication, expiring student sessions, encrypted report
persistence, and follow-up status. Follow-up text is held in the separate
`student_follow_ups` table with a unique relationship to its original report;
the store enforces owner access and rejects early or duplicate completion.
Migration 11 preserves existing reviews by verifying their encrypted move
before clearing the legacy response column. Bind the web server to
`127.0.0.1`.

`campuscare/audit.py` writes step-level audit entries with timestamps,
provider/agent labels, result summaries, and short payload hashes; it does not
write full prompts or payloads into `audit_log.json`.

## 5. Provider architecture

`campuscare/providers/base.py` defines the `LLMProvider` Protocol. Providers
implement `generate(task, system, user, schema, context)` and return a
Pydantic model. `campuscare/providers/factory.py` supports exactly `mock` and
`openai`.

### Mock

`MockProvider` reads `data/mock_sop.yaml` and maps agent task names to
deterministic fixture handlers. Supported scenarios are:

- `pass_first_time`
- `needs_one_fix`
- `never_safe`

It does not call an LLM or the network. Results are determined by the
configured scenario and input context; Mock scores are demonstrations, not
independent evaluations of real-world clinical or legal correctness.

### OpenAI

`OpenAIProvider` uses OpenAI structured-output parsing against the supplied
Pydantic schema. It requires a valid API key, network connectivity, and a
configured/available model. The default model is `gpt-4o-mini`. Provider
request errors are returned as structured `ProviderError`s.

No other provider is registered or supported.

## 6. Seven agents and workflow

The agents are dependency-injected with the selected provider:

1. **Research** maps existing source IDs to the 12 chapters and filters out
   unknown IDs.
2. **Planning** produces a structured outline for each chapter.
3. **Writer** creates one chapter per call using its outline, college details,
   roles, and allowed sources.
4. **Safety** reports potential safety problems; it does not edit the SOP.
5. **Compliance** checks source IDs, draft-source use, and cited duties; it
   does not edit the SOP.
6. **Evaluator** returns rubric-line marks, reasons, weak chapters, and a
   summary. Python computes the total and pass decision.
7. **Revision** returns revised versions only for selected weak/flagged
   chapters.

The normal graph is:

```text
load config -> Research -> Planning -> Writer (12 chapters)
-> Safety -> Compliance -> Python code checks -> Evaluator
```

If the run passes, the workflow exports it as `ready_for_review`. If it does
not pass and revision cycles remain, Revision updates the selected chapters
and the workflow repeats Safety, Compliance, code checks, and Evaluator. If
the maximum is reached, it exports a `stopped_needs_person` result and a
failure report. The initial evaluation is not counted as a revision cycle.
`max_revisions` is constrained to 1 through 3; the default configuration uses
3.

Agents use Pydantic schemas. The common `invoke_with_retries` helper allows
up to two retries after an invalid schema-shaped result (three attempts in
total). This is separate from the revision-cycle limit.

## 7. Pydantic models and validation

Core data models in `campuscare/models.py` include:

- `CollegeConfig`, `CollegeDetails`, `ContactsConfig`, and contact models for
  the college profile.
- `SourceEntry`, `ResearchOutput`, `ResearchChapterSources`,
  `PlanningOutput`, and `ChapterOutline`.
- `Step`, `Chapter`, and `SOPDocument` for the generated SOP. A step has an
  ID, text, owner role, time limit, source IDs, and
  `is_recommendation` flag.
- `ProblemItem`, safety/compliance/evaluator outputs, `RubricLineScore`,
  `ValidationReport`, `EvaluationReport`, `RunStatus`, and `FailureReport`.

Configuration is loaded from YAML and validated as a `CollegeConfig`.
Source records are loaded from `data/sources.yaml` into a `SourceRegistry`.
Source IDs are not independently validated by fetching their URLs. A source
record's `status` does not mean a human has verified it; all entries currently
retain `verified_by_human: false` until the project owner completes the manual
checks in `docs/SOURCE_CHECKLIST.md`. An unverified entry may support a
recommendation in a draft, but it cannot establish a legal or official duty.

`campuscare/validators.py` checks the required 12 chapters, source references,
required citations for non-recommendation duties, draft-source restrictions,
human verification for sources used on duties, phone numbers against
configured/source values, unknown placeholders, and selected banned safety
instructions. College-configured synthetic contacts remain available.
Registry phone placeholders and source contacts are available only when the
source is active and human-verified; national contacts must also be listed in
`national_contacts`. Unverified source numbers remain unresolved, are not
allowed by phone validation, and are withheld in generated SOP, Markdown, and
PDF output.
The frontend emergency banner displays the SRC-005 number only when that
source is active, selected by `national_contacts`, human-verified, and supplies
a non-empty phone value; otherwise it displays an unavailable/pending message.

These are deterministic checks, not a legal review, clinical review, or
guarantee that a citation supports its claim.

## 8. Safety, compliance, and approval gates

The Safety agent's critical issues are normalized so critical safety failures
trigger the critical-safety gate. Deterministic checks also inspect text for
selected instructions involving self-harm methods, promises of full secrecy,
staff diagnosis/medical decisions, or leaving a person in immediate danger
alone.

The implementation reports the five blocking gates defined by the project
brief:

1. Critical safety failure.
2. Legal or official duty without a valid source, including a draft source
   used for a duty.
3. Source ID not present in `data/sources.yaml`.
4. Unauthorized phone number or unresolved contact placeholder.
5. One or more required chapters missing or empty.

Other critical compliance or structural problems remain validation blockers.
A passing evaluation requires the configured mark threshold and no gate
failures or validation blockers.

The 100-mark rubric is:

| Category | Maximum |
| --- | ---: |
| Safety and escalation | 25 |
| Evidence and citations | 20 |
| Legal and privacy | 15 |
| Clear steps | 15 |
| Completeness | 10 |
| Roles | 10 |
| Readability | 5 |

The total is summed in Python; the default pass mark is 85. The maximum number
of revision cycles is three.

Generated documents are labelled `Draft for human review`. A passing result
means `Ready for human review`, not `Approved`. `can_human_approve` additionally
requires every cited ID to exist and every cited source to have
`verified_by_human: true`. Source verification is a manual project-owner
action in `data/sources.yaml`.

The SOP pipeline is available through both the CLI and `/sop`. The current
workspace is a compatible reconstruction because exact copies of the former
`frontend/index.html`, `frontend/app.js`, and `frontend/style.css` were not
available in the checked recovery sources. It is not claimed to be the
original frontend. Platform and college account-management pages/routes
remain unmounted. Pipeline outputs remain drafts for human review and are not
legal or clinical certification.

## 9. CLI usage

Show the available commands:

```powershell
.\.venv\Scripts\python.exe -m campuscare --help
```

Generate using Mock (default scenario is read from `configs/college.yaml`):

```powershell
.\.venv\Scripts\python.exe -m campuscare generate --provider mock
```

Select a Mock scenario or use OpenAI:

```powershell
.\.venv\Scripts\python.exe -m campuscare generate --provider mock --scenario pass_first_time
.\.venv\Scripts\python.exe -m campuscare generate --provider mock --scenario needs_one_fix
.\.venv\Scripts\python.exe -m campuscare generate --provider mock --scenario never_safe
.\.venv\Scripts\python.exe -m campuscare generate --provider openai
```

Use `--config`, `--sources`, and `--outputs-dir` on `generate` to select
alternate paths. Other commands:

```powershell
.\.venv\Scripts\python.exe -m campuscare validate --input outputs/<run_id>/sop.json
.\.venv\Scripts\python.exe -m campuscare evaluate --input outputs/<run_id>/sop.json --provider mock
.\.venv\Scripts\python.exe -m campuscare revise --input outputs/<run_id>/sop.json --provider mock
.\.venv\Scripts\python.exe -m campuscare export --input outputs/<run_id>/sop.json --format pdf
```

`revise` writes updated `sop.json` and `sop.md` beside the input file when
there are targets; preserve a copy if the original should remain unchanged.
`export` supports `pdf`, `md`, or `json` and writes the selected SOP file
beside the input. CLI exit codes are 0 for success, 1 for a stopped/failed
policy check, and 2 for invalid input or a structured application error.

## 10. Student API and web application

Start the app from the project root:

```powershell
.\.venv\Scripts\python.exe -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
```

The student UI is `http://127.0.0.1:8000/` (also `/student`), and the SOP
workspace is `http://127.0.0.1:8000/sop`; OpenAPI docs are at
`http://127.0.0.1:8000/docs`. Student API routes are:

| Method | Path | Purpose |
| --- | --- | --- |
| `GET` | `/` or `/student` | Serve the student page. |
| `POST` | `/api/students/register` | Create a student account. |
| `POST` | `/api/auth/login` | Sign in as a student; other roles are refused. |
| `POST` | `/api/auth/logout` | Revoke the current student session. |
| `POST` | `/api/students/reports` | Save an observed-behaviour report and deterministic guidance. |
| `GET` | `/api/students/reports` | List reports owned by the signed-in student and calculate due reminders. |
| `POST` | `/api/students/reports/{report_id}/follow-up` | Save the owner's follow-up and mark it Completed. |

The independent SOP API exposes `GET /api/health`, `GET /api/config/default`,
`GET /api/sources`, `POST/GET /api/runs`,
`GET /api/runs/{run_id}`, `GET /api/runs/{run_id}/result`,
`GET /api/runs/{run_id}/files/{file_name}`, and
`POST /api/runs/{run_id}/review`. It does not require an admin or student
account. Keep it on loopback; a reviewer role in a review record is not an
authenticated identity.

Use the bearer token returned at login in the `Authorization` header. Tokens
are held in browser memory and expire after 12 hours. College/platform
account-management routes are not mounted. Existing database tables are
retained; they are not dropped or reset.

The student-facing guidance reuses existing deterministic safety rules. The
project does not contain an approved student-facing SOP; the response states
this limitation and does not provide unverified contacts or phone numbers.

## 11. Run outputs and testing

Successful runs write Markdown, JSON, evaluation, validation, citation,
audit, and status files under `outputs/<run_id>/`; PDF output is attempted.
Stopped runs also write `failure_report.json`. If PDF generation fails,
other generated formats are preserved. `audit_log.json` records step metadata
and payload hashes rather than full prompts.

Run the complete offline test suite from the project root:

```powershell
.\.venv\Scripts\python.exe -m pytest -q
```

When the encryption key is missing, startup checks the database read-only and
stores a key in `.env` only if no encrypted fields exist. If encrypted data
exists, startup fails without generating or replacing a key. Keep `.env`
private and back it up separately from the database. Start only on loopback:

```powershell
.\.venv\Scripts\python.exe -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
```

The tests use pytest and FastAPI `TestClient`; network access is blocked in
the tests that exercise provider/API behavior. OpenAI credentials and a live
OpenAI request are not required.

**Current full-suite result:** Python 3.12.10 and pytest 9.2.0 reported
**75 passed in 8.97s** on 2026-12-13. The suite uses synthetic data and
isolated test databases; the SOP pipeline tests use deterministic Mock mode.
Current startup, API, CLI/export, and JavaScript checks are recorded in
[`SUBMISSION_TEST_RESULTS.txt`](../SUBMISSION_TEST_RESULTS.txt).

The same session also ran a Mock CLI workflow in a temporary output directory:
`generate`, `validate`, `evaluate`, `revise`, and `export` to PDF, Markdown,
and JSON all completed successfully. The generated run was `ready_for_review`
at 92/100; its temporary outputs were removed.

The `sample_output/` folders contain synthetic Mock demonstrations regenerated
for the revised project scope. Their citations remain unverified and they are
drafts for human review, not approved guidance. See `sample_output/README.md`
for scenario statuses and limitations.

## 12. Recorded end-to-end verification

The following checks used synthetic college details and Mock only. The Mock
scenario runs were repeated twice each with `OPENAI_API_KEY` omitted from the
process environment; their SOP chapters, scores, validation, and citation
content matched on both runs.

| Scenario | Exit | Final status | Revisions | Score |
|---|---:|---|---:|---:|
| `pass_first_time` | 0 | `ready_for_review` | 0/3 | 92/100 |
| `needs_one_fix` | 0 | `ready_for_review` | 1/3 | 92/100 |
| `never_safe` | 1 (expected stop) | `stopped_needs_person` | 3/3 | 72/100 |

The stopped scenario retained Safety Gate 2 and a failure report. No scenario
was automatically approved. CLI help, validate, evaluate, revise, and PDF,
Markdown, and JSON exports all completed successfully; the exported PDF
opened as a 9-page document, and Markdown/JSON each contained all 12 chapters.
A final isolated CLI smoke run used
`.\.venv\Scripts\python.exe -m campuscare generate --provider mock --scenario pass_first_time --outputs-dir <temporary staging directory>`,
then ran `validate`, `evaluate`, `revise`, and `export` with `--format pdf`,
`md`, and `json` against that run. All commands exited successfully; the run
scored 92/100 with zero revisions. The temporary staging directory was removed.

The current web application exposes both separate workflows. API tests verify
the student page and assets, account registration and login, encrypted report
persistence, deterministic guidance, and follow-up authorization and status.
They also generate a Mock SOP through the web API, verify its artifacts, and
exercise source-gated human review and audit logging. Missing-key startup tests
verify that ciphertext is not opened with a silently replaced key.

These execution checks do not verify legal source content or substitute for
the manual source review recorded in `SOURCE_CHECKLIST.md`.
