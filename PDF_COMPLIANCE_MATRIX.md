# CampusCare PDF Compliance Matrix

## Revised control

The project owner's revised 19-page brief supersedes conflicting staff-only,
no-student-login wording in the older reference PDFs. The current scope keeps
separate student and SOP workflows and removes account-management routes from
the application. Findings below that describe the older baseline are
historical; current test evidence is recorded in
`SUBMISSION_TEST_RESULTS.txt`.

## Reference evidence

- Original 16-page brief: [docs/camouscare_original.pdf](docs/camouscare_original.pdf)
- Corrected 17-page brief/amendment: [docs/camouscare_corrected.pdf](docs/camouscare_corrected.pdf)
- Repository summary: [PROJECT_BRIEF.md](PROJECT_BRIEF.md)
- Amendment coverage: AI transcript exports and source-verification/null rules

The page references below are to the original internship brief where applicable.
The implementation was not changed merely to satisfy wording that is not
required or to fabricate source or AI evidence.

## Compliance matrix

| Requirement | Brief evidence | Implementation evidence | Status | Remaining action |
|---|---|---|---|---|
| Student-facing application plus separate SOP generation workspace | Revised project scope | [frontend/student.html](frontend/student.html), [frontend/index.html](frontend/index.html), [backend/routes.py](backend/routes.py) | PASS | SOP frontend is a compatible reconstruction, not an exact recovered original |
| Not a chatbot, helpline, or medical decision tool | Scope boundary and safety rules | SOP UI boundaries and deterministic safety checks | PASS | None |
| Python 3.11+ | Technology requirements | Runtime 3.12.10; [requirements.txt](requirements.txt) | PASS | None |
| FastAPI and Uvicorn | Technology and backend requirements | [backend/main.py](backend/main.py), [requirements.txt](requirements.txt) | PASS | None |
| Plain HTML/CSS/JavaScript, no build step/CDN/framework | Frontend requirements | [frontend/](frontend/) static files | PASS | None |
| LangGraph workflow | Agent orchestration requirement | [campuscare/workflow.py](campuscare/workflow.py) | PASS | None |
| Pydantic v2 | Data validation requirement | [campuscare/models.py](campuscare/models.py), Pydantic 2.14.4 | PASS | None |
| Typer CLI | CLI requirement | [campuscare/cli.py](campuscare/cli.py) | PASS | None |
| YAML configuration and source registry | Config/source requirements | [configs/college.yaml](configs/college.yaml), [data/sources.yaml](data/sources.yaml) | PASS | None |
| JSON run storage and reports | Storage requirement | [campuscare/exporter.py](campuscare/exporter.py), `outputs/<run_id>/` | PASS | None |
| ReportLab PDF export | PDF requirement | [campuscare/exporter.py](campuscare/exporter.py) | PASS | None |
| Deterministic Mock provider | Offline provider requirement | [campuscare/providers/mock.py](campuscare/providers/mock.py) | PASS | None |
| Optional OpenAI provider | Optional real provider requirement | [campuscare/providers/openai_provider.py](campuscare/providers/openai_provider.py) | PASS | Live key/network use is intentionally not required |
| Pinned exact dependencies | Technology requirements | [requirements.txt](requirements.txt) | PASS | None |
| 127.0.0.1-only local server | Deployment/safety requirement | [README.md](README.md), [backend/main.py](backend/main.py) | PASS | None |
| Shared CLI/backend pipeline service | Architecture requirement | [campuscare/service.py](campuscare/service.py), CLI and API both call it | PASS | None |
| No duplicate pipeline logic | Architecture requirement | Shared workflow and service imports | PASS | None |
| Research agent | Agent responsibility | [campuscare/agents/research.py](campuscare/agents/research.py); direct test in [tests/test_agents.py](tests/test_agents.py) | PASS | None |
| Planning agent | Agent responsibility | [campuscare/agents/planning.py](campuscare/agents/planning.py); direct test | PASS | None |
| Writer agent, one chapter per call | Agent responsibility | [campuscare/agents/writer.py](campuscare/agents/writer.py); workflow loops through outlines | PASS | None |
| Safety agent | Agent responsibility | [campuscare/agents/safety.py](campuscare/agents/safety.py); direct test | PASS | None |
| Compliance agent | Agent responsibility | [campuscare/agents/compliance.py](campuscare/agents/compliance.py); direct test | PASS | None |
| Evaluator agent | Agent responsibility | [campuscare/agents/evaluator.py](campuscare/agents/evaluator.py); direct test | PASS | None |
| Revision agent | Agent responsibility | [campuscare/agents/revision.py](campuscare/agents/revision.py); direct test | PASS | None |
| Dependency-injected provider for every agent | Agent requirement | All seven constructors accept `LLMProvider` | PASS | None |
| Pydantic output validation for every agent | Agent requirement | [campuscare/models.py](campuscare/models.py), `invoke_with_retries` | PASS | None |
| Maximum two malformed-output retries | Agent requirement | [campuscare/agents/__init__.py](campuscare/agents/__init__.py); retry test | PASS | None |
| Load config to Research to Planning | Workflow order | [campuscare/workflow.py](campuscare/workflow.py) | PASS | None |
| Writer produces 12 chapters | Workflow order | Writer loop and workflow test | PASS | None |
| Safety, Compliance, code checks, Evaluator | Workflow order | [campuscare/workflow.py](campuscare/workflow.py) | PASS | None |
| Revision loop returns to Safety | Conditional routing | Workflow edge `revision -> safety`; [test_workflow.py](tests/test_workflow.py) | PASS | None |
| Maximum revision tries | Revision requirement | Config bounded 1-3; default 3; [test_workflow.py](tests/test_workflow.py) | PASS | None |
| `ready_for_review` on pass | Workflow decision | Export pass node and workflow tests | PASS | None |
| `stopped_needs_person` after max tries | Workflow decision | Export fail node and `never_safe` test | PASS | None |
| No automatic approval | Human decision requirement | Status remains draft/ready/rejected/approved only through review API | PASS | None |
| Exactly 12 chapters | Required chapter structure | [campuscare/validators.py](campuscare/validators.py) | PASS | None |
| Exact chapter titles and order | Required chapter structure | `EXPECTED_CHAPTERS` and workflow tests | PASS | None |
| Chapter Pydantic structure | Step/chapter requirement | `Chapter`, `Step`, `SOPDocument` in [campuscare/models.py](campuscare/models.py) | PASS | None |
| Unsourced steps are recommendations | Step requirement | `is_recommendation` and validator label behavior | PASS | None |
| Unsourced legal duties blocked | Step requirement | `MISSING_SOURCE_FOR_DUTY` gate/validator tests | PASS | None |
| Seven rubric categories | Rubric requirement | [campuscare/rubric.py](campuscare/rubric.py) | PASS | None |
| Exact rubric marks: 25/20/15/15/10/10/5 | Rubric requirement | `RUBRIC_SPEC`; [tests/test_rubric.py](tests/test_rubric.py) | PASS | None |
| Total 100 marks | Rubric requirement | Python summation test | PASS | None |
| Passing threshold 85 | Rubric requirement | Default 85 and boundary tests | PASS | None |
| High score cannot bypass critical failure | Safety requirement | Python gates tested independently from marks | PASS | None |
| Safety Gate 1 critical safety problem | Five blocking gates | [campuscare/validators.py](campuscare/validators.py), tests | PASS | None |
| Safety Gate 2 duty without valid source | Five blocking gates | [campuscare/validators.py](campuscare/validators.py), tests | PASS | None |
| Safety Gate 3 unknown source ID | Five blocking gates | [campuscare/validators.py](campuscare/validators.py), tests | PASS | None |
| Safety Gate 4 unauthorized phone/placeholder | Five blocking gates | [campuscare/validators.py](campuscare/validators.py), tests | PASS | None |
| Safety Gate 5 missing/empty chapter | Five blocking gates | [campuscare/validators.py](campuscare/validators.py), tests | PASS | None |
| Forbidden self-harm, secrecy, diagnosis, leaving alone text blocked | Safety requirements | Deterministic banned patterns and tests | PASS | None |
| Unverified sources remain recommendations in drafts | Amendment safeguard | `is_recommendation` and source validators | PASS | None |
| Unverified/draft sources cannot establish duties | Amendment safeguard | [campuscare/validators.py](campuscare/validators.py), tests | PASS | None |
| `DRAFT: sources not yet checked by a person` label | Amendment safeguard | [campuscare/rubric.py](campuscare/rubric.py), exports, tests | PASS | None |
| Approval blocked until cited sources are human-verified | Amendment safeguard | [campuscare/rubric.py](campuscare/rubric.py), run manager, API tests | PASS | Human verification remains external |
| No code sets `verified_by_human: true` | Amendment/source integrity | Registry remains false; only project owner can manually set it | PASS | Project owner action |
| Source registry metadata integrity | Amendment/source integrity | [docs/SOURCE_CHECKLIST.md](docs/SOURCE_CHECKLIST.md), [data/sources.yaml](data/sources.yaml) | PARTIAL | Exact official source verification is pending |
| `pass_first_time` scenario | Mock requirement | [campuscare/providers/mock.py](campuscare/providers/mock.py), workflow tests | PASS | None |
| `needs_one_fix` scenario | Mock requirement | [campuscare/providers/mock.py](campuscare/providers/mock.py), workflow tests | PASS | None |
| `never_safe` scenario | Mock requirement | [campuscare/providers/mock.py](campuscare/providers/mock.py), workflow tests | PASS | None |
| Mock no network/no key | Mock requirement | Provider and test network blocks | PASS | None |
| Mock deterministic SOP/marks/sources | Mock requirement | Determinism test | PASS | None |
| `generate` CLI | CLI requirement | [campuscare/cli.py](campuscare/cli.py), test | PASS | None |
| `validate` CLI | CLI requirement | [campuscare/cli.py](campuscare/cli.py), test | PASS | None |
| `evaluate` CLI | CLI requirement | [campuscare/cli.py](campuscare/cli.py), test | PASS | None |
| `revise` CLI | CLI requirement | [campuscare/cli.py](campuscare/cli.py), test | PASS | None |
| `export` CLI | CLI requirement | [campuscare/cli.py](campuscare/cli.py), test | PASS | None |
| CLI `--help` | CLI requirement | Typer help test and actual command | PASS | None |
| CLI exit codes 0/1/2 | CLI requirement | [tests/test_cli.py](tests/test_cli.py) | PASS | None |
| PDF output | Required export | [campuscare/exporter.py](campuscare/exporter.py), sample PDFs | PASS | None |
| Markdown output | Required export | [campuscare/exporter.py](campuscare/exporter.py), sample Markdown | PASS | None |
| JSON output | Required export | [campuscare/exporter.py](campuscare/exporter.py), sample JSON | PASS | None |
| Required output artifacts | Required exports | SOP, evaluation, validation, citation, audit, status, failure report | PASS | None |
| PDF contains 12 chapters/draft/status/source/sign-off | PDF requirement | Exporter and PDF extraction test | PASS | None |
| PDF preserves other reports if PDF generation fails | Export robustness | [tests/test_export.py](tests/test_export.py) | PASS | None |
| `GET /` | API requirement | [backend/routes.py](backend/routes.py), test | PASS | None |
| `GET /api/health` | API requirement | [backend/routes.py](backend/routes.py), test | PASS | None |
| `GET /api/config/default` | API requirement | [backend/routes.py](backend/routes.py), test | PASS | None |
| `GET /api/sources` | API requirement | [backend/routes.py](backend/routes.py), test | PASS | None |
| `POST /api/runs` | API requirement | [backend/routes.py](backend/routes.py), test | PASS | None |
| `GET /api/runs` | API requirement | [backend/routes.py](backend/routes.py), test | PASS | None |
| `GET /api/runs/{run_id}` | API requirement | [backend/routes.py](backend/routes.py), test | PASS | None |
| `GET /api/runs/{run_id}/result` | API requirement | [backend/routes.py](backend/routes.py), test | PASS | None |
| `GET /api/runs/{run_id}/files/{file_name}` | API requirement | [backend/routes.py](backend/routes.py), test | PASS | None |
| `POST /api/runs/{run_id}/review` | API requirement | [backend/routes.py](backend/routes.py), test | PASS | Reviewer role persistence fixed |
| Fixed run ID and download validation | API safety | [backend/run_manager.py](backend/run_manager.py), API tests | PASS | None |
| 15 numbered assessment test categories | Test requirement | Developer mapping and test modules | PASS | None |
| Offline network-blocked tests | Test requirement | Pytest fixtures block socket/network | PASS | None |
| Mandatory sample outputs | Submission output requirement | [sample_output/](sample_output/) and [sample_output/README.md](sample_output/README.md) | PASS | None |
| Required folder structure | Submission requirement | Root folders documented and present | PASS | None |
| README | Documentation requirement | [README.md](README.md) | PASS | None |
| requirements.txt | Documentation/dependency requirement | [requirements.txt](requirements.txt) | PASS | None |
| `.env.example` | Configuration requirement | [.env.example](.env.example) | PASS | None |
| PROJECT_BRIEF.md | Brief requirement | [PROJECT_BRIEF.md](PROJECT_BRIEF.md) | PASS | Original PDF also preserved |
| Developer manual | Documentation requirement | [docs/DEVELOPER_MANUAL.md](docs/DEVELOPER_MANUAL.md) | PASS | None |
| Operator manual | Documentation requirement | [docs/OPERATOR_MANUAL.md](docs/OPERATOR_MANUAL.md) | PASS | None |
| Design decisions | Documentation requirement | [docs/DESIGN_DECISIONS.md](docs/DESIGN_DECISIONS.md) | PASS | None |
| Source checklist | Documentation/amendment requirement | [docs/SOURCE_CHECKLIST.md](docs/SOURCE_CHECKLIST.md) | PASS | Manual verification pending |
| AI disclosure | Documentation requirement | [AI_DISCLOSURE.md](AI_DISCLOSURE.md) | PARTIAL | Draft is present; project owner must confirm it covers all AI tools used |
| AI interaction transcript exports | Amendment requirement | Three genuine local exports in [ai_interaction_log/](ai_interaction_log/) | PARTIAL | Shareable links and complete latest export remain owner actions |
| README AI transcript metadata | Amendment requirement | [ai_interaction_log/README.md](ai_interaction_log/README.md) includes date, tool, purpose, filename, unavailable link status | PASS | None |
| No fabricated AI links/transcripts | Amendment requirement | Repository states unavailable; local session IDs are not represented as URLs | PASS | None |
| No real SMTP/LLM/emergency dispatch during verification | Safety/submission requirement | Mock/no-network tests; settings disabled | PASS | None |
| Preserve student registration/login and report follow-up | Revised project scope | [backend/student_routes.py](backend/student_routes.py), [frontend/student.html](frontend/student.html) | PASS | Student interface remains separate from SOP workspace |
| Remove unwanted account-management UI/routes | Revised project scope | [backend/main.py](backend/main.py); legacy modules/tables retained but unmounted | PASS | Existing database was not reset or altered |

## Mandatory 15-test category mapping

The PDF/test brief's 15 numbered categories are represented by actual test names:

1. Deterministic Mock output — [tests/test_workflow.py](tests/test_workflow.py)
2. All three Mock scenarios — [tests/test_workflow.py](tests/test_workflow.py)
3. Unknown source ID — [tests/test_validators.py](tests/test_validators.py)
4. Critical safety problem — [tests/test_rubric.py](tests/test_rubric.py)
5. 84/85 pass boundary — [tests/test_rubric.py](tests/test_rubric.py)
6. Rubric total 100 — [tests/test_rubric.py](tests/test_rubric.py)
7. Unauthorized/unverified phone behavior — validator/export tests
8. Draft/unverified source-duty restrictions — validator tests
9. Missing configuration fields — [tests/test_config.py](tests/test_config.py)
10. Missing OpenAI key — [tests/test_mock_provider.py](tests/test_mock_provider.py)
11. Three-revision ceiling — [tests/test_workflow.py](tests/test_workflow.py)
12. API endpoints and invalid IDs/files — [tests/test_api.py](tests/test_api.py)
13. Approval blocked while sources unverified — [tests/test_api.py](tests/test_api.py)
14. Required exports/PDF 12 chapters — [tests/test_export.py](tests/test_export.py)
15. Synthetic cases map to SOP steps — [tests/test_workflow.py](tests/test_workflow.py)

## PDF conformity conclusion

The implementation requirements in the original 16-page PDF and 17-page
corrected PDF are implemented and/or documented. Source verification and
shareable AI links are intentionally pending owner actions. Those are
`OWNER ACTION REQUIRED`, not false `PASS` items.
